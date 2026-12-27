"""Provider credentials, binding challenges and delivery."""
import logging
import re
import secrets
import threading
import time
from dataclasses import dataclass, field
from typing import Literal

import httpx

from .security import hash_token

Channel = Literal["pushplus", "telegram"]
CHANNELS = ("pushplus", "telegram")
PLUS = "https://www.pushplus.plus"
# Reserved internal target, outside the alphabet of PushPlus friend tokens.
OWNER = ":owner:"
_access_lock = threading.Lock()
_access = {}
# httpx logs the complete URL at INFO, including Telegram's bot token.
logging.getLogger("httpx").addFilter(
    lambda record: not any(host in record.getMessage() for host in ("api.telegram.org/", "www.pushplus.plus/"))
)


class PushError(Exception):
    def __init__(self, message, transient=True, retry_after=0, code=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.transient = transient
        self.retry_after = retry_after


@dataclass
class Config:
    channel: Channel
    mode: str
    token: str = field(repr=False)
    secret: str = field(default="", repr=False)

    @property
    def ready(self):
        if self.mode == "off":
            return False
        if self.channel == "telegram":
            return bool(re.fullmatch(r"\d+:[\w-]+", self.token, re.ASCII))
        return bool(self.token and self.secret)

    @property
    def sender(self):
        return hash_token(self.token.split(":")[0] if self.channel == "telegram" else self.token)


def resolve(db, settings, cipher, channel):
    row = db.execute("SELECT * FROM push_config WHERE channel=?", (channel,)).fetchone()
    if row:
        return Config(channel, row["mode"], **cipher.decrypt_json(row["credentials_enc"]))
    if channel == "telegram":
        return Config(channel, "env", settings.telegram_token)
    return Config(channel, "env", settings.pushplus_token, settings.pushplus_secret)


def binding(db, uid, channel, cfg, cipher):
    if cfg.ready:
        row = db.execute("SELECT * FROM push_bindings WHERE user_id=? AND channel=? AND sender=?",
                         (uid, channel, cfg.sender)).fetchone()
        if row and channel == "pushplus" and cipher.decrypt_text(row["target_enc"]) == OWNER:
            if not db.execute("SELECT 1 FROM users WHERE id=? AND is_admin=1", (uid,)).fetchone():
                return None
        return row


def request(settings, url, *, body=None, headers=None, params=None):
    try:
        with httpx.Client(transport=settings.push_transport, timeout=15) as client:
            response = client.request("GET" if params else "POST", url, json=body, headers=headers, params=params)
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError
    except httpx.HTTPError as exc:
        # URLs may contain the bot token. Only expose the transport error type.
        raise PushError(f"推送服务连接失败（{type(exc).__name__}）") from None
    except ValueError:
        raise PushError("推送服务返回异常", code=response.status_code) from None
    if response.is_success:
        if data.get("ok") is True and "result" in data:
            return data["result"]
        if data.get("code") == 200:
            return data.get("data")
    code = data.get("error_code", data.get("code", response.status_code))
    if not isinstance(code, int):
        code = response.status_code
    params = data.get("parameters")
    retry = params.get("retry_after") if isinstance(params, dict) else 0
    raise PushError(f"推送服务拒绝请求（{code}）", code in (429, 999) or 500 <= code < 600,
                    retry if isinstance(retry, int) else 0, code)


def telegram(settings, cfg, method, **body):
    return request(settings, f"https://api.telegram.org/bot{cfg.token}/{method}", body=body)


def access_key(settings, cfg, refresh=False):
    key = hash_token(cfg.token + ":" + cfg.secret)
    with _access_lock:
        cached = _access.get(key)
        if not refresh and cached and cached[1] > time.time() + 60:
            return cached[0]
        data = request(settings, PLUS + "/api/common/openApi/getAccessKey",
                       body={"token": cfg.token, "secretKey": cfg.secret})
        if not isinstance(data, dict):
            raise PushError("PushPlus 返回的 data 格式异常，未取得 accessKey")
        token = data.get("accessKey")
        if not isinstance(token, str) or not re.fullmatch(r"[!-~]+", token):
            raise PushError("PushPlus 未返回有效的 accessKey，请检查用户 Token、SecretKey、开放接口和安全 IP")
        # 有效期只决定缓存时长，缺失时仍可使用本次取得的凭据。
        ttl = data.get("expiresIn")
        if isinstance(ttl, str) and re.fullmatch(r"[0-9]{1,10}", ttl.strip()):
            ttl = int(ttl)
        _access.clear()
        if isinstance(ttl, (int, float)) and 60 < ttl <= 7200:
            _access[key] = (token, time.time() + ttl)
        return token


def bind_url(settings, cfg, state):
    if cfg.channel == "telegram":
        bot = telegram(settings, cfg, "getMe")
        if not isinstance(bot, dict) or not bot.get("username"):
            raise PushError("未取得机器人用户名")
        name = bot["username"]
        return f"https://t.me/{name}?start={state}"
    for refresh in (False, True):
        try:
            data = request(settings, PLUS + "/api/open/friend/getQrCode",
                           headers={"access-key": access_key(settings, cfg, refresh)},
                           params={"content": state, "second": 600, "scanCount": 1})
            url = data.get("qrCodeImgUrl") if isinstance(data, dict) else None
            if not isinstance(url, str) or not url.startswith("https://mp.weixin.qq.com/"):
                raise PushError("未取得有效二维码")
            return url
        except PushError as exc:
            if refresh or exc.code != 302:
                raise


def send(settings, cfg, target, title, content):
    if not cfg.ready or not target:
        raise PushError("请检查渠道配置和接收人", False)
    if cfg.channel == "telegram":
        telegram(settings, cfg, "sendMessage", chat_id=target, text=title + "\n" + content,
                 link_preview_options={"is_disabled": True})
    else:
        body = {"token": cfg.token, "channel": "wechat", "template": "txt", "title": title, "content": content}
        if target != OWNER:
            if not re.fullmatch("[a-zA-Z0-9_-]{1,128}", target):
                raise PushError("好友令牌无效", False)
            body["to"] = target
        request(settings, PLUS + "/send", body=body)


def challenge(db, settings, cipher, cfg, state, target):
    if not cfg.ready or not state or not target or target == OWNER or not re.fullmatch("[0-9a-f]{32}", state):
        return
    return send_challenge(db, settings, cipher, cfg, hash_token(state), target)


def send_challenge(db, settings, cipher, cfg, digest, target):
    code = f"{secrets.randbelow(1000000):06d}"
    changed = db.execute(
        """UPDATE push_requests SET target_enc=?, code_hash=?
           WHERE state_hash=? AND channel=? AND sender=? AND expires>? AND code_hash IS NULL""",
        (cipher.encrypt_text(target), hash_token(digest + code), digest, cfg.channel, cfg.sender, time.time()),
    ).rowcount
    db.commit()
    if changed:
        try:
            send(settings, cfg, target, "通知绑定验证码", f"{code}，请在发起绑定的账号页输入，请勿转发。")
        except PushError:
            db.execute("UPDATE push_requests SET target_enc=NULL,code_hash=NULL WHERE state_hash=?", (digest,))
            db.commit()
            raise
    return changed


def poll(settings, cipher, previous, offset):
    from .db import connect

    db = connect(settings.db_path)
    try:
        cfg = resolve(db, settings, cipher, "telegram")
        if not cfg.ready:
            return None, 0
        waiting = db.execute(
            """SELECT 1 FROM push_requests WHERE channel='telegram' AND sender=?
               AND expires>? AND code_hash IS NULL LIMIT 1""", (cfg.sender, time.time())
        ).fetchone()
        if not waiting:
            return None, 0
        if cfg.sender != previous:
            offset = 0
        updates = telegram(settings, cfg, "getUpdates", offset=offset, timeout=10, allowed_updates=["message"])
        for update in updates:
            msg = update.get("message", {})
            chat = msg.get("chat", {})
            command = msg.get("text", "").split()
            if chat.get("type") == "private" and len(command) == 2 and command[0] == "/start":
                try:
                    challenge(db, settings, cipher, cfg, command[1], str(chat["id"]))
                except PushError as exc:
                    if exc.transient:
                        raise PushError("发送绑定验证码失败，" + exc.message, True, exc.retry_after, exc.code) from None
                    logging.getLogger(__name__).warning("Telegram 拒绝发送绑定验证码（%s）", exc.code)
            offset = update["update_id"] + 1
        return cfg.sender, offset
    finally:
        db.close()
