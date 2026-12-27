from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..deps import get_cipher, get_current_user, get_db
from ..library import get_visible_topic
from ..utc import now_iso

router = APIRouter(prefix="/notes/{kind}/{target}", tags=["notes"])


class Note(BaseModel):
    text: str = Field(max_length=5000, pattern=r"\S")


def note_target(kind: Literal["lesson", "topic"], target: str, user=Depends(get_current_user), db=Depends(get_db)):
    sid = user["space_id"]
    if kind == "lesson":
        row = db.execute("SELECT 1 FROM lessons WHERE id=? AND is_published=1 AND deleted_at IS NULL",
                         (target,)).fetchone()
    else:
        row = get_visible_topic(db, sid, target)
    if not row:
        raise HTTPException(404, "课程或偏好已不可用")
    return sid, kind, target


@router.get("")
def listing(key=Depends(note_target), user=Depends(get_current_user), db=Depends(get_db), cipher=Depends(get_cipher)):
    rows = db.execute("""SELECT n.*, u.display_name FROM space_notes n JOIN users u ON u.id=n.author_id
                         WHERE n.space_id=? AND n.kind=? AND n.target=? AND n.created_at>=?
                         ORDER BY n.id DESC""", (*key, user["joined_at"]))
    return {"items": [{"id": r["id"], "author": r["display_name"], "mine": r["author_id"] == user["id"],
                       "created": r["created_at"], "text": cipher.decrypt_text(r["body_enc"])} for r in rows]}


@router.post("")
def create(body: Note, key=Depends(note_target), user=Depends(get_current_user),
           db=Depends(get_db), cipher=Depends(get_cipher)):
    cur = db.execute("""INSERT INTO space_notes(space_id,kind,target,author_id,body_enc,created_at)
                        VALUES (?,?,?,?,?,?)""", (*key, user["id"], cipher.encrypt_text(body.text.strip()), now_iso()))
    db.commit()
    return {"id": cur.lastrowid}


def owned_note(note_id: int, key=Depends(note_target), user=Depends(get_current_user), db=Depends(get_db)):
    db.execute("BEGIN IMMEDIATE")
    row = db.execute("""SELECT id FROM space_notes WHERE space_id=? AND kind=? AND target=?
                        AND author_id=? AND created_at>=? AND id=?""", (*key, user["id"], user["joined_at"], note_id)).fetchone()
    if not row:
        raise HTTPException(404, "笔记不存在或无权操作")
    return note_id


@router.put("/{note_id}")
def update(body: Note, nid=Depends(owned_note), db=Depends(get_db), cipher=Depends(get_cipher)):
    db.execute("UPDATE space_notes SET body_enc=? WHERE id=?", (cipher.encrypt_text(body.text.strip()), nid))
    db.commit()
    return {"ok": True}


@router.delete("/{note_id}")
def delete(nid=Depends(owned_note), db=Depends(get_db)):
    db.execute("DELETE FROM space_notes WHERE id=?", (nid,))
    db.commit()
    return {"ok": True}
