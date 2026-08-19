import numpy as np
import pandas as pd
from typing import Dict, List, Optional
from collections import deque

from backtest.replay import BarReplay
from engines.indicators import calculate_all
from engines.sr_engine import compute as compute_sr
from engines.volume_engine import calc_rvol, compute_volume_features
from engines.obv_engine import compute_obv_features
from engines.confluence import compute_confluence
from engines.smc_engine import compute_smc_features
from engines.vwap_engine import compute_vwap_features
from engines.ichimoku_signals import compute_ichimoku_signals
from engines.candle_patterns import compute_candle_patterns
from core.config import LEVEL_PROXIMITY_PCT


class ScannerStrategy:
    def __init__(
        self,
        df_dict: Dict[str, pd.DataFrame],
        stop_loss_atr: float = 3.0,
        take_profit_atr: float = 6.0,
        max_hold_bars: int = 48,
        min_trade_distance_bars: int = 8,
        # Advanced exit params
        breakeven_atr: Optional[float] = None,
        partial_tp_atr: Optional[float] = None,
        partial_tp_pct: float = 0.0,
        trail_stop: bool = False,
        signal_exits: Optional[Dict] = None,
    ):
        self.df_dict = df_dict
        self.stop_loss_atr = stop_loss_atr
        self.take_profit_atr = take_profit_atr
        self.max_hold_bars = max_hold_bars
        self.min_trade_distance_bars = min_trade_distance_bars
        self.breakeven_atr = breakeven_atr
        self.partial_tp_atr = partial_tp_atr
        self.partial_tp_pct = partial_tp_pct
        self.trail_stop = trail_stop
        self.signal_exits = signal_exits or {}
        self.level_proximity_pct = LEVEL_PROXIMITY_PCT

    def _get_exit_params(self, signal_type: str) -> dict:
        """Get exit parameters for a signal type, with fallback to defaults."""
        sig = self.signal_exits.get(signal_type, {})
        return {
            "sl_atr": sig.get("sl_atr", self.stop_loss_atr),
            "tp_atr": sig.get("tp_atr", self.take_profit_atr),
            "breakeven_atr": sig.get("breakeven_atr", self.breakeven_atr),
            "partial_tp_atr": sig.get("partial_tp_atr", self.partial_tp_atr),
            "partial_tp_pct": sig.get("partial_tp_pct", self.partial_tp_pct),
            "trail_stop": sig.get("trail_stop", self.trail_stop),
            "max_hold": sig.get("max_hold", self.max_hold_bars),
        }

    def _init_trade(self, close: float, atr: float, is_long: bool,
                    entry: Dict, replay, ts) -> Dict:
        """Initialize trade with exit parameters based on signal type."""
        sig = entry.get("type", "unknown")
        xp = self._get_exit_params(sig)

        sl = close - atr * xp["sl_atr"] if is_long else close + atr * xp["sl_atr"]
        tp = close + atr * xp["tp_atr"] if is_long else close - atr * xp["tp_atr"]

        trade = {
            "symbol": "UNKNOWN", "direction": "long" if is_long else "short",
            "entry_time": ts, "entry_price": close,
            "entry_index": replay.index, "entry_atr": atr,
            "exit_reason": "ACTIVE", "stop_loss": sl, "take_profit": tp,
            "trail_high": close if is_long else None,
            "trail_low": close if not is_long else None,
            "signal_type": sig,
            "signal_strength": entry.get("strength", 0),
            "exit_params": xp,
            "breakeven_triggered": False,
            "partial_tp_hit": False,
        }
        return trade

    def _check_exit(self, trade: Dict, high: float, low: float,
                    close: float, atr: float, bars_held: int) -> Optional[str]:
        """Check exit conditions. Returns exit reason string or None."""
        entry = trade["entry_price"]
        is_long = trade["direction"] == "long"
        xp = trade["exit_params"]
        sl = trade["stop_loss"]
        tp = trade["take_profit"]

        # Update peaks/troughs for trailing
        if is_long:
            if high > trade.get("trail_high", entry):
                trade["trail_high"] = high
                if xp["trail_stop"]:
                    trade["stop_loss"] = max(trade["stop_loss"], high - atr * xp["sl_atr"])
        else:
            if low < trade.get("trail_low", entry):
                trade["trail_low"] = low
                if xp["trail_stop"]:
                    trade["stop_loss"] = min(trade["stop_loss"], low + atr * xp["sl_atr"])

        # Breakeven trigger
        if not trade.get("breakeven_triggered") and xp["breakeven_atr"] is not None:
            if is_long:
                if high >= entry + atr * xp["breakeven_atr"]:
                    trade["breakeven_triggered"] = True
                    trade["stop_loss"] = max(trade["stop_loss"], entry * 1.001)
            else:
                if low <= entry - atr * xp["breakeven_atr"]:
                    trade["breakeven_triggered"] = True
                    trade["stop_loss"] = min(trade["stop_loss"], entry * 0.999)

        # Partial TP
        if not trade.get("partial_tp_hit") and xp["partial_tp_atr"] is not None and xp["partial_tp_pct"] > 0:
            if is_long:
                if high >= entry + atr * xp["partial_tp_atr"]:
                    trade["partial_tp_hit"] = True
                    # Record partial exit, keep rest running
            else:
                if low <= entry - atr * xp["partial_tp_atr"]:
                    trade["partial_tp_hit"] = True

        # Check SL
        if is_long:
            if low <= trade["stop_loss"]:
                return "SL"
            if high >= tp:
                return "TP"
        else:
            if high >= trade["stop_loss"]:
                return "SL"
            if low <= tp:
                return "TP"

        if bars_held >= xp["max_hold"]:
            return "TIME"

        return None

    def _close_trade(self, trade: Dict, exit_reason: str, exit_price: float,
                     ts, trades: List):
        """Finalize a trade and add to trades list."""
        entry = trade["entry_price"]
        is_long = trade["direction"] == "long"
        pnl = ((exit_price / entry) - 1) * 100 if is_long else (1 - exit_price / entry) * 100
        trade["exit_price"] = exit_price
        trade["exit_time"] = ts
        trade["exit_reason"] = exit_reason
        trade["pnl"] = pnl
        trades.append(trade)

    def run(self, direction: str = "long") -> List[Dict]:
        primary_tf = "1h"
        if primary_tf not in self.df_dict or self.df_dict[primary_tf].empty:
            return []

        df = self.df_dict[primary_tf].copy().sort_values("timestamp")
        trades, current_trade = [], None
        bars_since_last = 0
        replay = BarReplay(df)

        for bar in replay.walk_forward():
            bars_since_last += 1
            ts = bar["timestamp"]
            close = bar["close"]
            high = bar["high"]
            low = bar["low"]

            # Exit check
            if current_trade is not None:
                entry = current_trade["entry_price"]
                atr = float(bar.get("atr", current_trade.get("entry_atr", 0)))
                bars_held = replay.index - current_trade["entry_index"]

                exit_reason = self._check_exit(
                    current_trade, high, low, close, atr, bars_held
                )
                if exit_reason:
                    ep = current_trade["stop_loss"] if exit_reason == "SL" else (
                        current_trade["take_profit"] if exit_reason == "TP" else close)
                    self._close_trade(current_trade, exit_reason, ep, ts, trades)

                    # Partial TP adjustment: if partial TP was hit, close 2nd half
                    if current_trade.get("partial_tp_hit") and exit_reason in ("SL", "TIME"):
                        pass  # Already fully closed

                    current_trade = None
                    bars_since_last = 0
                    continue

            if current_trade is not None or bars_since_last < self.min_trade_distance_bars:
                continue

            # Build current data window
            current_dict = {}
            for tf_name, tf_df in self.df_dict.items():
                subset = tf_df[tf_df["timestamp"] <= ts].tail(200)
                if not subset.empty and len(subset) >= 30:
                    current_dict[tf_name] = subset.sort_values("timestamp")

            if "1h" not in current_dict:
                continue

            is_long = direction == "long"
            entry = self._check_entry(current_dict, is_long)
            if entry:
                df_1h_feat = calculate_all(current_dict["1h"].copy())
                last = df_1h_feat.iloc[-1]
                atr = float(last["atr"]) if pd.notna(last.get("atr")) else 0
                if atr <= 0.01:
                    continue

                current_trade = self._init_trade(close, atr, is_long, entry, replay, ts)
                # Partial TP: create a second half if applicable
                if current_trade["exit_params"]["partial_tp_pct"] > 0 and current_trade["exit_params"]["partial_tp_atr"] is not None:
                    current_trade["partial_tp_remaining_pct"] = 1.0 - current_trade["exit_params"]["partial_tp_pct"]
                bars_since_last = 0

        if current_trade is not None:
            last = df.iloc[-1]
            self._close_trade(current_trade, "EOD", last["close"],
                              last["timestamp"], trades)

        return trades

    def _check_entry(self, df_dict: Dict[str, pd.DataFrame], is_long: bool) -> Optional[Dict]:
        df_1h = df_dict["1h"]
        bar = df_1h.iloc[-1]
        close = float(bar["close"])

        df_1h_feat = calculate_all(df_1h.copy())
        last = df_1h_feat.iloc[-1]
        rsi = float(last["rsi"]) if pd.notna(last.get("rsi")) else 50
        atr = float(last["atr"]) if pd.notna(last.get("atr")) else 0

        # Trend context
        df_daily = df_dict.get("1d")
        if df_daily is not None and len(df_daily) >= 30:
            c = df_daily["close"].values.astype(float)
            ema20 = pd.Series(c).ewm(span=20, adjust=False).mean().values[-1]
            ema50 = pd.Series(c).ewm(span=50, adjust=False).mean().values[-1]
            in_uptrend = c[-1] > ema50 and ema20 > ema50
            in_downtrend = c[-1] < ema50 and ema20 < ema50
        else:
            in_uptrend = False
            in_downtrend = False
        neutral_trend = not in_uptrend and not in_downtrend

        # OBV
        obv_feats = compute_obv_features(df_1h_feat.tail(200).copy())
        obv_rising = obv_feats.get("obv_slope", 0) > 0
        obv_falling = obv_feats.get("obv_slope", 0) < 0
        divergence = obv_feats.get("obv_divergence", "none")

        # S/R
        sr = compute_sr(df_dict)
        conf = compute_confluence(sr)
        nearest_type = conf.get("nearest_type")
        nearest_dist = conf.get("nearest_dist_pct", 999)
        nearest_grade = conf.get("nearest_grade", "D")

        # Multi-TF RVOL
        rvol_tfs = {}
        for tf in ["1m", "5m", "15m", "1h"]:
            tf_df = df_dict.get(tf)
            if tf_df is not None and len(tf_df) > 21:
                rvol_df = calc_rvol(tf_df.tail(200).copy(), 20)
                if "rvol" in rvol_df.columns and not rvol_df.empty:
                    rvol_tfs[tf] = float(rvol_df["rvol"].iloc[-1])
                else:
                    rvol_tfs[tf] = 0
            else:
                rvol_tfs[tf] = 0

        rvol_1h = rvol_tfs.get("1h", 0)
        rvol_rising_1m = rvol_tfs.get("1m", 0) > 2.0
        rvol_rising_5m = rvol_tfs.get("5m", 0) > 1.8
        rvol_rising_15m = rvol_tfs.get("15m", 0) > 1.5
        rvol_rising_1h = rvol_1h > 1.5
        mtf_rvol_surge = rvol_rising_1m and (rvol_rising_5m or rvol_rising_15m)

        # Engine features
        smc_feats = compute_smc_features(df_1h_feat)
        vwap_feats = compute_vwap_features(df_1h_feat)
        ichi_feats = compute_ichimoku_signals(df_1h_feat)
        candle_feats = compute_candle_patterns(df_1h_feat.tail(60))
        vol_feats_1h = compute_volume_features(df_1h_feat.tail(200).copy())
        vol_spike = vol_feats_1h.get("rvol", 0) > 2.0 and vol_feats_1h.get("volume", 0) > vol_feats_1h.get("avg_volume_20", 0) * 1.5

        # Compression
        compression = False
        try:
            atr_20_vals = []
            for tf in ["5m", "15m", "1h"]:
                tf_df = df_dict.get(tf)
                if tf_df is not None and len(tf_df) > 40:
                    tf_close = tf_df["close"].values.astype(float)
                    tf_high = tf_df["high"].values.astype(float)
                    tf_low = tf_df["low"].values.astype(float)
                    tr = np.maximum(tf_high[1:] - tf_low[1:],
                                    np.maximum(np.abs(tf_high[1:] - tf_close[:-1]),
                                               np.abs(tf_low[1:] - tf_close[:-1])))
                    tr_series = pd.Series(tr).rolling(20).mean()
                    if len(tr_series) >= 40:
                        atr_now = tr_series.iloc[-1]
                        atr_prev = tr_series.iloc[-21]
                        atr_20_vals.append(atr_now / atr_prev if atr_prev > 0 else 1.0)
            low_rvol_all = all(v < 0.8 for v in rvol_tfs.values() if v >= 0)
            atr_shrinking = len(atr_20_vals) > 0 and all(v < 0.85 for v in atr_20_vals)
            compression = low_rvol_all and atr_shrinking
        except Exception:
            pass

        # Per-TF S/R
        _tf_support = {"1m": False, "5m": False, "15m": False}
        _tf_resistance = {"1m": False, "5m": False, "15m": False}
        for tf_name in ("1m", "5m", "15m"):
            tf_df = df_dict.get(tf_name)
            if tf_df is not None and len(tf_df) > 30:
                tf_sr = compute_sr({tf_name: tf_df.tail(200)})
                tf_conf = compute_confluence(tf_sr)
                tf_type = tf_conf.get("nearest_type")
                tf_dist = tf_conf.get("nearest_dist_pct", 999)
                tf_grade = tf_conf.get("nearest_grade", "D")
                is_near = tf_dist <= self.level_proximity_pct and tf_grade in ("A+", "A")
                if tf_type == "support" and is_near:
                    _tf_support[tf_name] = True
                elif tf_type == "resistance" and is_near:
                    _tf_resistance[tf_name] = True

        atr_ok = atr > 0.01

        if is_long:
            near_level = nearest_type == "support" and nearest_dist <= self.level_proximity_pct
            high_grade = nearest_grade in ("A+", "A")
            at_level = near_level and high_grade
            near_level_1m = _tf_support["1m"]
            near_level_5m = _tf_support["5m"]
            near_level_15m = _tf_support["15m"]
            mtf_level_confirmed = (near_level or near_level_15m) and (near_level_5m or near_level_1m)

            # Contra-trend guard
            if rsi > 80 and not obv_rising and "bullish" not in divergence:
                if not (mtf_level_confirmed and smc_feats.get("bos_bullish")):
                    return None

            entry, strength, trend_exempt = False, 0, False
            sigtype = None

            # 1. At level + OBV rising
            if at_level and obv_rising and atr_ok:
                entry, sigtype = True, "OBV_SUPPORT"
                strength = 2 if (rvol_1h > 1.5 or mtf_rvol_surge) else 1

            # 2. MTF level confirmed
            if mtf_level_confirmed and obv_rising and atr_ok:
                entry, sigtype = True, "MTF_LEVEL"
                strength = 3 if (rvol_1h > 2.0 or mtf_rvol_surge) else 2

            # 3. RSI oversold
            if near_level and rsi < 35 and atr_ok:
                if obv_rising:
                    entry, sigtype = True, "RSI_OVERSOLD"
                    strength = max(strength, 2)
                elif rsi < 20:
                    entry, sigtype = True, "RSI_EXTREME"

            # 4. Bullish candlestick patterns near support
            if candle_feats.get("bullish_engulfing") and near_level and atr_ok:
                entry, sigtype = True, "BULL_ENGULF"
                strength = max(strength, 2)
            if candle_feats.get("hammer") and near_level and atr_ok:
                entry, sigtype = True, "HAMMER"
                strength = max(strength, 2)
            if candle_feats.get("morning_star") and near_level and atr_ok:
                entry, sigtype = True, "MORNING_STAR"
                strength = max(strength, 3)
            if candle_feats.get("piercing") and near_level and atr_ok:
                entry, sigtype = True, "PIERCING"
                strength = max(strength, 2)

            # 5. Bullish divergence
            if "bullish" in divergence and near_level and atr_ok:
                entry, sigtype = True, "BULL_DIVERGENCE"
                trend_exempt = True
                strength = max(strength, 3)

            # 6. MTF RVOL surge near support
            if mtf_rvol_surge and near_level and atr_ok:
                entry, sigtype = True, "MTF_SURGE"
                trend_exempt = True
                strength = max(strength, 3)

            # 7. Bullish FVG
            if smc_feats.get("fvg_bullish") and near_level and atr_ok:
                entry, sigtype = True, "FVG_BULLISH"
                strength = max(strength, 2)

            # 8. Bullish BOS
            if smc_feats.get("bos_bullish") and near_level and atr_ok:
                entry, sigtype = True, "BOS_BULLISH"
                strength = max(strength, 2)

            # 9. Ichimoku bullish
            if ichi_feats.get("ichi_cloud_position") == "above" and ichi_feats.get("ichi_chikou_signal") == "bullish" and near_level and atr_ok:
                entry, sigtype = True, "ICHIMOKU_BULLISH"
                strength = max(strength, 2)

            # 10. Volume spike
            if vol_spike and atr_ok:
                entry, sigtype = True, "VOLUME_SPIKE"
                trend_exempt = True
                strength = max(strength, 1)

            # 11. Compression breakout
            if compression and near_level and atr_ok:
                entry, sigtype = True, "COMPRESSION"
                trend_exempt = True
                strength = max(strength, 1 if rvol_1h <= 1.2 and not mtf_rvol_surge else 2)

            if neutral_trend and not trend_exempt:
                strength = max(0, strength - 1)

            if not entry:
                return None
            return {"entry": True, "type": sigtype, "strength": strength}

        else:
            near_level = nearest_type == "resistance" and nearest_dist <= self.level_proximity_pct
            high_grade = nearest_grade in ("A+", "A")
            at_level = near_level and high_grade
            near_level_1m = _tf_resistance["1m"]
            near_level_5m = _tf_resistance["5m"]
            near_level_15m = _tf_resistance["15m"]
            mtf_level_confirmed = (near_level or near_level_15m) and (near_level_5m or near_level_1m)

            if rsi < 20 and not obv_falling and "bearish" not in divergence:
                if not (mtf_level_confirmed and smc_feats.get("bos_bearish")):
                    return None

            entry, strength, trend_exempt = False, 0, False
            sigtype = None

            # 1. At resistance + OBV falling
            if at_level and obv_falling and atr_ok:
                entry, sigtype = True, "OBV_RESISTANCE"
                strength = 2 if (rvol_1h > 1.5 or mtf_rvol_surge) else 1

            # 2. MTF level confirmed
            if mtf_level_confirmed and obv_falling and atr_ok:
                entry, sigtype = True, "MTF_LEVEL"
                strength = 3 if (rvol_1h > 2.0 or mtf_rvol_surge) else 2

            # 3. RSI overbought
            if near_level and rsi > 65 and atr_ok:
                if obv_falling:
                    entry, sigtype = True, "RSI_OVERBOUGHT"
                    strength = max(strength, 2)
                elif rsi > 80:
                    entry, sigtype = True, "RSI_EXTREME"

            # 4. Bearish candlestick patterns near resistance
            if candle_feats.get("bearish_engulfing") and near_level and atr_ok:
                entry, sigtype = True, "BEAR_ENGULF"
                strength = max(strength, 2)
            if candle_feats.get("shooting_star") and near_level and atr_ok:
                entry, sigtype = True, "SHOOTING_STAR"
                strength = max(strength, 2)
            if candle_feats.get("evening_star") and near_level and atr_ok:
                entry, sigtype = True, "EVENING_STAR"
                strength = max(strength, 3)
            if candle_feats.get("dark_cloud_cover") and near_level and atr_ok:
                entry, sigtype = True, "DARK_CLOUD"
                strength = max(strength, 2)
            # 5. Bearish divergence
            if "bearish" in divergence and near_level and atr_ok:
                entry, sigtype = True, "BEAR_DIVERGENCE"
                trend_exempt = True
                strength = max(strength, 3)

            # 6. MTF RVOL surge near resistance
            if mtf_rvol_surge and near_level and atr_ok:
                entry, sigtype = True, "MTF_SURGE"
                trend_exempt = True
                strength = max(strength, 3)

            # 7. Bearish FVG
            if smc_feats.get("fvg_bearish") and near_level and atr_ok:
                entry, sigtype = True, "FVG_BEARISH"
                strength = max(strength, 2)

            # 8. Bearish BOS
            if smc_feats.get("bos_bearish") and near_level and atr_ok:
                entry, sigtype = True, "BOS_BEARISH"
                strength = max(strength, 2)

            # 9. Ichimoku bearish
            if ichi_feats.get("ichi_cloud_position") == "below" and ichi_feats.get("ichi_chikou_signal") == "bearish" and near_level and atr_ok:
                entry, sigtype = True, "ICHIMOKU_BEARISH"
                strength = max(strength, 2)

            # 10. Volume spike
            if vol_spike and atr_ok:
                entry, sigtype = True, "VOLUME_SPIKE"
                trend_exempt = True
                strength = max(strength, 1)

            # 11. Compression breakdown
            if compression and near_level and atr_ok:
                entry, sigtype = True, "COMPRESSION"
                trend_exempt = True
                strength = max(strength, 1 if rvol_1h <= 1.2 and not mtf_rvol_surge else 2)

            if neutral_trend and not trend_exempt:
                strength = max(0, strength - 1)

            if not entry:
                return None
            return {"entry": True, "type": sigtype, "strength": strength}
