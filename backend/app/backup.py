from __future__ import annotations

import argparse
import hashlib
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

LEGACY_MAGIC = b"BETWEEN-BACKUP-1\n"
MAGIC = b"BETWEEN-BACKUP-2\n"
CHUNK = 1024 * 1024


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
            "version": 2,
            "app_version": __version__,
            "created_at": now_iso(),
            "files": ["between.sqlite3"],
            "note": "本归档只包含加密数据库快照，不包含任何密钥。",
        }
        # An authenticated digest binds the order and completeness of the encrypted chunks.
        with snapshot.open("rb") as source:
            manifest["sha256"] = hashlib.file_digest(source, "sha256").hexdigest()
        pending = out / f".{uuid.uuid4().hex}.partial"
        try:
            with pending.open("xb") as dest, snapshot.open("rb") as source:
                dest.write(MAGIC)
                dest.write(fernet.encrypt(json.dumps(manifest).encode()) + b"\n")
                while chunk := source.read(CHUNK):
                    dest.write(fernet.encrypt(chunk) + b"\n")
            pending.replace(target)
        finally:
            pending.unlink(missing_ok=True)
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


def _read_archive(backup_file, backup_key, dest=None):
    fernet = _fernet(backup_key)
    try:
        with Path(backup_file).open("rb") as source:
            magic = source.readline(64)
            if magic == LEGACY_MAGIC:
                plain = fernet.decrypt(source.read())
                with tarfile.open(fileobj=io.BytesIO(plain), mode="r:gz") as tar:
                    manifest = json.load(tar.extractfile("manifest.json"))
                    if dest:
                        shutil.copyfileobj(tar.extractfile("between.sqlite3"), dest)
                    return manifest
            if magic != MAGIC:
                raise BackupError("不是由「之间」生成的加密备份文件")
            manifest = json.loads(fernet.decrypt(source.readline(65536)))
            digest = hashlib.sha256()
            while token := source.readline(CHUNK * 2):
                chunk = fernet.decrypt(token)
                digest.update(chunk)
                if dest:
                    dest.write(chunk)
            if digest.hexdigest() != manifest["sha256"]:
                raise BackupError("备份归档不完整")
            return manifest
    except (InvalidToken, KeyError, ValueError, TypeError, tarfile.TarError) as exc:
        raise BackupError("备份解密失败：备份密钥不正确，或文件已损坏") from exc


def read_backup_manifest(backup_file: str | Path, backup_key: str) -> dict:
    return _read_archive(backup_file, backup_key)


def restore_backup(backup_file: str | Path, backup_key: str, db_path: str | Path) -> dict:
    """Restore an encrypted backup into db_path. Existing DB is moved aside, not deleted."""
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    temp_db = db_path.parent / f".between-restore-{uuid.uuid4().hex}.sqlite3"
    try:
        with temp_db.open("xb") as dest:
            manifest = _read_archive(backup_file, backup_key, dest)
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
        temp_db.replace(db_path)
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
    value = os.environ.get("APP_BACKUP_KEY", "").strip()
    filename = os.environ.get("APP_BACKUP_KEY_FILE")
    if not value and filename and Path(filename).is_file():
        value = Path(filename).read_text(encoding="utf-8").strip()
    return value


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
