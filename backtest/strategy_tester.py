import pandas as pd
import numpy as np
from typing import Dict, List
from collections import deque

from backtest.replay import BarReplay
from engines.indicators import calculate_all
from engines.sr_engine import compute
from engines.volume_engine import calc_rvol
from engines.obv_engine import compute_obv_features
from engines.confluence import compute_confluence


class StrategyTester:
    def __init__(
        self,
        df_dict: Dict[str, pd.DataFrame],
        stop_loss_atr: float = 2.0,
        take_profit_atr: float = 4.0,
        max_hold_bars: int = 48,
        min_trade_distance_bars: int = 8,
        level_proximity_pct: float = 1.0,
    ):
        self.df_dict = df_dict
        self.stop_loss_atr = stop_loss_atr
        self.take_profit_atr = take_profit_atr
        self.max_hold_bars = max_hold_bars
        self.min_trade_distance_bars = min_trade_distance_bars
        self.level_proximity_pct = level_proximity_pct

    def _is_uptrend(self, ts):
        df_daily = self.df_dict.get("1d")
        if df_daily is None or df_daily.empty:
            return True
        daily = df_daily[df_daily["timestamp"] <= ts].tail(200)
        if len(daily) < 30:
            return True
        close = daily["close"].values.astype(float)
        ema20 = pd.Series(close).ewm(span=20, adjust=False).mean()
        ema50 = pd.Series(close).ewm(span=50, adjust=False).mean()
        return close[-1] > ema50.iloc[-1] and ema20.iloc[-1] > ema50.iloc[-1]

    def _is_downtrend(self, ts):
        df_daily = self.df_dict.get("1d")
        if df_daily is None or df_daily.empty:
            return True
        daily = df_daily[df_daily["timestamp"] <= ts].tail(200)
        if len(daily) < 30:
            return True
        close = daily["close"].values.astype(float)
        ema20 = pd.Series(close).ewm(span=20, adjust=False).mean()
        ema50 = pd.Series(close).ewm(span=50, adjust=False).mean()
        return close[-1] < ema50.iloc[-1] and ema20.iloc[-1] < ema50.iloc[-1]

    def run(self, direction: str = "long") -> List[Dict]:
        primary_tf = "1h"
        if primary_tf not in self.df_dict or self.df_dict[primary_tf].empty:
            return []

        df = self.df_dict[primary_tf].copy().sort_values("timestamp")
        df = calculate_all(df)
        if "atr" not in df.columns:
            return []

        is_long = direction == "long"
        trades, current_trade = [], None
        bars_since_last = 0
        replay = BarReplay(df)
        trend_cache = {}

        for bar in replay.walk_forward():
            bars_since_last += 1
            ts = bar["timestamp"]
            close = bar["close"]
            high = bar["high"]
            low = bar["low"]
            atr = float(bar.get("atr", 0) or 0)

            # exit check
            if current_trade is not None:
                bars_held = replay.index - current_trade["entry_index"]
                entry = current_trade["entry_price"]
                sl = current_trade["stop_loss"]
                tp = current_trade["take_profit"]
                trade_long = current_trade["direction"] == "long"

                if trade_long and high > current_trade.get("trail_high", entry):
                    current_trade["trail_high"] = high
                    current_trade["stop_loss"] = max(sl, high - atr * self.stop_loss_atr)

                if not trade_long and low < current_trade.get("trail_low", entry):
                    current_trade["trail_low"] = low
                    current_trade["stop_loss"] = min(sl, low + atr * self.stop_loss_atr)

                exit_reason = None
                if trade_long:
                    if low <= current_trade["stop_loss"]: exit_reason = "SL"
                    elif high >= tp: exit_reason = "TP"
                else:
                    if high >= current_trade["stop_loss"]: exit_reason = "SL"
                    elif low <= tp: exit_reason = "TP"

                if exit_reason is None and bars_held >= self.max_hold_bars:
                    exit_reason = "TIME"

                if exit_reason:
                    ep = current_trade["stop_loss"] if exit_reason == "SL" else (tp if exit_reason == "TP" else close)
                    current_trade["exit_price"] = ep
                    current_trade["exit_time"] = ts
                    current_trade["exit_reason"] = exit_reason
                    current_trade["pnl"] = ((ep/entry)-1)*100 if trade_long else (1-ep/entry)*100
                    trades.append(current_trade)
                    current_trade = None
                    bars_since_last = 0
                    continue

            if current_trade is not None or bars_since_last < self.min_trade_distance_bars:
                continue

            history = replay.get_history(200)
            if len(history) < 50:
                continue

            # trend check
            date_key = pd.Timestamp(ts).date()
            if date_key not in trend_cache:
                trend_cache[date_key] = (
                    self._is_uptrend(ts),
                    self._is_downtrend(ts),
                )
            uptrend, downtrend = trend_cache[date_key]

            if is_long and not uptrend:
                continue
            if not is_long and not downtrend:
                continue

            rsi_val = float(bar.get("rsi", 50) or 50)
            atr_valid = atr > 0.01

            # OBV
            obv_feats = compute_obv_features(history)
            obv_slope = obv_feats.get("obv_slope", 0)
            divergence = obv_feats.get("obv_divergence", "none")

            # S/R
            try:
                tf_map = {
                    tf: self.df_dict[tf][self.df_dict[tf]["timestamp"] <= ts].tail(200)
                    for tf in self.df_dict
                }
                tf_map[primary_tf] = history
                sr = compute(tf_map)
                conf = compute_confluence(sr)
                nearest_type = conf.get("nearest_type")
                nearest_dist = conf.get("nearest_dist_pct", 999)
                nearest_grade = conf.get("nearest_grade", "D")
            except Exception:
                continue

            # RVOL
            rvol = 0
            if len(history) > 21:
                rvol_df = calc_rvol(history.copy(), 20)
                if "rvol" in rvol_df.columns and not rvol_df.empty:
                    rvol = float(rvol_df["rvol"].iloc[-1])

            high_grade = nearest_grade in ("A+", "A")
            rvol_ok = rvol > 1.5

            entry = False
            if is_long:
                near_level = nearest_type == "support" and nearest_dist <= self.level_proximity_pct
                at_level = near_level and high_grade
                rsi_ok = rsi_val < 60 and rsi_val > 25

                if obv_slope > 0 and at_level and rvol_ok and rsi_ok and atr_valid:
                    entry = True
                elif divergence in ("bullish_regular", "bullish_hidden") and near_level and rsi_ok and atr_valid:
                    entry = True
                elif rsi_val < 35 and at_level and rvol_ok and atr_valid:
                    entry = True

                if entry:
                    sl = close - atr * self.stop_loss_atr
                    tp = close + atr * self.take_profit_atr
                    current_trade = {
                        "symbol": "UNKNOWN", "direction": "long",
                        "entry_time": ts, "entry_price": close,
                        "entry_index": replay.index, "bars_held": 0,
                        "exit_reason": "ACTIVE", "stop_loss": sl, "take_profit": tp,
                        "trail_high": close,
                    }
            else:
                near_level = nearest_type == "resistance" and nearest_dist <= self.level_proximity_pct
                at_level = near_level and high_grade
                rsi_ok = rsi_val > 40

                if obv_slope < 0 and at_level and rvol_ok and rsi_ok and atr_valid:
                    entry = True
                elif divergence in ("bearish_regular", "bearish_hidden") and near_level and rsi_ok and atr_valid:
                    entry = True
                elif rsi_val > 65 and at_level and rvol_ok and atr_valid:
                    entry = True

                if entry:
                    sl = close + atr * self.stop_loss_atr
                    tp = close - atr * self.take_profit_atr
                    current_trade = {
                        "symbol": "UNKNOWN", "direction": "short",
                        "entry_time": ts, "entry_price": close,
                        "entry_index": replay.index, "bars_held": 0,
                        "exit_reason": "ACTIVE", "stop_loss": sl, "take_profit": tp,
                        "trail_low": close,
                    }

            if entry:
                bars_since_last = 0
                continue

        if current_trade is not None:
            last = df.iloc[-1]
            is_long_trade = current_trade["direction"] == "long"
            pnl = ((last["close"]/current_trade["entry_price"])-1)*100 if is_long_trade else (1-last["close"]/current_trade["entry_price"])*100
            current_trade["exit_price"] = last["close"]
            current_trade["exit_time"] = last["timestamp"]
            current_trade["exit_reason"] = "EOD"
            current_trade["pnl"] = pnl
            trades.append(current_trade)

        return trades
