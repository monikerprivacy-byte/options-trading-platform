import json
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from core.config import PROJECT_ROOT

PARAMS_PATH = PROJECT_ROOT / "params.json"


class ParamStore:
    def __init__(self, path: Optional[str] = None):
        self._path = Path(path or PARAMS_PATH)
        self._data: Dict[str, Any] = {}
        self._load()

    def _load(self):
        if self._path.exists():
            try:
                raw = self._path.read_text(encoding="utf-8").strip()
                if raw:
                    self._data = json.loads(raw)
            except (json.JSONDecodeError, Exception):
                self._data = {}

    def save(self):
        self._path.write_text(
            json.dumps(self._data, indent=2, default=str),
            encoding="utf-8",
        )

    def get(self, symbol: str, key: str, default: Any = None) -> Any:
        return self._data.get(symbol, {}).get(key, default)

    def set(self, symbol: str, key: str, value: Any):
        if symbol not in self._data:
            self._data[symbol] = {}
        self._data[symbol][key] = value

    def get_params(self, symbol: str) -> Dict:
        return self._data.get(symbol, {}).copy()

    def set_params(self, symbol: str, params: Dict):
        self._data[symbol] = {**self._data.get(symbol, {}), **params}
        self.save()

    def symbols(self) -> List[str]:
        return sorted(self._data.keys())

    def all_params(self) -> Dict[str, Any]:
        return dict(self._data)

    def import_from_walkforward(self, results: Dict):
        for symbol, result in results.items():
            params = result.get("params", {})
            self.set_params(symbol, {
                **params,
                "stop_loss_atr": params.get("stop_loss_atr", 2.0),
                "take_profit_atr": params.get("take_profit_atr", 4.0),
                "level_proximity_pct": params.get("level_proximity_pct", 1.0),
                "min_trade_distance_bars": params.get("min_trade_distance_bars", 8),
                "source": "walkforward",
                "test_wr": result.get("test_wr"),
                "test_sharpe": result.get("test_sharpe"),
            })
