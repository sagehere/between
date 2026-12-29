import base64
import io
import json
import tarfile

import pytest
from cryptography.fernet import Fernet

from PIL import Image

from app import ai
from app.backup import create_backup, restore_backup
from support import create_plan


def test_diary_draft_preserves_original_version(couple):
    a = couple["a"]
    entry = a.post("/api/diary", json={"content": "原文"}).json()
    path = f"/api/diary/{entry['id']}"
    draft = f"/api/drafts/{entry['id']}"
    body = dict(title="记录", content="旧草稿", version=entry["updated_at"], extra={})
    assert a.put(draft, json=body).is_success
    assert a.put(path, json=dict(body, content="新版")).is_success
    saved = a.get(draft).json()
    assert saved["version"] == entry["updated_at"]
    assert a.put(path, json=saved).status_code == 409
    assert a.post("/api/diary", json=saved).json()["content"] == "旧草稿"
    assert a.get(path).json()["content"] == "新版"


def test_photo_share_and_discussion(env,couple):
    a,b = couple["a"], couple["b"]
    image = io.BytesIO()
    Image.new("RGB",(48,30),"purple").save(image,"PNG")
    encoded = base64.b64encode(image.getvalue()).decode()
    assert a.post("/api/photos", json={"data":"AA=="}).status_code == 422
    pics = [a.post("/api/photos",json={"data":encoded}).json()["id"] for _ in range(8)]
    body = {"title":"海边","content":"仅摘选这句话。其他文字","extra":{
        "photos":[{"id":i,"caption":f"图{i}"} for i in pics],"tags":"秘密","weather":"晴"}}
    assert b.post("/api/diary",json=body).status_code == 422
    assert a.put("/api/drafts/0",json=body).is_success
    assert b.get("/api/drafts/0").json() is None
    entry = a.post("/api/diary",json=body).json()
    path = f"/api/diary/{entry['id']}"
    share = {"mode":"excerpt","text":"仅摘选这句话","photos":pics[:6],"fields":["weather"],
             "version":entry["updated_at"],"discussion":True}
    assert a.post(path+"/share",json=dict(share,version="old")).status_code==409
    sid = a.post(path+"/share",json=share).json()["id"]
    snap = b.get("/api/snapshots").json()["items"][0]
    assert len(snap["extra"]["photos"])==6 and "秘密" not in str(snap)
    assert a.delete(path).is_success
    photo = f"/api/photos/{pics[0]}"
    assert b.get(photo).status_code == 404
    url = photo+f"?share={sid}"
    assert b.get(url).headers["content-type"] == "image/jpeg"
    assert b.get(f"/api/photos/{pics[-1]}?share={sid}").status_code==404
    base = f"/api/snapshots/{sid}"
    comments = base+"/comments"
    assert b.post(comments,json={"text":"好看"}).is_success
    cid = a.get(comments).json()["items"][0]["id"]
    assert a.post(comments,json={"text":"谢谢","parent":cid}).is_success
    assert b.put(base+"/discussion?enabled=false").status_code==403
    assert a.put(base+"/discussion?enabled=false").is_success
    assert len(b.get(comments).json()["items"])==2
    assert b.post(comments,json={"text":"关闭"}).status_code==422
    backup=create_backup(env.settings.db_path,env.backup_key,env.base/"backups")
    target=env.base/"restore.sqlite3"
    restore_backup(backup,env.backup_key,target)
    restored=env.new_app(db_path=target)
    restored.cookies.update(b.cookies)
    assert restored.get(url).content==b.get(url).content
    assert a.delete(comments+f"/{cid}").is_success
    assert a.delete(base).is_success
    assert b.get(url).status_code==b.get(comments).status_code==404


def test_moments_and_writing(couple,monkeypatch):
    a,b = couple["a"],couple["b"]
    alice,bob = couple["alice"]["id"],couple["bob"]["id"]
    calls=[]
    def mock(settings, messages, *, max_tokens):
        assert max_tokens == 4096
        calls.append(messages[-1]["content"])
        return "标题\n文案"
    monkeypatch.setattr(ai,"chat_completion",mock)
    path="/api/moments"
    body={"title":"第一次","day":"2026-01-01"}
    assert a.post(path,json=body).is_success
    assert not b.get(path).json()["items"]
    m=a.get(path).json()["items"][0]
    m.update(scope="selected",viewers=[bob],editors=[bob])
    assert a.post(path,json=m).is_success
    m=b.get(path).json()["items"][0]
    assert b.post(path,json=dict(m,scope="space")).status_code==403
    assert b.post(path,json=dict(m,title="改名")).is_success
    assert a.post(path,json=m).status_code==409
    m=a.get(path).json()["items"][0]
    assert a.post(path,json=dict(m,editors=[])).is_success
    assert b.post(path,json=m).status_code==403
    create_plan(a,alice,bob)
    for client in (a,b):
        for category in ("plans","milestones"):
            assert client.put("/api/ai/consents/"+category,json={"allowed":True}).is_success
    sources=a.post(path+"/sources",json=body).json()
    assert any(k.startswith("p:") for k in sources)
    for mode in ("手动输入","自选素材","智能推荐"):
        result=a.post(path+"/generate",json={"moment":body,"mode":mode,"notes":"手写","selected":list(sources)})
        assert result.json()["title"]=="标题"
    assert calls[0]=="手写"
    assert b.put("/api/ai/consents/plans",json={"allowed":False}).is_success
    assert a.post(path,json=dict(body,sources=list(sources))).status_code==409
    writing={"action":"润色","text":"仅本段"}
    assert a.post("/api/diary-writing",json=writing).status_code==422
    assert a.post("/api/diary-writing",json=dict(writing,confirmed=True)).is_success
    assert calls[-1]=="仅本段" and len(calls)==4


def test_legacy_backup_and_incomplete_archive(env,couple,monkeypatch):
    from app import backup
    monkeypatch.setattr(backup,"CHUNK",8192)
    db = env.settings.db_path
    archive = create_backup(db,env.backup_key,env.base)
    target = env.base / "target.sqlite3"
    restore_backup(archive,env.backup_key,target)
    before = target.read_bytes()
    lines = archive.read_bytes().splitlines(keepends=True)
    assert len(lines)>3
    archive.write_bytes(b"".join(lines[:-1]))
    with pytest.raises(backup.BackupError):
        restore_backup(archive,env.backup_key,target)
    assert before == target.read_bytes()
    payload = io.BytesIO()
    with tarfile.open(fileobj=payload,mode="w:gz") as tar:
        for name,data in [("manifest.json",json.dumps({"version":1}).encode()),("between.sqlite3",before)]:
            info=tarfile.TarInfo(name)
            info.size=len(data)
            tar.addfile(info,io.BytesIO(data))
    legacy = env.base/"old.enc"
    legacy.write_bytes(backup.LEGACY_MAGIC + Fernet(env.backup_key.encode()).encrypt(payload.getvalue()))
    assert restore_backup(legacy,env.backup_key,target)["manifest"]["version"]==1


def test_inbox_read_scope_and_removed_content(couple):
    a, b = couple["a"], couple["b"]
    entry = a.post("/api/diary", json={"title":"日记","content":"共享文字"}).json()
    sid = a.post(f"/api/diary/{entry['id']}/share", json={
        "mode":"excerpt", "text":"共享文字", "discussion":True}).json()["id"]
    path = f"/api/snapshots/{sid}/comments"
    inbox = "/api/notifications/inbox"
    for text in ("一","二","三"):
        assert b.post(path, json={"text":text}).is_success
    items = a.get(inbox).json()["items"]
    mid = items[0]["id"]
    assert b.put(f"{inbox}/{mid}/read").is_success
    assert not a.get(inbox).json()["items"][0]["read"]
    assert a.put(f"{inbox}/{mid}/read").json()["unread"] == len(items)-1
    assert a.put(f"{inbox}/{mid}/read").json()["unread"] == len(items)-1
    cid = b.get(path).json()["items"][0]["id"]
    assert b.delete(f"{path}/{cid}").is_success
    assert a.get(inbox).json()["unread"] == len(items)-2
    assert b.post(path, json={"text":"新消息"}).is_success
    assert a.put(f"{inbox}/{mid}/read?through=true").json()["unread"] == 1
    assert a.delete(f"/api/snapshots/{sid}").is_success
    assert a.get(inbox).json()["unread"] == 0
    assert not any("snapshot=" in i["path"] for i in b.get(inbox).json()["items"])


def test_diary_update_and_space_reset_collect_orphan_photos(env, couple):
    a = couple["a"]
    sid = a.get("/api/auth/me").json()["spaces"][0]["id"]
    buf = io.BytesIO()
    Image.new("RGB", (24, 24), "navy").save(buf, "PNG")
    encoded = base64.b64encode(buf.getvalue()).decode()
    p1 = a.post("/api/photos", json={"data": encoded}).json()["id"]
    p2 = a.post("/api/photos", json={"data": encoded}).json()["id"]
    entry = a.post("/api/diary", json={
        "title": "图集", "content": "内容",
        "extra": {"photos": [{"id": p1, "caption": ""}, {"id": p2, "caption": ""}]},
    }).json()
    # Removing p2 in PUT /diary/{id} deletes the orphaned photo immediately.
    updated = a.put(f"/api/diary/{entry['id']}", json={
        "title": "图集", "content": "内容", "version": entry["updated_at"],
        "extra": {"photos": [{"id": p1, "caption": ""}]},
    })
    assert updated.status_code == 200
    assert a.get(f"/api/photos/{p2}").status_code == 404
    # Share p1, delete diary, then reset shared diaries: p1 must be cleaned up too.
    assert a.post(f"/api/diary/{entry['id']}/share", json={
        "mode": "excerpt", "text": "内容", "photos": [p1], "version": updated.json()["updated_at"],
    }).status_code == 200
    assert a.delete(f"/api/diary/{entry['id']}").status_code == 200
    with env.raw_db() as db:
        assert db.execute("SELECT COUNT(*) FROM photos WHERE id=?", (p1,)).fetchone()[0] == 1
    assert a.post(f"/api/spaces/{sid}/reset", json={"categories": ["diary"]}).status_code == 200
    with env.raw_db() as db:
        assert db.execute("SELECT COUNT(*) FROM photos WHERE id=?", (p1,)).fetchone()[0] == 0


def test_writing_and_moments_respect_disabled_quota(couple, monkeypatch):
    a, b = couple["a"], couple["b"]
    bob_id = couple["bob"]["id"]
    monkeypatch.setattr(ai, "chat_completion", lambda settings, messages, *, max_tokens: "标题\n正文")
    assert a.put(f"/api/admin/ai-quotas/{bob_id}", json={"daily_limit": 0}).status_code == 200
    assert b.post("/api/diary-writing", json={"action": "润色", "text": "测试", "confirmed": True}).status_code == 429
    assert b.post("/api/moments/generate", json={
        "moment": {"title": "", "day": "2026-01-01"}, "mode": "手动输入", "notes": "测试", "selected": [],
    }).status_code == 429
