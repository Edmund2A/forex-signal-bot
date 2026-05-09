# SMC Trading System — Backend

Smart Money Concepts forex signal generator with:
- Real live prices via Yahoo Finance (free, no API key)
- BOS, CHOCH, Order Blocks, FVGs, Liquidity detection
- Signal scoring (0–8 pts)
- Risk management
- FastAPI REST backend

## Deploy to Render (Free)

1. Fork this repo on GitHub
2. Go to render.com → New → Web Service
3. Connect your GitHub repo
4. Set:
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `uvicorn main:app --host 0.0.0.0 --port $PORT`
   - **Runtime:** Python 3
5. Click Deploy

## API Endpoints

- `GET /api/health` — health check
- `GET /api/account` — account info
- `POST /api/signals/generate` — generate signals for all pairs
- `GET /api/signals` — latest signals
- `GET /api/analysis/{symbol}` — full top-down analysis
- `GET /api/risk/status` — risk state
- `GET /api/trades` — trade history
- `GET /api/performance` — performance stats

## Disclaimer

This system does not guarantee profits. For educational purposes only.
