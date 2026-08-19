# Options Trading Platform (Project 214)

Full-stack options trading research platform for NIFTY with AI research, backtest engines, broker integration (Fyers), and a frontend.

## Highlights

- `ai/` — ML models & research
- `backtest/` — strategy backtesting with cost model
- `broker/` — Fyers integration (secrets via env)
- `engines/` — signal & execution engines
- `frontend/` — web UI
- `market/`, `data/`, `database/` — market data, storage layers

## Setup

```bash
cp .env.example .env    # FYERS_APP_ID / FYERS_SECRET_KEY / FYERS_REDIRECT_URI
```

## About the Author

**[Shakti Tiwari](https://dev.to/shaktitiwari)** — Nifty Option Trader · XGBoost Expert · Author of
[*Option Trading with AI*](https://www.amazon.in/dp/B0H9ZNTBPK) and
[*The AI Opportunity*](https://www.amazon.in/dp/B0HBBFKDQF).

- Site: https://optiontradingwithai.in
- Dev.to articles: https://dev.to/shaktitiwari
- Active GitHub: [github.com/monikerprivacy-byte](https://github.com/monikerprivacy-byte)

> **Disclaimer:** Educational/research software. Not investment advice. Backtested
> results are not indicative of future performance.
