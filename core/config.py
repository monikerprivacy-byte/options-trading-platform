import json
import os
from pathlib import Path
from typing import Dict, List, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "nifty50.duckdb"
SETTINGS_PATH = PROJECT_ROOT / "settings.json"

NIFTY50_SYMBOLS: List[str] = [
    "RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "INFY.NS", "ICICIBANK.NS",
    "KOTAKBANK.NS", "SBIN.NS", "BHARTIARTL.NS", "ITC.NS", "DMART.NS",
    "BAJFINANCE.NS", "MARUTI.NS", "WIPRO.NS", "HCLTECH.NS", "AXISBANK.NS",
    "SUNPHARMA.NS", "TITAN.NS", "ADANIENT.NS", "ADANIPORTS.NS", "NTPC.NS",
    "POWERGRID.NS", "ULTRACEMCO.NS", "M&M.NS", "TRENT.NS", "BAJAJFINSV.NS",
    "HINDUNILVR.NS", "LT.NS", "ONGC.NS", "NESTLEIND.NS", "HDFCLIFE.NS",
    "SBILIFE.NS", "ASIANPAINT.NS", "BAJAJHLDNG.NS", "DRREDDY.NS", "DIVISLAB.NS",
    "COALINDIA.NS", "BRITANNIA.NS", "EICHERMOT.NS", "GRASIM.NS", "JSWSTEEL.NS",
    "TATASTEEL.NS", "TMCV.NS", "TATACONSUM.NS", "HEROMOTOCO.NS", "CIPLA.NS",
    "APOLLOHOSP.NS", "BPCL.NS", "HINDALCO.NS", "TECHM.NS", "BEL.NS",
]

TIMEFRAMES: List[str] = ["1m", "5m", "15m", "1h", "4h", "1d"]

PERIOD_MAP: Dict[str, str] = {
    "1m": "5d",
    "5m": "1mo",
    "15m": "1mo",
    "1h": "2mo",
    "4h": "6mo",
    "1d": "2y",
}

ATR_NOISE_MULT: float = 5.0
LEVEL_PROXIMITY_PCT: float = 2.5
NSE_INDEX_SYMBOL: str = "^NSEI"
LOG_LEVEL: str = "INFO"
LOG_DIR: Optional[str] = None
LOG_MAX_MB: int = 50
LOG_BACKUP_COUNT: int = 5

SETTINGS: dict = {}

# Load settings.json overrides
if SETTINGS_PATH.exists():
    try:
        raw = SETTINGS_PATH.read_text(encoding="utf-8")
        if raw.strip():
            SETTINGS = json.loads(raw)
            if SETTINGS.get("nifty50_symbols"):
                NIFTY50_SYMBOLS = SETTINGS["nifty50_symbols"]
            if SETTINGS.get("timeframes"):
                TIMEFRAMES = SETTINGS["timeframes"]
            if SETTINGS.get("period_map"):
                PERIOD_MAP.update(SETTINGS["period_map"])
            if SETTINGS.get("atr_noise_mult") is not None:
                ATR_NOISE_MULT = float(SETTINGS["atr_noise_mult"])
            if SETTINGS.get("nse_index_symbol"):
                NSE_INDEX_SYMBOL = SETTINGS["nse_index_symbol"]
            if SETTINGS.get("log_level"):
                LOG_LEVEL = SETTINGS["log_level"]
            if SETTINGS.get("log_dir"):
                LOG_DIR = SETTINGS["log_dir"]
            if SETTINGS.get("log_max_mb") is not None:
                LOG_MAX_MB = int(SETTINGS["log_max_mb"])
            if SETTINGS.get("log_backup_count") is not None:
                LOG_BACKUP_COUNT = int(SETTINGS["log_backup_count"])
    except (json.JSONDecodeError, Exception) as e:
        import warnings
        warnings.warn(f"Failed to load settings.json: {e}")

ACTIVE_UNIVERSE = os.environ.get("ACTIVE_UNIVERSE", "NIFTY50").upper()
NIFTY500_SYMBOLS_PATH = PROJECT_ROOT / "data" / "nifty500_symbols.txt"

def _load_nifty500() -> List[str]:
    if NIFTY500_SYMBOLS_PATH.exists():
        raw = NIFTY500_SYMBOLS_PATH.read_text().strip()
        if raw:
            return [s.strip() for s in raw.splitlines() if s.strip()]
    return []

NIFTY500_SYMBOLS: List[str] = _load_nifty500()
CRYPTO_SYMBOLS: List[str] = ["BTC-USD", "ETH-USD"]

def get_active_symbols() -> List[str]:
    if ACTIVE_UNIVERSE == "NIFTY500" and NIFTY500_SYMBOLS:
        return NIFTY500_SYMBOLS + CRYPTO_SYMBOLS
    return NIFTY50_SYMBOLS + CRYPTO_SYMBOLS

# Load .env if present
_env_path = PROJECT_ROOT / ".env"
if _env_path.exists():
    for line in _env_path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())

FYERS_APP_ID = os.environ.get("FYERS_APP_ID", "")
FYERS_SECRET_KEY = os.environ.get("FYERS_SECRET_KEY", "")
FYERS_REDIRECT_URI = os.environ.get("FYERS_REDIRECT_URI", "http://127.0.0.1:8501")
