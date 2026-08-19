import json
import os
import time
from typing import Optional, Dict

SERVICE_NAME = "project214"


class TokenStore:
    """Encrypted token vault using macOS Keychain (via `keyring`)."""

    def __init__(self, account: str = "fyers"):
        self.account = account
        self._keyring = None
        if os.environ.get("PROJECT214_TOKEN_BACKEND", "").lower() == "file":
            return
        try:
            import keyring
            self._keyring = keyring
        except Exception:
            pass

    def save(self, token: str, meta: Optional[Dict] = None) -> None:
        payload = {"token": token, "meta": meta or {}, "saved_at": time.time()}
        if self._keyring:
            try:
                self._keyring.set_password(SERVICE_NAME, self.account, json.dumps(payload))
                self._file_fallback("delete")
                return
            except Exception:
                self._keyring = None
        self._file_fallback("save", payload)

    def load(self) -> Optional[Dict]:
        raw = None
        if self._keyring:
            try:
                raw = self._keyring.get_password(SERVICE_NAME, self.account)
            except Exception:
                self._keyring = None
                raw = None
        if not raw:
            raw = self._file_fallback("load")
        if not raw:
            return None
        try:
            return json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            return None

    def delete(self) -> None:
        if self._keyring:
            try:
                self._keyring.delete_password(SERVICE_NAME, self.account)
            except Exception:
                pass
        self._file_fallback("delete")

    def is_valid(self) -> bool:
        data = self.load()
        if not data:
            return False
        meta = data.get("meta", {})
        expires = meta.get("expires_at", 0)
        return expires > time.time()

    def _file_fallback(self, action: str, payload: Optional[Dict] = None):
        import os
        from pathlib import Path
        fpath = Path.home() / ".project214" / f"token_{self.account}.json"
        if action == "save" and payload:
            fpath.parent.mkdir(parents=True, exist_ok=True)
            fpath.write_text(json.dumps(payload))
            os.chmod(str(fpath), 0o600)
        elif action == "load":
            if fpath.exists():
                return fpath.read_text()
            return None
        elif action == "delete":
            if fpath.exists():
                fpath.unlink()
