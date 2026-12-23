from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import sqlite3
import sys
import tarfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

from . import __version__
from .utc import now_iso

MAGIC = b"BETWEEN-BACKUP-1\n"


class BackupError(Exception):
    pass


def _fernet(key: str) -> Fernet:
    if not key:
        raise BackupError("缺少备份密钥。请设置 APP_BACKUP_KEY 或 APP_BACKUP_KEY_FILE，且不要与数据加密密钥放在一起。")
    try:
        return Fernet(key.strip().encode("ascii"))
    except (ValueError, TypeError) as exc:
        raise BackupError("备份密钥格式不正确（需要 Fernet 密钥）") from exc


def create_backup(db_path: str | Path, backup_key: str, out_dir: str | Path) -> Path:
    """Create an encrypted, consistent SQLite backup. The archive never contains any keys."""
    db_path = Path(db_path)
    if not db_path.is_file():
        raise BackupError(f"数据库不存在：{db_path}")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    fernet = _fernet(backup_key)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    target = out / f"between-backup-{stamp}.enc"
    counter = 1
    while target.exists():
        target = out / f"between-backup-{stamp}-{counter}.enc"
        counter += 1
    snapshot = db_path.parent / f".between-backup-snapshot-{uuid.uuid4().hex}.sqlite3"
    try:
        src = sqlite3.connect(str(db_path))
        dst = sqlite3.connect(str(snapshot))
        try:
            src.backup(dst)
        finally:
            src.close()
            dst.close()
        manifest = {
            "format": "between-encrypted-backup",
            "version": 1,
            "app_version": __version__,
            "created_at": now_iso(),
            "files": ["between.sqlite3"],
            "note": "本归档只包含加密数据库快照，不包含任何密钥。",
        }
        manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            info = tarfile.TarInfo("manifest.json")
            info.size = len(manifest_bytes)
            info.mtime = 0
            tar.addfile(info, io.BytesIO(manifest_bytes))
            info2 = tarfile.TarInfo("between.sqlite3")
            data = snapshot.read_bytes()
            info2.size = len(data)
            info2.mtime = 0
            tar.addfile(info2, io.BytesIO(data))
        encrypted = MAGIC + fernet.encrypt(buf.getvalue())
        target.write_bytes(encrypted)
    finally:
        for leftover in (snapshot, Path(str(snapshot) + "-journal"), Path(str(snapshot) + "-wal"), Path(str(snapshot) + "-shm")):
            try:
                if leftover.exists():
                    leftover.unlink()
            except OSError:
                pass
    try:
        os.chmod(target, 0o600)
    except OSError:
        pass
    return target


def _decrypt_archive(backup_file: str | Path, backup_key: str) -> bytes:
    fernet = _fernet(backup_key)
    raw = Path(backup_file).read_bytes()
    if not raw.startswith(MAGIC):
        raise BackupError("不是由「之间」生成的加密备份文件")
    try:
        return fernet.decrypt(raw[len(MAGIC):])
    except InvalidToken as exc:
        raise BackupError("备份解密失败：备份密钥不正确，或文件已损坏") from exc


def read_backup_manifest(backup_file: str | Path, backup_key: str) -> dict:
    plain = _decrypt_archive(backup_file, backup_key)
    with tarfile.open(fileobj=io.BytesIO(plain), mode="r:gz") as tar:
        member = tar.getmember("manifest.json")
        return json.loads(tar.extractfile(member).read().decode("utf-8"))


def restore_backup(backup_file: str | Path, backup_key: str, db_path: str | Path) -> dict:
    """Restore an encrypted backup into db_path. Existing DB is moved aside, not deleted."""
    plain = _decrypt_archive(backup_file, backup_key)
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(plain), mode="r:gz") as tar:
        names = tar.getnames()
        if "between.sqlite3" not in names or "manifest.json" not in names:
            raise BackupError("备份归档不完整")
        manifest = json.loads(tar.extractfile("manifest.json").read().decode("utf-8"))
        db_bytes = tar.extractfile("between.sqlite3").read()
    temp_db = db_path.parent / f".between-restore-{uuid.uuid4().hex}.sqlite3"
    try:
        temp_db.write_bytes(db_bytes)
        conn = sqlite3.connect(str(temp_db))
        try:
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            if integrity != "ok":
                raise BackupError(f"还原的数据库完整性检查失败：{integrity}")
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "users" not in tables or "spaces" not in tables:
                raise BackupError("还原的数据库缺少必要的数据表")
        finally:
            conn.close()
        moved_to = None
        if db_path.exists():
            moved_to = db_path.with_name(db_path.name + ".pre-restore-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S"))
            shutil.move(str(db_path), str(moved_to))
        for suffix in ("-wal", "-shm"):
            side = Path(str(db_path) + suffix)
            if side.exists():
                side.unlink()
        shutil.copyfile(temp_db, db_path)
    finally:
        for leftover in (temp_db, Path(str(temp_db) + "-journal"), Path(str(temp_db) + "-wal"), Path(str(temp_db) + "-shm")):
            try:
                if leftover.exists():
                    leftover.unlink()
            except OSError:
                pass
    return {
        "restored_to": str(db_path),
        "previous_db_moved_to": str(moved_to) if moved_to else None,
        "manifest": manifest,
    }


def _key_from_args(args) -> str:
    if getattr(args, "key", None):
        return args.key
    if getattr(args, "key_file", None):
        return Path(args.key_file).read_text(encoding="utf-8").strip()
    for env_key, file_env in (
        ("APP_BACKUP_KEY", "APP_BACKUP_KEY_FILE"),
        ("APP_ENCRYPTION_KEY", "APP_ENCRYPTION_KEY_FILE"),
    ):
        value = os.environ.get(env_key, "").strip()
        if value:
            return value
        file_value = os.environ.get(file_env, "").strip()
        if file_value and Path(file_value).is_file():
            return Path(file_value).read_text(encoding="utf-8").strip()
    return ""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.backup", description="之间 · Between 加密备份与恢复")
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("create", help="创建加密的数据库备份")
    create.add_argument("--db", default=os.environ.get("APP_DB_PATH", "/data/between.sqlite3"))
    create.add_argument("--out", default="/data/backups")
    create.add_argument("--key", default="")
    create.add_argument("--key-file", default="")
    restore = sub.add_parser("restore", help="从加密备份恢复数据库")
    restore.add_argument("file")
    restore.add_argument("--db", default=os.environ.get("APP_DB_PATH", "/data/between.sqlite3"))
    restore.add_argument("--key", default="")
    restore.add_argument("--key-file", default="")
    info = sub.add_parser("info", help="查看加密备份的清单（需要备份密钥）")
    info.add_argument("file")
    info.add_argument("--key", default="")
    info.add_argument("--key-file", default="")
    args = parser.parse_args(argv)
    try:
        key = _key_from_args(args)
        if args.command == "create":
            path = create_backup(args.db, key, args.out)
            print(f"已创建加密备份：{path}")
            print("请把备份文件复制到与服务器和备份密钥分开的位置保存，并定期演练恢复。")
            return 0
        if args.command == "restore":
            result = restore_backup(args.file, key, args.db)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            print("恢复完成。请重启应用容器，并使用原来的数据加密密钥验证登录与解密。")
            return 0
        if args.command == "info":
            print(json.dumps(read_backup_manifest(args.file, key), ensure_ascii=False, indent=2))
            return 0
    except BackupError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
