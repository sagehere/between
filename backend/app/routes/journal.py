import base64
import io
import re
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response
from PIL import Image, ImageOps
from pydantic import BaseModel, Field

from .. import ai, ai_quota
from ..deps import get_db, get_cipher, get_current_user, get_ai_settings
from ..push_service import enqueue_event
from ..utc import now_iso, now_utc, to_iso

router = APIRouter()
User, DB, Key = Depends(get_current_user), Depends(get_db), Depends(get_cipher)


class Photo(BaseModel):
    id: int
    caption: str = Field("", max_length=300)


class Details(BaseModel):
    html: str = Field("", max_length=300000)
    photos: list[Photo] = Field(default_factory=list, max_length=100)
    mood: str = Field("", max_length=80)
    weather: str = Field("", max_length=80)
    tags: str = Field("", max_length=300)
    date: str = Field("", max_length=10)
    favorite: bool = False


def extra(row, cipher):
    return cipher.decrypt_json(row["extra_enc"]) if row["extra_enc"] else {}


def checked(details, db, user):
    for photo in details.photos:
        if not db.execute("SELECT 1 FROM photos WHERE id=? AND owner=? AND space_id=? AND created>=?",
                          (photo.id, user["id"], user["space_id"], user["joined_at"])).fetchone():
            raise HTTPException(422, "照片不可用")
    db.executemany("UPDATE photos SET attached=1 WHERE id=? AND attached=0",[(p.id,) for p in details.photos])
    return details.model_dump()


def shared_html(html, ids):
    # The editor stores inline photos as references. Omit even the IDs of excluded images.
    def keep(match):
        attr = re.search(r'data-photo="([0-9]{1,20})"',match[0])
        if attr and int(attr[1]) in ids:
            return f'<img data-photo="{int(attr[1])}">'
        return ""
    return re.sub(r"<img\b[^>]*>", keep, html, flags=re.I)


def collect_photos(db, user, cipher, *, all_users=False):
    # Keep every active copy independent, including other drafts and shares.
    sid = user["space_id"]
    uid = None if all_users else user["id"]
    used = set()
    for sql in (
        "SELECT extra_enc FROM diary_entries WHERE space_id=? AND (? IS NULL OR user_id=?)",
        "SELECT extra_enc FROM shared_snapshots WHERE space_id=? AND revoked_at IS NULL AND (? IS NULL OR author_id=?)",
        "SELECT data FROM diary_drafts WHERE space_id=? AND (? IS NULL OR owner=?)",
    ):
        for row in db.execute(sql, (sid, uid, uid)):
            if row[0]:
                value = cipher.decrypt_json(row[0])
                used.update(p["id"] for p in value.get("extra", value).get("photos", []))
    unused = [(r[0],) for r in db.execute(
        "SELECT id FROM photos WHERE space_id=? AND attached=1 AND (? IS NULL OR owner=?)",
        (sid, uid, uid)) if r[0] not in used]
    db.executemany("DELETE FROM photos WHERE id=?", unused)


def snapshot(db, user, sid):
    row = db.execute("SELECT * FROM shared_snapshots WHERE id=? AND space_id=? AND revoked_at IS NULL AND created_at>=?",
                     (sid, user["space_id"], user["joined_at"])).fetchone()
    if not row:
        raise HTTPException(404, "分享不可用")
    return row


class Upload(BaseModel):
    data: str = Field(max_length=2000000)


@router.post("/photos")
def upload(body: Upload, user=User, db=DB, cipher=Key):
    try:
        with Image.open(io.BytesIO(base64.b64decode(body.data, validate=True)), formats=["JPEG", "PNG", "WEBP"]) as image:
            if max(image.size) > 2048:
                raise HTTPException(422, "请先压缩至最长边 2048 像素")
            clean = ImageOps.exif_transpose(image).convert("RGB")
            clean.info.clear()
            buf = io.BytesIO()
            clean.save(buf, "JPEG", quality=90)
    except (ValueError, OSError, Image.DecompressionBombError) as exc:
        raise HTTPException(422, "图片无效或过大") from exc
    token = cipher.encrypt_text(base64.b64encode(buf.getvalue()).decode())
    db.execute("DELETE FROM photos WHERE attached=0 AND julianday(created)<julianday('now','-1 day')")
    cur = db.execute("INSERT INTO photos(space_id,owner,created,data) VALUES(?,?,?,?)",
                     (user["space_id"], user["id"], now_iso(), token))
    db.commit()
    return {"id": cur.lastrowid}


@router.get("/photos/{pid}")
def picture(pid: int, share: int = 0, user=User, db=DB, cipher=Key):
    if share:
        row = snapshot(db, user, share)
        if not any(p["id"] == pid for p in extra(row, cipher).get("photos", [])):
            raise HTTPException(404)
        owner, since = row["author_id"], ""
    else:
        owner, since = user["id"], user["joined_at"]
    image = db.execute("SELECT data FROM photos WHERE id=? AND space_id=? AND owner=? AND created>=?",
                       (pid, user["space_id"], owner, since)).fetchone()
    if not image:
        raise HTTPException(404)
    return Response(base64.b64decode(cipher.decrypt_text(image[0])), media_type="image/jpeg")


class Draft(BaseModel):
    version: str | None = None
    title: str = Field(max_length=100)
    content: str = Field(max_length=60000)
    extra: Details


@router.get("/drafts/{entry}")
def draft(entry: int, user=User, db=DB, cipher=Key):
    row = db.execute("SELECT data FROM diary_drafts WHERE space_id=? AND owner=? AND joined=? AND entry=?",
                     (user["space_id"], user["id"], user["joined_at"], entry)).fetchone()
    return cipher.decrypt_json(row[0]) if row else None


@router.put("/drafts/{entry}")
def save_draft(entry: int, body: Draft | None = None, user=User, db=DB, cipher=Key):
    args = (user["space_id"], user["id"], user["joined_at"], entry)
    db.execute("BEGIN IMMEDIATE")
    if body:
        if entry and not db.execute("SELECT 1 FROM diary_entries WHERE space_id=? AND user_id=? AND created_at>=? AND id=?",args).fetchone():
            raise HTTPException(404)
        checked(body.extra, db, user)
        db.execute("INSERT OR REPLACE INTO diary_drafts VALUES(?,?,?,?,?)", (*args, cipher.encrypt_json(body.model_dump())))
    else:
        db.execute("DELETE FROM diary_drafts WHERE space_id=? AND owner=? AND joined=? AND entry=?", args)
    if not body:
        collect_photos(db,user,cipher)
    db.commit()


class Message(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    parent: int | None = None


@router.get("/snapshots/{sid}/comments")
def comments(sid: int, user=User, db=DB, cipher=Key):
    snap = snapshot(db, user, sid)
    rows = db.execute("""SELECT c.*,u.display_name FROM comments c JOIN users u ON u.id=c.author
                         WHERE snapshot=? ORDER BY c.id""", (sid,))
    return {"enabled": bool(snap["discussion"]), "items": [
        dict(id=r["id"], parent=r["parent"], name=r["display_name"], text=cipher.decrypt_text(r["body"]),
             created=r["created"], removable=user["id"] in (r["author"], snap["author_id"])) for r in rows]}


@router.put("/snapshots/{sid}/discussion")
def toggle(sid: int, enabled: bool, user=User, db=DB):
    if snapshot(db, user, sid)["author_id"] != user["id"]:
        raise HTTPException(403)
    db.execute("UPDATE shared_snapshots SET discussion=? WHERE id=?", (enabled, sid))
    db.commit()


@router.post("/snapshots/{sid}/comments")
def comment(sid: int, body: Message, user=User, db=DB, cipher=Key):
    db.execute("BEGIN IMMEDIATE")
    snap = snapshot(db, user, sid)
    if not snap["discussion"] or not body.text.strip():
        raise HTTPException(422, "评论已关闭或内容为空")
    recipients = {snap["author_id"]}
    if body.parent is not None:
        parent = db.execute("SELECT author FROM comments WHERE id=? AND snapshot=?", (body.parent, sid)).fetchone()
        if not parent:
            raise HTTPException(404, "原评论不存在")
        recipients.add(parent[0])
    cur = db.execute("INSERT INTO comments(snapshot,author,parent,body,created) VALUES(?,?,?,?,?)",
                     (sid,user["id"],body.parent,cipher.encrypt_text(body.text.strip()),now_iso()))
    recipients = [uid for uid in recipients if db.execute(
        "SELECT 1 FROM space_memberships WHERE user_id=? AND space_id=? AND joined_at<=? AND left_at IS NULL",
        (uid,user["space_id"],snap["created_at"])).fetchone()]
    enqueue_event(db,cipher,space_id=user["space_id"],event_type="diary_reply" if body.parent else "diary_comment",
                  category="shared_record",actor_id=user["id"],resource_type="record",resource_id=str(sid),
                  comment_id=cur.lastrowid, dedupe_key=f"comment:{cur.lastrowid}",recipients=recipients)
    db.commit()


@router.delete("/snapshots/{sid}/comments/{cid}")
def remove(sid: int, cid: int, user=User, db=DB):
    snap = snapshot(db,user,sid)
    cur = db.execute("DELETE FROM comments WHERE id=? AND snapshot=? AND (author=? OR ?=?)",
                     (cid,sid,user["id"],snap["author_id"],user["id"]))
    if not cur.rowcount:
        raise HTTPException(403)
    db.execute("UPDATE notification_outbox SET status='cancelled' WHERE comment_id=? AND status IN ('pending','sending')", (cid,))
    db.commit()


class Writing(BaseModel):
    action: Literal["润色","续写","生成标题","总结"]
    text: str = Field(min_length=1,max_length=30000)
    confirmed: Literal[True]


def generate(db, settings, user, kind, instruction, text):
    quota = ai_quota.quotas(db, settings.timezone, user["id"])[0]
    if quota["daily_limit"] == 0:
        raise HTTPException(429, "管理员已停用此账号的 AI 功能")
    cutoff = to_iso(now_utc() - timedelta(days=1))
    recent = db.execute(
        "SELECT COUNT(*) FROM ai_usage_logs WHERE user_id=? AND kind IN ('diary_writing','moment_generate') AND created_at>=?",
        (user["id"], cutoff),
    ).fetchone()[0]
    if recent >= 30:
        raise HTTPException(429, "今天 AI 写作与起草次数已用完，请明天再试")
    sent_chars = len(instruction) + len(text)
    try:
        result = ai.chat_completion(settings, [{"role": "system", "content": instruction}, {"role": "user", "content": text}], max_tokens=4096)
    except ai.AIUnavailable as exc:
        ai.log_ai_usage(db, user, kind, [], sent_chars, "error", exc.message)
        raise HTTPException(503, "AI 暂不可用，仍可手动编辑") from exc
    ai.log_ai_usage(db, user, kind, [], sent_chars, "ok")
    return result


@router.post("/diary-writing")
def writing(body: Writing, user=User, db=DB, settings=Depends(get_ai_settings)):
    return {"text": generate(db, settings, user, "diary_writing", f"请对用户提供的日记进行{body.action}，仅输出结果。续写只输出新增部分。", body.text)}
