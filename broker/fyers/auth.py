import json
import time
import hashlib
import logging
import webbrowser
from typing import Optional, Dict
from urllib.parse import quote, parse_qs, urlparse

import requests

from core.config import FYERS_APP_ID, FYERS_SECRET_KEY, FYERS_REDIRECT_URI
from broker.token_store import TokenStore

logger = logging.getLogger(__name__)

# FYERS API v3 endpoints
AUTH_BASE_V3 = "https://api-t1.fyers.in/api/v3"

TOKEN_STORE = TokenStore(account="fyers")


def _app_id_hash() -> str:
    """SHA-256 hex of app_id:app_secret (per FYERS v3 spec)."""
    return hashlib.sha256(f"{FYERS_APP_ID}:{FYERS_SECRET_KEY}".encode()).hexdigest()


def generate_login_url() -> str:
    return (
        f"{AUTH_BASE_V3}/generate-authcode?"
        f"client_id={FYERS_APP_ID}&redirect_uri={quote(FYERS_REDIRECT_URI, safe='')}"
        f"&response_type=code&state=project214"
    )


def open_login_browser() -> str:
    url = generate_login_url()
    webbrowser.open(url)
    return url


def exchange_auth_code(auth_code: str, retries: int = 3) -> Optional[Dict]:
    last_err = None
    for attempt in range(retries):
        try:
            resp = requests.post(
                f"{AUTH_BASE_V3}/validate-authcode",
                json={"grant_type": "authorization_code", "appIdHash": _app_id_hash(), "code": auth_code},
                timeout=15,
            )
            data = resp.json()
            if data.get("s") == "ok":
                access_token = data["access_token"]
                meta = {
                    "expires_at": time.time() + data.get("expires_in", 86400),
                    "created_at": time.time(),
                }
                TOKEN_STORE.save(access_token, meta)
                return {"status": "ok", "access_token": access_token}
            return {"status": "error", "message": data.get("message", "unknown")}
        except requests.exceptions.Timeout:
            last_err = "timeout"
            time.sleep(2 ** attempt)
        except requests.exceptions.ConnectionError:
            last_err = "connection_error"
            time.sleep(2 ** attempt)
        except Exception as e:
            return {"status": "error", "message": str(e)}
    return {"status": "error", "message": f"exchange failed after {retries} retries: {last_err}"}


def get_valid_token() -> Optional[str]:
    if TOKEN_STORE.is_valid():
        data = TOKEN_STORE.load()
        if data:
            return data["token"]
    return None


def ensure_token() -> Optional[str]:
    token = get_valid_token()
    if token:
        return token
    logger.warning("FYERS token expired. Re-authenticate via /api/fyers/auth URL.")
    return None


def validate_token(access_token: str) -> bool:
    """Check token by calling profile endpoint."""
    try:
        resp = requests.get(
            f"{AUTH_BASE_V3}/profile",
            headers={"Authorization": f"{FYERS_APP_ID}:{access_token}"},
            timeout=15,
        )
        return resp.status_code == 200
    except Exception as e:
        logger.error(f"Token validation failed: {e}")
        return False
