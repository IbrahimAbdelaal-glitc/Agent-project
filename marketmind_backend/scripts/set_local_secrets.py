r"""Writes local secrets into marketmind_backend/.env without showing them on screen.

Usage (from marketmind_backend/):
    .venv\Scripts\python scripts\set_local_secrets.py            # keys + Meta App Secret
    .venv\Scripts\python scripts\set_local_secrets.py --tiktok   # only the TikTok Client Secret

* AUTH_SECRET_KEY and TOKEN_ENCRYPTION_KEY are generated fresh when they are empty or still hold
  the example values shown in the setup chat. Existing real values are kept (changing
  TOKEN_ENCRYPTION_KEY would make already connected accounts unreadable). Use --force to regenerate.
* META_APP_SECRET / TIKTOK_CLIENT_SECRET are typed/pasted with hidden input (Enter = leave unchanged).
Nothing is printed except which keys were set.
"""
from __future__ import annotations

import getpass
import re
import secrets
import sys
from pathlib import Path

from cryptography.fernet import Fernet

ENV = Path(__file__).resolve().parents[1] / ".env"
EXAMPLE_VALUES = {
    "", "q3Lr8xV0mZ1kP7sT2bN9cW4eY6uA5dF8gH0jK2lM4nO=", "1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d",
    "Xk29fLmQ8vRzT1pWn7bYc3sHd6Ue0aGj4Vq5Oi2KlNt8Mw9ZrPsBe1CyDf3Hg",
}


def current(text: str, key: str) -> str:
    m = re.search(rf"(?m)^{key}=(.*)$", text)
    return m.group(1).strip() if m else ""


def put(text: str, key: str, value: str) -> str:
    line = f"{key}={value}"
    if re.search(rf"(?m)^{key}=.*$", text):
        return re.sub(rf"(?m)^{key}=.*$", lambda _m: line, text)
    return text.rstrip("\n") + "\n" + line + "\n"


def tiktok(text: str, changed: list[str]) -> str:
    secret = getpass.getpass("Paste the TikTok Client Secret (hidden; Enter = keep current): ").strip()
    if secret:
        text = put(text, "TIKTOK_CLIENT_SECRET", secret)
        changed.append("TIKTOK_CLIENT_SECRET")
    elif not current(text, "TIKTOK_CLIENT_SECRET"):
        print("Note: TIKTOK_CLIENT_SECRET is still empty; connecting TikTok will fail until it is set.")
    return text


def main() -> None:
    if not ENV.exists():
        sys.exit(f".env not found at {ENV}. Copy .env.example to .env first.")
    text = ENV.read_text(encoding="utf-8")
    changed: list[str] = []
    if "--tiktok" in sys.argv:
        text = tiktok(text, changed)
        ENV.write_text(text, encoding="utf-8")
        print("Updated: " + (", ".join(changed) if changed else "nothing"))
        return
    force = "--force" in sys.argv
    if force or current(text, "AUTH_SECRET_KEY") in EXAMPLE_VALUES or "<<" in current(text, "AUTH_SECRET_KEY"):
        text = put(text, "AUTH_SECRET_KEY", secrets.token_urlsafe(48))
        changed.append("AUTH_SECRET_KEY (new)")
    if force or current(text, "TOKEN_ENCRYPTION_KEY") in EXAMPLE_VALUES or "<<" in current(text, "TOKEN_ENCRYPTION_KEY"):
        text = put(text, "TOKEN_ENCRYPTION_KEY", Fernet.generate_key().decode())
        changed.append("TOKEN_ENCRYPTION_KEY (new: reconnect every platform afterwards)")
    secret = getpass.getpass("Paste the Meta App Secret (hidden; Enter = keep current): ").strip()
    if secret:
        if not re.fullmatch(r"[0-9a-fA-F]{32}", secret):
            print("Warning: a Meta App Secret is normally 32 hexadecimal characters; saved anyway.")
        text = put(text, "META_APP_SECRET", secret)
        changed.append("META_APP_SECRET")
    elif current(text, "META_APP_SECRET") in EXAMPLE_VALUES:
        print("Note: META_APP_SECRET is still empty or the example value; connecting Meta will fail until it is set.")
    ENV.write_text(text, encoding="utf-8")
    print("Updated: " + (", ".join(changed) if changed else "nothing"))


if __name__ == "__main__":
    main()
