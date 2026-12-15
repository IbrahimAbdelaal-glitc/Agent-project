"""Platform connections: OAuth start/callback, encrypted token storage, status, validation.

Providers: "meta" (gives the facebook + instagram connections) and "tiktok" (Login Kit for
Desktop with PKCE). X and LinkedIn were removed from scope on 2026-12-15.
Tokens are encrypted with TOKEN_ENCRYPTION_KEY before they reach SQLite and are never
returned by any method that feeds the API. Only status, account name/id, granted
scopes and expiry are exposed.
"""

from __future__ import annotations

import html
import json
import logging
import secrets
from datetime import datetime, timezone
from typing import Any, Callable, Optional

import httpx

from app.core.config import Settings
from app.core.crypto import TokenCipher, TokenCryptoError
from app.db.repository import MarketMindRepository

from .providers.base import Capability, ProviderError
from .providers.meta import FacebookPageProvider, InstagramProvider, MetaOAuth
from .providers.tiktok import TikTokOAuth, TikTokProvider, pkce_pair

log = logging.getLogger(__name__)

PLATFORMS = ("facebook", "instagram", "tiktok")
PROVIDER_OF = {"facebook": "meta", "instagram": "meta", "tiktok": "tiktok"}
PROVIDERS = ("meta", "tiktok")
# Display names used by posts/campaigns -> connection platform keys
PLATFORM_KEY = {"Facebook": "facebook", "Instagram": "instagram", "TikTok": "tiktok"}

NOTES = {
    "facebook": "Publishes text posts to a Facebook Page you manage; reads its comments and the post metrics "
                "Meta provides.",
    "instagram": "Instagram Business/Creator account linked to your Page. Posts need a public JPEG image URL; "
                 "text-only posts are not possible on Instagram.",
    "tiktok": "TikTok photo posts (JPG/WEBP from your verified URL prefix). Until TikTok audits the app, posts "
              "are private and the account must be private; private posts have no public metrics, and TikTok "
              "offers no comments API.",
}


class ConnectionError_(RuntimeError):
    def __init__(self, code: str, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.code, self.status = code, status


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _expired_within(ts: str, seconds: int) -> bool:
    try:
        when = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        return True
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return (when - datetime.now(timezone.utc)).total_seconds() <= seconds


def _expired(ts: Optional[str]) -> bool:
    if not ts:
        return False
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")) <= datetime.now(timezone.utc)
    except ValueError:
        return False


class ConnectionService:
    def __init__(self, repo: MarketMindRepository, settings: Settings,
                 client_factory: Optional[Callable[[], httpx.Client]] = None) -> None:
        self.repo, self.settings = repo, settings
        self._client_factory = client_factory

    # ---------------- helpers ----------------

    def _client(self) -> Optional[httpx.Client]:
        return self._client_factory() if self._client_factory else None

    def cipher(self) -> TokenCipher:
        try:
            return TokenCipher(self.settings.token_encryption_key)
        except TokenCryptoError as exc:
            raise ConnectionError_("not_configured", str(exc)) from exc

    def redirect_uri(self, provider: str) -> str:
        return f"{self.settings.public_base_url}/api/connections/{provider}/callback"

    def missing_settings(self, provider: str) -> list[str]:
        s = self.settings
        need = {"meta": [("META_APP_ID", s.meta_app_id), ("META_APP_SECRET", s.meta_app_secret)],
                "tiktok": [("TIKTOK_CLIENT_KEY", s.tiktok_client_key),
                           ("TIKTOK_CLIENT_SECRET", s.tiktok_client_secret)]}[provider]
        missing = [name for name, value in need if not value]
        if not s.token_encryption_key:
            missing.append("TOKEN_ENCRYPTION_KEY")
        return missing

    def _require_token_auth(self) -> None:
        if self.settings.auth_mode != "token":
            raise ConnectionError_("auth_required", "Connecting real accounts requires real login "
                                   "(AUTH_MODE=token). Development identity mode cannot protect tokens.", 403)

    def _meta_oauth(self) -> MetaOAuth:
        return MetaOAuth(self.settings.meta_app_id, self.settings.meta_app_secret,
                         self.settings.facebook_graph_version, self.redirect_uri("meta"),
                         self.settings.meta_oauth_scopes, self._client(), self.settings.social_http_timeout_seconds,
                         self.settings.meta_login_config_id)

    def _tiktok_oauth(self) -> TikTokOAuth:
        return TikTokOAuth(self.settings.tiktok_client_key, self.settings.tiktok_client_secret,
                           self.redirect_uri("tiktok"), self.settings.tiktok_scopes, self._client(),
                           self.settings.social_http_timeout_seconds)

    # ---------------- OAuth ----------------

    def start(self, owner: str, provider: str) -> dict[str, Any]:
        if provider not in PROVIDERS:
            raise ConnectionError_("not_found", f"Unknown provider '{provider}'", 404)
        self._require_token_auth()
        missing = self.missing_settings(provider)
        if missing:
            raise ConnectionError_("not_configured", "Set these values in marketmind_backend/.env and restart the "
                                   f"backend: {', '.join(missing)}")
        cipher = self.cipher()
        state = secrets.token_urlsafe(32)
        try:
            if provider == "tiktok":
                verifier, challenge = pkce_pair()
                self.repo.save_oauth_state(state, owner, provider, cipher.encrypt(verifier))
                url = self._tiktok_oauth().authorization_url(state, challenge)
            else:
                self.repo.save_oauth_state(state, owner, provider, None)
                url = self._meta_oauth().authorization_url(state)
        except ProviderError as exc:
            raise ConnectionError_(exc.kind, str(exc)) from exc
        return {"provider": provider, "authorization_url": url, "redirect_uri": self.redirect_uri(provider),
                "expires_in_seconds": 600}

    def callback(self, provider: str, state: Optional[str], code: Optional[str],
                 error: Optional[str] = None, error_description: Optional[str] = None) -> dict[str, Any]:
        """Returns {ok, title, message}. Never raises for user-facing OAuth errors."""
        if not state:
            return {"ok": False, "title": "Connection failed", "message": "Missing state parameter."}
        row = self.repo.consume_oauth_state(state, provider)
        if not row:
            return {"ok": False, "title": "Connection failed",
                    "message": "This sign-in link expired or was already used. Start again from MarketMind."}
        if error or not code:
            return {"ok": False, "title": "Connection cancelled",
                    "message": f"The platform returned: {error_description or error or 'no authorization code'}."}
        owner = row["owner_id"]
        try:
            cipher = self.cipher()
            if provider == "tiktok":
                try:
                    verifier = cipher.decrypt(row.get("verifier_enc"))
                except TokenCryptoError as exc:
                    raise ConnectionError_("reconnect_required", "The sign-in started before the encryption key "
                                           "changed. Start again from MarketMind.") from exc
                return self._tiktok_callback(owner, code, verifier or "", cipher)
            return self._meta_callback(owner, code, cipher)
        except ProviderError as exc:
            log.warning("OAuth callback failed for %s: %s", provider, exc.kind)
            return {"ok": False, "title": "Connection failed", "message": str(exc)}
        except ConnectionError_ as exc:
            return {"ok": False, "title": "Connection failed", "message": str(exc)}

    def _meta_callback(self, owner: str, code: str, cipher: TokenCipher) -> dict[str, Any]:
        oauth = self._meta_oauth()
        tok = oauth.exchange_code(code)
        user = oauth.user(tok["user_token"])
        info = oauth.debug_token(tok["user_token"])
        granted = sorted(info.get("scopes") or [])
        pages = oauth.pages(tok["user_token"])
        if not pages:
            self.repo.upsert_connection(owner, "facebook", status="error", account_id=None, account_name=None,
                                        account_type="facebook_page", scopes=granted, token_enc=None,
                                        meta={"user_name": user.get("name")})
            self.repo.update_connection_status(owner, "facebook", "error",
                                               "No Page was shared with the app. Reconnect and select your Page.")
            return {"ok": False, "title": "No Facebook Page shared",
                    "message": "Facebook did not share any Page. Start again and tick your Page in the dialog."}
        secret_meta = cipher.encrypt(json.dumps({"user_token": tok["user_token"], "pages": pages}))
        chosen = None
        if self.settings.facebook_page_id:
            chosen = next((p for p in pages if str(p["id"]) == self.settings.facebook_page_id), None)
        if chosen is None and len(pages) == 1:
            chosen = pages[0]
        if chosen is None:
            self.repo.upsert_connection(
                owner, "facebook", status="pending_selection", account_id=None, account_name=None,
                account_type="facebook_page", scopes=granted, token_enc=None, secret_meta_enc=secret_meta,
                token_expires_at=tok["expires_at"],
                meta={"user_name": user.get("name"), "user_token_expires_at": tok["expires_at"],
                      "pages": [{"id": str(p["id"]), "name": p.get("name"),
                                 "has_instagram": bool(p.get("instagram_business_account"))} for p in pages]})
            return {"ok": True, "title": "Choose your Page",
                    "message": f"{len(pages)} Pages were shared. Return to MarketMind and choose one in Settings."}
        self._store_page(owner, chosen, granted, user, tok["expires_at"], secret_meta, cipher)
        ig = chosen.get("instagram_business_account")
        extra = f" and Instagram @{ig.get('username')}" if ig else " (no Instagram Professional account is linked to it)"
        return {"ok": True, "title": "Facebook connected",
                "message": f"Connected Page '{chosen.get('name')}'{extra}. You can close this tab."}

    def _tiktok_callback(self, owner: str, code: str, verifier: str, cipher: TokenCipher) -> dict[str, Any]:
        oauth = self._tiktok_oauth()
        tok = oauth.exchange_code(code, verifier)
        missing = [s for s in ("video.publish",) if s not in tok["scopes"]]
        prov = self._tiktok_provider(tok["open_id"] or "", tok["access_token"])
        try:
            acct = prov.get_authenticated_account()
            name, extra = acct.name, acct.extra
        except ProviderError as exc:
            if exc.kind != "permission_denied":
                raise
            name, extra = tok["open_id"], {}
        self.repo.upsert_connection(
            owner, "tiktok", status="connected", account_id=tok["open_id"], account_name=name,
            account_type="tiktok_creator", scopes=tok["scopes"], token_enc=cipher.encrypt(tok["access_token"]),
            refresh_token_enc=cipher.encrypt(tok["refresh_token"]) if tok.get("refresh_token") else None,
            # token_expires_at = when a full reconnect is needed (refresh token, 365 days); the 24-hour access
            # token is refreshed automatically.
            token_expires_at=tok["refresh_expires_at"],
            meta={"access_expires_at": tok["expires_at"], "nickname": extra.get("nickname"),
                  "privacy_level_options": extra.get("privacy_level_options", [])})
        if missing:
            self.repo.update_connection_status(owner, "tiktok", "error", "TikTok did not grant: " + ", ".join(missing))
            return {"ok": False, "title": "TikTok permission missing",
                    "message": f"TikTok did not grant {', '.join(missing)}. Add the Content Posting API (Direct Post) "
                               "to the app in the TikTok developer portal and connect again."}
        return {"ok": True, "title": "TikTok connected",
                "message": f"Connected TikTok @{name}. You can close this tab."}

    def _store_page(self, owner: str, page: dict[str, Any], granted: list[str], user: dict[str, Any],
                    user_expires: Optional[str], secret_meta: Optional[str], cipher: TokenCipher) -> None:
        tasks = page.get("tasks") or []
        self.repo.upsert_connection(
            owner, "facebook", status="connected", account_id=str(page["id"]), account_name=page.get("name"),
            account_type="facebook_page", scopes=granted, token_enc=cipher.encrypt(page["access_token"]),
            # With a 60-day Login for Business configuration the Page token depends on the user token:
            # record that expiry so Settings shows when to reconnect (Verify asks Meta for the exact state).
            token_expires_at=user_expires, secret_meta_enc=secret_meta,
            meta={"user_name": user.get("name"), "tasks": tasks, "user_token_expires_at": user_expires,
                  "can_create_content": "CREATE_CONTENT" in tasks or not tasks})
        ig = page.get("instagram_business_account")
        if ig:
            self.repo.upsert_connection(
                owner, "instagram", status="connected", account_id=str(ig["id"]), account_name=ig.get("username"),
                account_type="instagram_business", scopes=[s for s in granted if s.startswith("instagram")],
                token_enc=cipher.encrypt(page["access_token"]), token_expires_at=user_expires,
                meta={"page_id": str(page["id"]), "page_name": page.get("name")})
        else:
            self.repo.delete_connection(owner, "instagram")

    def select_facebook_page(self, owner: str, page_id: str) -> dict[str, Any]:
        self._require_token_auth()
        conn = self.repo.get_platform_connection(owner, "facebook")
        if not conn or not conn.get("secret_meta_enc"):
            raise ConnectionError_("not_connected", "Connect Facebook first.", 409)
        cipher = self.cipher()
        try:
            data = json.loads(cipher.decrypt(conn["secret_meta_enc"]))
        except TokenCryptoError as exc:
            raise ConnectionError_("reconnect_required", "The saved Facebook login cannot be read because "
                                   "TOKEN_ENCRYPTION_KEY changed. Press Reconnect.", 409) from exc
        page = next((p for p in data["pages"] if str(p["id"]) == str(page_id)), None)
        if not page:
            raise ConnectionError_("not_found", "That Page was not shared with MarketMind.", 404)
        self._store_page(owner, page, conn["scopes"], {"name": conn["meta"].get("user_name")},
                         conn["meta"].get("user_token_expires_at"), conn["secret_meta_enc"], cipher)
        return self.status(owner)

    # ---------------- status / validate / disconnect ----------------

    def status(self, owner: str) -> list[dict[str, Any]]:
        rows = {c["platform"]: c for c in self.repo.connections_for(owner)}
        out = []
        for platform in PLATFORMS:
            provider = PROVIDER_OF[platform]
            c = rows.get(platform)
            status = c["status"] if c else "not_connected"
            if c and status == "connected" and _expired(c.get("token_expires_at")):
                status = "expired"
            item = {
                "platform": platform, "provider": provider, "status": status,
                "connected": status == "connected",
                "app_configured": not self.missing_settings(provider),
                "missing_settings": self.missing_settings(provider),
                "redirect_uri": self.redirect_uri(provider),
                "account": ({"id": c["account_id"], "name": c["account_name"], "type": c["account_type"]}
                            if c and c.get("account_id") else None),
                "scopes": c["scopes"] if c else [],
                "token_expires_at": c.get("token_expires_at") if c else None,
                "last_validated_at": c.get("last_validated_at") if c else None,
                "last_error": c.get("last_error") if c else None,
                "capabilities": sorted(cap.value for cap in self._capabilities(platform)),
                "notes": NOTES[platform],
            }
            if c and status == "pending_selection":
                item["pages"] = c["meta"].get("pages", [])
            if platform == "tiktok":
                item["media_url_prefix"] = self.settings.tiktok_media_url_prefix or None
                item["privacy_level"] = self.settings.tiktok_privacy_level
            if platform == "instagram" and not c and rows.get("facebook", {}).get("status") == "connected":
                item["notes"] += " Your connected Page has no linked Instagram Professional account."
            out.append(item)
        return out

    @staticmethod
    def _capabilities(platform: str) -> set:
        return {"facebook": FacebookPageProvider.capabilities, "instagram": InstagramProvider.capabilities,
                "tiktok": TikTokProvider.capabilities}[platform]

    def disconnect(self, owner: str, platform: str) -> bool:
        if platform not in PLATFORMS:
            raise ConnectionError_("not_found", f"Unknown platform '{platform}'", 404)
        if platform == "tiktok":                              # best effort: tell TikTok to revoke the token
            c = self.repo.get_platform_connection(owner, "tiktok")
            if c and c.get("token_enc"):
                try:
                    self._tiktok_oauth().revoke(self.cipher().decrypt(c["token_enc"]))
                except (ProviderError, ConnectionError_, TokenCryptoError) as exc:
                    log.info("TikTok revoke skipped: %s", exc)
        removed = self.repo.delete_connection(owner, platform)
        if platform == "facebook":
            self.repo.delete_connection(owner, "instagram")   # same Meta token
        return removed

    def validate(self, owner: str, platform: str) -> dict[str, Any]:
        """Calls the platform with the stored token and records the result."""
        try:
            prov = self.provider(owner, platform)
            acct = prov.get_authenticated_account()
            if platform == "facebook":
                info = self._meta_oauth().debug_token(prov.token)
                if not info.get("is_valid", False):
                    raise ProviderError("auth_expired", "Meta reports the Page token is no longer valid.")
            self.repo.update_connection_status(owner, platform, "connected", None, validated=True)
            return {"platform": platform, "valid": True, "account": {"id": acct.id, "name": acct.name,
                                                                     "type": acct.type},
                    "checked_at": _now_iso()}
        except ProviderError as exc:
            status = {"auth_expired": "expired", "permission_denied": "revoked"}.get(exc.kind, "error")
            if self.repo.get_platform_connection(owner, platform):
                self.repo.update_connection_status(owner, platform, status, str(exc), validated=True)
            return {"platform": platform, "valid": False, "error": exc.as_dict(), "checked_at": _now_iso()}

    # ---------------- providers for agents ----------------

    def has_connection(self, owner: str, platform: str) -> bool:
        c = self.repo.get_platform_connection(owner, platform)
        return bool(c and c["status"] == "connected" and c.get("token_enc"))

    def provider(self, owner: str, platform: str):
        c = self.repo.get_platform_connection(owner, platform)
        if not c or not c.get("token_enc"):
            raise ProviderError("not_configured", f"{platform} is not connected. Connect it in Settings first.")
        if c["status"] in ("revoked", "pending_selection"):
            raise ProviderError("auth_expired", f"{platform} connection is {c['status']}; reconnect in Settings.")
        try:
            cipher = self.cipher()
        except ConnectionError_ as exc:
            raise ProviderError("not_configured", str(exc)) from exc
        try:
            token = cipher.decrypt(c["token_enc"])
        except TokenCryptoError as exc:
            # TOKEN_ENCRYPTION_KEY changed since this account was connected: the stored token is unusable.
            raise ProviderError("auth_expired", f"The saved {platform} token cannot be read because "
                                "TOKEN_ENCRYPTION_KEY changed. Reconnect it in Settings.") from exc
        kw = {"client": self._client(), "timeout": self.settings.social_http_timeout_seconds}
        v = self.settings.facebook_graph_version
        if platform == "facebook":
            return FacebookPageProvider(c["account_id"], token, v, self.settings.facebook_post_insight_metrics, **kw)
        if platform == "instagram":
            return InstagramProvider(c["account_id"], token, v, self.settings.instagram_media_insight_metrics, **kw)
        if platform == "tiktok":
            token = self._fresh_tiktok_token(owner, c, cipher, token)
            return self._tiktok_provider(c["account_id"], token)
        raise ProviderError("unsupported", f"Unknown platform {platform}")

    def _tiktok_provider(self, open_id: str, token: str) -> TikTokProvider:
        s = self.settings
        return TikTokProvider(open_id, token, s.tiktok_media_url_prefix, s.tiktok_privacy_level, client=self._client(),
                              timeout=s.social_http_timeout_seconds, publish_wait_seconds=s.tiktok_publish_wait_seconds)

    def _fresh_tiktok_token(self, owner: str, c: dict[str, Any], cipher: TokenCipher, token: str) -> str:
        """TikTok access tokens last 24 h: refresh with the stored refresh token shortly before expiry."""
        access_expires = (c.get("meta") or {}).get("access_expires_at")
        if access_expires and not _expired_within(access_expires, 300):
            return token
        if not c.get("refresh_token_enc"):
            raise ProviderError("auth_expired", "TikTok access expired and no refresh token is stored; reconnect.")
        try:
            refresh = cipher.decrypt(c["refresh_token_enc"])
        except TokenCryptoError as exc:
            raise ProviderError("auth_expired", "The saved TikTok token cannot be read because TOKEN_ENCRYPTION_KEY "
                                "changed. Reconnect it in Settings.") from exc
        try:
            new = self._tiktok_oauth().refresh(refresh or "")
        except ProviderError as exc:
            if exc.kind in ("api_error", "invalid_input"):      # e.g. invalid_grant: refresh token revoked/expired
                raise ProviderError("auth_expired", f"TikTok refresh failed ({exc}); reconnect.") from exc
            raise
        self.repo.update_connection_tokens(owner, "tiktok", cipher.encrypt(new["access_token"]),
                                           cipher.encrypt(new["refresh_token"]) if new.get("refresh_token") else None,
                                           new["refresh_expires_at"] or c.get("token_expires_at"))
        self.repo.update_connection_meta(owner, "tiktok", {**(c.get("meta") or {}),
                                                           "access_expires_at": new["expires_at"]})
        return new["access_token"]


def callback_page(result: dict[str, Any]) -> str:
    color = "#15803d" if result.get("ok") else "#b91c1c"
    title, msg = html.escape(result.get("title", "")), html.escape(result.get("message", ""))
    return f"""<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>MarketMind – {title}</title></head>
<body style="font-family:system-ui,sans-serif;max-width:560px;margin:60px auto;padding:0 16px;line-height:1.5">
<h1 style="color:{color};font-size:22px">{title}</h1><p>{msg}</p>
<p style="color:#555">Return to the MarketMind app and press <b>Refresh</b> in Settings → Platform connections.</p>
</body></html>"""
