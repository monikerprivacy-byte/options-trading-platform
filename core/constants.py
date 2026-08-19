TRADING_HOURS = (9, 15, 15, 30)

TF_WEIGHTS = {
    "5m": 1.0,
    "15m": 2.0,
    "1h": 3.0,
    "4h": 4.0,
    "1d": 5.0,
}

TF_SORT_ORDER = ["5m", "15m", "1h", "4h", "1d"]

ALERT_LEVELS = {
    "P0_FLASH": "screen_flash",
    "P1_NOTIFY": "notification",
    "P2_WATCH": "highlight",
    "P3_PASSIVE": "info",
}

ALERT_RANK = {"P0_FLASH": 0, "P1_NOTIFY": 1, "P2_WATCH": 2, "P3_PASSIVE": 3}

INDICATOR_DEFAULTS = {
    "rsi_period": 14,
    "atr_period": 14,
    "adx_period": 14,
    "bb_period": 20,
    "bb_std": 2,
    "ema_fast": 9,
    "ema_slow": 20,
    "ema_trend": 50,
}
