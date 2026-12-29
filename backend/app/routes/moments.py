from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from .. import ai
from ..deps import get_ai_settings
from ..services import members_of, active_participant_ids
from ..utc import now_iso
from .journal import DB, Key, User, generate

router = APIRouter(prefix="/moments")


class Audience(BaseModel):
    scope: Literal["private","selected","space"] = "private"
    viewers: list[int] = Field(default_factory=list, max_length=50)


class Moment(Audience):
    id: int | None = None
    revision: int = 0
    title: str = Field(max_length=100)
    day: date
    content: str = Field("",max_length=10000)
    editors: list[int] = Field(default_factory=list,max_length=50)
    sources: list[str] = Field(default_factory=list,max_length=100)


def audience(scope, viewers, owner, members, created):
    current = {m["id"] for m in members if m["joined_at"] <= created}
    if scope == "space":
        return current
    return current & ({owner} | (set(viewers) if scope == "selected" else set()))


def visible(db, user, cipher):
    members = members_of(db,user["space_id"])
    result = []
    for r in db.execute("SELECT * FROM moments WHERE space_id=? ORDER BY id DESC",(user["space_id"],)):
        m = cipher.decrypt_json(r["data"])
        allowed = audience(m["scope"],m["viewers"],r["owner"],members,r["created"])
        if user["id"] in allowed:
            result.append(dict(m,id=r["id"],revision=r["revision"],owner=r["owner"],created=r["created"],
                               editable=user["id"] == r["owner"] or user["id"] in m["editors"]))
    return members, result


@router.get("")
def listing(user=User, db=DB, cipher=Key):
    members, items = visible(db,user,cipher)
    return {"members":[dict(id=m["id"],name=m["display_name"],joined=m["joined_at"]) for m in members],
            "items":sorted(items,key=lambda m:m["day"],reverse=True),"me":user["id"]}


def materials(db,cipher,space,members,readers):
    consents = [ai.get_consents(db,m["id"],space) for m in members]
    def allowed(category):
        return len(consents)>1 and all(c[category] for c in consents)
    since = max(m["joined_at"] for m in members if m["id"] in readers)
    items = {}
    if allowed("shared_diary"):
        for r in db.execute("""SELECT * FROM shared_snapshots WHERE space_id=? AND created_at>=?
                AND revoked_at IS NULL ORDER BY id DESC LIMIT 10""",(space,since)):
            if r["kind"] == "diary_excerpt":
                items[f'd:{r["id"]}'] = r["created_at"][:10]+" "+cipher.decrypt_text(r["text_enc"])[:120]
    if allowed("plans"):
        for r in db.execute("SELECT * FROM plans WHERE space_id=? AND created_at>=? ORDER BY updated_at DESC LIMIT 40",(space,since)):
            if readers <= active_participant_ids(db,r["id"]):
                items[f'p:{r["id"]}:{r["version"]}'] = (r["scheduled_at"] or r["created_at"])[:10]+" "+cipher.decrypt_text(r["title_enc"])
    if allowed("milestones"):
        for r in db.execute("""SELECT * FROM space_badges JOIN badges USING(code)
                WHERE space_id=? AND awarded_at>=?""",(space,since)):
            items["b:"+r["code"]] = r["awarded_at"][:10]+" "+r["name"]
    return items


def context(body,db,user,cipher):
    members, items = visible(db,user,cipher)
    old = next((i for i in items if i["id"] == body.id),None)
    if body.id is not None and (not old or not old["editable"]):
        raise HTTPException(403,"无编辑权限")
    uid = user["id"]
    owner = old["owner"] if old else uid
    created = old["created"] if old else now_iso()
    if owner != uid and any(old[k] != getattr(body,k) for k in ("scope","viewers","editors")):
        raise HTTPException(403,"只有创建者可以修改权限")
    readers = audience(body.scope,body.viewers,owner,members,created)
    if uid not in readers:
        raise HTTPException(403)
    return old, readers, materials(db,cipher,user["space_id"],members,readers)


@router.post("/sources")
def sources(body: Moment, user=User, db=DB, cipher=Key):
    return context(body,db,user,cipher)[2]


@router.post("")
def save(body: Moment,user=User,db=DB,cipher=Key):
    db.execute("BEGIN IMMEDIATE")
    old, readers, available = context(body,db,user,cipher)
    if not body.title.strip():
        raise HTTPException(422,"请输入标题")
    if body.scope == "selected" and not body.viewers:
        raise HTTPException(422,"请选择成员")
    if not set(body.editors)<=readers or (body.scope=="selected" and not set(body.viewers)<=readers):
        raise HTTPException(422,"成员已离开或不可见，请调整权限")
    if old and set(old["sources"])-set(body.sources):
        if old["owner"] != user["id"] or old["content"] == body.content or old["title"] == body.title:
            raise HTTPException(409,"更换素材后请重新编写标题和正文")
    if not set(body.sources)<=available.keys():
        raise HTTPException(409,"素材授权或读者范围已变化，请清空后重新撰写")
    token = cipher.encrypt_json(body.model_dump(mode="json",exclude={"revision","id"}))
    if old:
        cur = db.execute("UPDATE moments SET data=?, revision=revision+1 WHERE id=? AND revision=?",
                         (token,body.id,body.revision))
        if not cur.rowcount:
            raise HTTPException(409,"其他成员已修改，请复制当前草稿并刷新")
    else:
        db.execute("INSERT INTO moments(space_id,owner,created,data) VALUES(?,?,?,?)",
                   (user["space_id"],user["id"],now_iso(),token))
    db.commit()
    return {"ok":True}


class Prompt(BaseModel):
    moment: Moment
    mode: Literal["手动输入","自选素材","智能推荐"]
    notes: str = Field("",max_length=4000)
    selected: list[str] = Field(default_factory=list,max_length=100)


@router.post("/generate")
def suggest(body: Prompt,user=User,db=DB,cipher=Key,settings=Depends(get_ai_settings)):
    available = context(body.moment,db,user,cipher)[2]
    ids = [] if body.mode=="手动输入" else list(available) if body.mode=="智能推荐" else body.selected
    if not set(ids)<=available.keys() or (not ids and (body.mode!="手动输入" or not body.notes.strip())):
        raise HTTPException(422,"请填写经历或选择有授权的素材")
    text = "\n".join(available[i] for i in ids) if ids else body.notes
    answer = generate(db, settings, user, "moment_generate", "请根据以下资料选出一个最值得纪念的时刻。第一行只写标题，后面写纪念文案。不要编造事实。", text)
    current = context(body.moment,db,user,cipher)[2]
    if any(current.get(k)!=available[k] for k in ids):
        raise HTTPException(409,"资料已变更")
    title, _, content = answer.partition("\n")
    return {"title":title[:100],"content":content.strip() or answer,"sources":ids}
