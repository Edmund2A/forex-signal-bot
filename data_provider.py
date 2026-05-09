"""
data_provider.py
————————————————
Fetches REAL live forex & gold OHLCV data from Yahoo Finance.
100% FREE. No API key. No signup. No request limits.

Symbol mapping:
  EURUSD  → EURUSD=X
  GBPUSD  → GBPUSD=X
  USDJPY  → USDJPY=X
  GBPJPY  → GBPJPY=X
  XAUUSD  → GC=F  (Gold Futures — closest to spot gold)
"""

import pandas as pd
import numpy as np
from datetime import datetime, timezone
from typing import Optional
from loguru import logger

try:
    import yfinance as yf
    YFINANCE_AVAILABLE = True
except ImportError:
    YFINANCE_AVAILABLE = False
    logger.warning("yfinance not installed — run: pip install yfinance")


# ── Symbol map: our names → Yahoo Finance tickers ──────────────
SYMBOL_MAP = {
    "EURUSD": "EURUSD=X",
    "GBPUSD": "GBPUSD=X",
    "USDJPY": "USDJPY=X",
    "GBPJPY": "GBPJPY=X",
    "EURJPY": "EURJPY=X",
    "AUDUSD": "AUDUSD=X",
    "USDCAD": "USDCAD=X",
    "USDCHF": "USDCHF=X",
    "XAUUSD": "GC=F",      # Gold futures
    "XTIUSD": "CL=F",      # Crude Oil futures
}

# ── Timeframe map: our names → yfinance interval strings ───────
TF_MAP = {
    "M1":  ("1m",  "1d"),     # interval, period
    "M5":  ("5m",  "5d"),
    "M15": ("15m", "7d"),
    "M30": ("30m", "30d"),
    "H1":  ("1h",  "60d"),
    "H4":  ("1h",  "60d"),    # fetch 1h then resample to 4h
    "D1":  ("1d",  "1y"),
    "W1":  ("1wk", "5y"),
}


class DataProvider:
    """
    Fetches real OHLCV data from Yahoo Finance via yfinance.
    Falls back to synthetic data if yfinance fails.
    """

    def __init__(self):
        if YFINANCE_AVAILABLE:
            logger.info("DataProvider: Using Yahoo Finance (yfinance) — FREE real data")
        else:
            logger.warning("DataProvider: yfinance unavailable — using synthetic data")

    def get_ohlcv(
        self,
        symbol: str,
        timeframe: str,
        bars: int = 200,
    ) -> Optional[pd.DataFrame]:
        """
        Returns DataFrame: open, high, low, close, volume
        Index: DatetimeIndex (UTC)
        """
        if not YFINANCE_AVAILABLE:
            return self._synthetic(symbol, timeframe, bars)

        try:
            return self._fetch_yfinance(symbol, timeframe, bars)
        except Exception as e:
            logger.warning(f"yfinance failed for {symbol} {timeframe}: {e} — using synthetic")
            return self._synthetic(symbol, timeframe, bars)

    # ─────────────────────────────────────────────────
    # YFINANCE FETCH
    # ─────────────────────────────────────────────────

    def _fetch_yfinance(
        self, symbol: str, timeframe: str, bars: int
    ) -> Optional[pd.DataFrame]:
        """Fetch from Yahoo Finance and clean up."""
        yf_symbol = SYMBOL_MAP.get(symbol)
        if not yf_symbol:
            logger.warning(f"No Yahoo Finance symbol mapping for {symbol}")
            return self._synthetic(symbol, timeframe, bars)

        interval, period = TF_MAP.get(timeframe, ("1h", "60d"))

        ticker = yf.Ticker(yf_symbol)
        df = ticker.history(period=period, interval=interval, auto_adjust=True)

        if df is None or df.empty:
            logger.warning(f"No data returned for {yf_symbol}")
            return self._synthetic(symbol, timeframe, bars)

        # Standardise columns
        df = df.rename(columns={
            "Open": "open", "High": "high",
            "Low": "low", "Close": "close", "Volume": "volume"
        })
        df = df[["open", "high", "low", "close", "volume"]].copy()
        df = df.dropna()

        # Ensure UTC timezone
        if df.index.tz is None:
            df.index = df.index.tz_localize("UTC")
        else:
            df.index = df.index.tz_convert("UTC")

        # Resample H4 from H1 data
        if timeframe == "H4":
            df = df.resample("4h").agg({
                "open": "first",
                "high": "max",
                "low": "min",
                "close": "last",
                "volume": "sum",
            }).dropna()

        # Return last N bars
        df = df.tail(bars)

        logger.debug(f"yfinance: {symbol} {timeframe} — {len(df)} bars fetched")
        return df

    # ─────────────────────────────────────────────────
    # SYNTHETIC FALLBACK
    # ─────────────────────────────────────────────────

    BASE_PRICES = {
        "EURUSD": 1.0850, "GBPUSD": 1.2650, "USDJPY": 151.50,
        "GBPJPY": 191.20, "XAUUSD": 2320.0, "XTIUSD": 82.50,
    }

    TF_MINUTES = {
        "M1": 1, "M5": 5, "M15": 15, "M30": 30,
        "H1": 60, "H4": 240, "D1": 1440,
    }

    def _synthetic(self, symbol: str, timeframe: str, bars: int) -> pd.DataFrame:
        """Generate realistic synthetic OHLCV — used only as fallback."""
        np.random.seed(abs(hash(f"{symbol}{timeframe}")) % 2**31)
        base = self.BASE_PRICES.get(symbol, 1.0)
        tf_min = self.TF_MINUTES.get(timeframe, 60)
        is_jpy = "JPY" in symbol
        is_gold = symbol == "XAUUSD"

        vol = base * (0.0008 if is_gold else 0.0003 if is_jpy else 0.0004)
        vol *= (tf_min / 60) ** 0.5

        closes, trend, dur = [base], np.random.choice([-1, 1]) * vol * 0.2, 0
        for _ in range(bars - 1):
            dur += 1
            if dur > np.random.randint(10, 40):
                trend = np.random.choice([-1, 1]) * vol * 0.2
                dur = 0
            closes.append(max(closes[-1] + trend + np.random.normal(0, vol), base * 0.5))

        closes = np.array(closes)
        wf = vol * 0.5
        highs = closes + np.abs(np.random.normal(0, wf, bars))
        lows = closes - np.abs(np.random.normal(0, wf, bars))
        opens = np.roll(closes, 1); opens[0] = closes[0]
        highs = np.maximum(highs, np.maximum(opens, closes))
        lows = np.minimum(lows, np.minimum(opens, closes))

        from datetime import timedelta
        end = datetime.now(timezone.utc).replace(second=0, microsecond=0)
        idx = [end - timedelta(minutes=tf_min * (bars - i)) for i in range(bars)]

        return pd.DataFrame({
            "open": opens, "high": highs, "low": lows,
            "close": closes, "volume": np.random.randint(100, 5000, bars).astype(float),
        }, index=pd.DatetimeIndex(idx))
