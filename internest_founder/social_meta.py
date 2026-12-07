"""Meta (Facebook Page + Instagram professional account) over the official Graph API: webhook check, event parsing,
and the two write calls the inbox needs (reply to a comment, answer a message). Secrets come from .env only:

    META_APP_SECRET      signs every webhook (X-Hub-Signature-256); no secret = the endpoint is off
    META_VERIFY_TOKEN    the token typed in the Meta dashboard when subscribing the webhook
    META_PAGE_TOKEN      Page access token (Facebook comments + Messenger)
    META_PAGE_ID         the Page id (its own replies are skipped)
    META_IG_TOKEN        Instagram access token (Instagram API with Instagram Login)
    META_IG_USER_ID      the Instagram professional account id (its own replies are skipped)
"""
import hashlib
import hmac

from django.conf import settings

from internest_core.api_monitor import monitored_api_call
from internest_core.http_client import get_client

from .models import SocialInteraction as SI

PROVIDER = "meta_graph"


def _s(name: str) -> str:
    return getattr(settings, name, "") or ""


def _version() -> str:
    return _s("META_GRAPH_VERSION") or "v23.0"


def webhook_enabled() -> bool:
    return bool(_s("META_APP_SECRET") and _s("META_VERIFY_TOKEN"))


def verify_handshake(params) -> str | None:
    """The hub.challenge to echo back when Meta subscribes the webhook with our verify token, else None."""
    token = _s("META_VERIFY_TOKEN")
    if token and params.get("hub.mode") == "subscribe" and hmac.compare_digest(params.get("hub.verify_token", ""), token):
        return params.get("hub.challenge", "")
    return None


def signature_ok(body: bytes, header: str) -> bool:
    secret = _s("META_APP_SECRET")
    if not secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.split("=", 1)[1])


def parse(payload: dict) -> list[dict]:
    """Normalised events: {platform, kind, external_id, reply_target, author, text}. Own replies and echoes are dropped."""
    obj = payload.get("object")
    platform = {"page": SI.FACEBOOK, "instagram": SI.INSTAGRAM}.get(obj)
    if not platform:
        return []
    own = {_s("META_PAGE_ID"), _s("META_IG_USER_ID")} - {""}
    out = []
    for entry in payload.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            sender = value.get("from") or {}
            if str(sender.get("id", "")) in own:
                continue
            if platform == SI.FACEBOOK and change.get("field") == "feed" and value.get("item") == "comment" \
                    and value.get("verb") == "add":
                out.append({"platform": platform, "kind": SI.COMMENT, "external_id": value.get("comment_id", ""),
                            "reply_target": value.get("comment_id", ""), "author": sender.get("name", ""),
                            "text": value.get("message", "")})
            elif platform == SI.INSTAGRAM and change.get("field") in ("comments", "live_comments"):
                out.append({"platform": platform, "kind": SI.COMMENT, "external_id": value.get("id", ""),
                            "reply_target": value.get("id", ""), "author": sender.get("username", ""),
                            "text": value.get("text", "")})
        for event in entry.get("messaging") or []:
            message = event.get("message") or {}
            sender_id = str((event.get("sender") or {}).get("id", ""))
            if message.get("is_echo") or sender_id in own or not message.get("text"):
                continue
            out.append({"platform": platform, "kind": SI.MESSAGE, "external_id": message.get("mid", ""),
                        "reply_target": sender_id, "author": sender_id, "text": message.get("text", "")})
    return out


def _post(url: str, token: str, *, data=None, json=None):
    if not token:
        raise RuntimeError("Meta token missing in .env")
    response = monitored_api_call(PROVIDER, "social_reply", get_client().post, url, data=data, json=json,
                                  headers={"Authorization": f"Bearer {token}"})
    if response.status_code >= 400:
        raise RuntimeError(f"Meta API {response.status_code}: {response.text[:200]}")
    return response


def reply(platform: str, kind: str, target: str, text: str):
    v = _version()
    if platform == SI.FACEBOOK:
        base, token = f"https://graph.facebook.com/{v}", _s("META_PAGE_TOKEN")
        if kind == SI.COMMENT:
            return _post(f"{base}/{target}/comments", token, data={"message": text})
        return _post(f"{base}/me/messages", token, json={"recipient": {"id": target}, "messaging_type": "RESPONSE",
                                                          "message": {"text": text}})
    if platform == SI.INSTAGRAM:
        base, token = f"https://graph.instagram.com/{v}", _s("META_IG_TOKEN")
        if kind == SI.COMMENT:
            return _post(f"{base}/{target}/replies", token, data={"message": text})
        return _post(f"{base}/me/messages", token, json={"recipient": {"id": target}, "message": {"text": text}})
    raise RuntimeError(f"no reply API for {platform}")
