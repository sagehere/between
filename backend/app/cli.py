from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from .crypto import Cipher


def _write_key(path: Path, force: bool) -> int:
    if path.exists() and not force:
        print(f"密钥文件已存在：{path}。为安全起见不会覆盖；如确需重建请加 --force（旧数据将无法解密）。", file=sys.stderr)
        return 1
    path.parent.mkdir(parents=True, exist_ok=True)
    key = Cipher.generate_key()
    path.write_text(key + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass
    print(f"已生成密钥：{path}")
    print("请立即把该文件单独离线备份，并与数据库、备份文件分开保管。丢失密钥将无法解密已有敏感数据。")
    return 0


def _content_status() -> int:
    from .config import load_settings
    from .db import connect
    from .seed import CONTENT_SEED_VERSION, _content_version

    settings = load_settings()
    conn = connect(settings.db_path)
    try:
        print(f"数据库：{settings.db_path}")
        print(f"内置内容版本：{_content_version(conn) or '（未记录）'} / 当前种子版本：{CONTENT_SEED_VERSION}")
        for table in ("lessons", "topics", "creatives", "review_templates"):
            total = conn.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"]
            builtin = conn.execute(f"SELECT COUNT(*) AS n FROM {table} WHERE is_builtin = 1").fetchone()["n"]
            print(f"{table}: {total} 条（内置 {builtin} 条）")
        rows = conn.execute("SELECT id, title, intro FROM topics ORDER BY sort_order, id LIMIT 5").fetchall()
        print("前 5 个偏好主题：")
        for row in rows:
            print(f"  {row['id']}  {row['title']}  —  {row['intro'][:40]}")
    finally:
        conn.close()
    return 0


def _reseed_builtin() -> int:
    from .config import load_settings
    from .db import connect
    from .seed import seed_all

    settings = load_settings()
    conn = connect(settings.db_path)
    try:
        seed_all(conn, force_refresh=True)
    finally:
        conn.close()
    print("已按当前内置种子数据刷新内置内容（保留隐藏/显示状态与非内置内容）。")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="之间 · Between 管理工具")
    sub = parser.add_subparsers(dest="command", required=True)
    gen = sub.add_parser("generate-key", help="生成一个 Fernet 加密密钥，可分别用于数据加密或备份加密")
    gen.add_argument("--out", required=True, help="密钥文件路径")
    gen.add_argument("--force", action="store_true", help="覆盖已存在的密钥文件（危险）")
    sub.add_parser("content-status", help="查看内置内容版本与偏好主题示例（只读）")
    sub.add_parser("reseed-builtin", help="按当前种子数据刷新内置内容（保留隐藏状态与非内置内容）")
    args = parser.parse_args(argv)
    if args.command == "generate-key":
        return _write_key(Path(args.out), args.force)
    if args.command == "content-status":
        return _content_status()
    if args.command == "reseed-builtin":
        return _reseed_builtin()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
