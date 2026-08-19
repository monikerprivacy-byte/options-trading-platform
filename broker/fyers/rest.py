import time
import atexit
import concurrent.futures
from typing import Dict, Optional, List

import pandas as pd

from market.provider import MarketDataProvider
from broker.fyers.symbol_map import FyersSymbolMapper
from broker.fyers.auth import ensure_token
from core.config import FYERS_APP_ID, PERIOD_MAP
from monitoring.circuit_breaker import CircuitBreaker, CircuitBreakerOpenError

PERIOD_DAYS = {"1mo": 30, "2mo": 61, "6mo": 183, "1y": 366, "2y": 732}

_EXECUTOR = concurrent.futures.ThreadPoolExecutor(max_workers=4)
atexit.register(lambda: _EXECUTOR.shutdown(wait=False))


class FyersRestProvider(MarketDataProvider):
    """FYERS v3 REST provider using the official SDK's FyersModel.history()."""

    def __init__(self):
        self._mapper = FyersSymbolMapper()
        self._token: Optional[str] = None
        self._model = None
        self._stats = {"calls": 0, "errors": 0, "last_call": 0}
        self._cb = CircuitBreaker("fyers_rest", failure_threshold=5, recovery_timeout=30.0)

    def _ensure_model(self) -> bool:
        from fyers_apiv3 import fyersModel
        if self._model:
            return True
        token = ensure_token()
        if not token:
            return False
        self._token = token
        self._model = fyersModel.FyersModel(
            client_id=FYERS_APP_ID,
            token=token,
            is_async=False,
            log_path="",
        )
        return True

    def fetch(self, symbol: str, timeframe: str,
              period: Optional[str] = None) -> pd.DataFrame:
        period = period or PERIOD_MAP.get(timeframe, "1mo")
        self._stats["calls"] += 1
        self._stats["last_call"] = time.time()

        if not self._ensure_model():
            return pd.DataFrame()

        fyers_sym = self._mapper.to_exchange(symbol)
        resolution = self._map_resolution(timeframe)

        import datetime
        today = datetime.date.today()
        days = PERIOD_DAYS.get(period, 100)
        from_dt = today - datetime.timedelta(days=days)

        try:
            return self._cb.call(self._do_fetch, fyers_sym, resolution, from_dt, today)
        except CircuitBreakerOpenError:
            self._stats["errors"] += 1
            logger.warning(f"FYERS circuit breaker OPEN for {symbol} {timeframe}")
            return pd.DataFrame()

    def _do_fetch(self, fyers_sym: str, resolution: str, from_dt, today) -> pd.DataFrame:
        """Actual FYERS API call wrapped by circuit breaker."""
        try:
            data = {
                "symbol": fyers_sym,
                "resolution": resolution,
                "date_format": "1",
                "range_from": from_dt.strftime("%Y-%m-%d"),
                "range_to": today.strftime("%Y-%m-%d"),
                "cont_flag": "1",
            }
            future = _EXECUTOR.submit(self._model.history, data=data)
            resp = future.result(timeout=30)
            if not isinstance(resp, dict) or resp.get("s") != "ok":
                self._stats["errors"] += 1
                return pd.DataFrame()

            candles = resp.get("candles", resp.get("Candels", []))
            if not candles:
                return pd.DataFrame()

            rows = []
            for c in candles:
                rows.append({
                    "timestamp": pd.Timestamp(c[0], unit="s", tz="Asia/Kolkata").tz_localize(None),
                    "open": c[1],
                    "high": c[2],
                    "low": c[3],
                    "close": c[4],
                    "volume": c[5],
                })
            df = pd.DataFrame(rows)
            df = df.dropna(subset=["timestamp", "open", "high", "low", "close"])
            return df
        except concurrent.futures.TimeoutError:
            self._stats["errors"] += 1
            raise
        except Exception as e:
            self._stats["errors"] += 1
            raise

    def fetch_all_timeframes(self, symbol: str) -> dict:
        result = {}
        for tf in ["1m", "5m", "15m", "1h", "4h"]:
            df = self.fetch(symbol, tf)
            if not df.empty:
                result[tf] = df
        return result

    def name(self) -> str:
        return "fyers_rest"

    def health(self) -> Dict:
        return {
            "provider": self.name(),
            "token_valid": self._model is not None,
            "calls": self._stats["calls"],
            "errors": self._stats["errors"],
            "last_call": self._stats["last_call"],
        }

    @staticmethod
    def _map_resolution(tf: str) -> str:
        mapping = {"1m": "1", "5m": "5", "15m": "15",
                   "1h": "60", "4h": "240", "1d": "D"}
        return mapping.get(tf, "60")
