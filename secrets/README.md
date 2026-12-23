# secrets 目录

这个目录用于存放两个 **互相独立** 的 Fernet 密钥文件（部署前生成，**不要提交到 Git**）：

- `encryption.key`：数据加密密钥，用于加密日记、偏好、复盘、计划正文等敏感字段。
- `backup.key`：备份加密密钥，仅用于加密 / 解密数据库备份归档。

在 VPS 上可以用 OpenSSL 生成：

```bash
mkdir -p secrets
openssl rand -base64 32 | tr '+/' '-_' > secrets/encryption.key
openssl rand -base64 32 | tr '+/' '-_' > secrets/backup.key
chmod 600 secrets/encryption.key secrets/backup.key
```

`docker compose` 会把这两个文件作为 Compose secrets 挂载到容器的 `/run/secrets/encryption_key` 与 `/run/secrets/backup_key`（只读）。

**请把两个密钥分别离线备份到与数据库、备份文件不同的地方。** 丢失 `encryption.key` 后，现有日记、偏好、复盘等密文将无法恢复；丢失 `backup.key` 后，加密备份无法解密。详细步骤见 [部署与维护说明](../docs/部署与维护.md)。
