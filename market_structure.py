"""
market_structure.py
————————————————————
Detects Smart Money Concepts on OHLCV data:
  • Swing highs / lows
  • Market structure: HH, HL, LH, LL
  • Break of Structure (BOS) & Change of Character (CHOCH)
  • Order Blocks (OB)
  • Fair Value Gaps (FVG)
  • Liquidity Pools (equal highs/lows)
  • Support & Resistance
"""

from __future__ import annotations
import numpy as np
import pandas as pd
from dataclasses import dataclass, field
from typing import List, Optional, Tuple
from enum import Enum


class Bias(str, Enum):
    BULLISH  = "BULLISH"
    BEARISH  = "BEARISH"
    NEUTRAL  = "NEUTRAL"


@dataclass
class SwingPoint:
    index: int
    price: float
    bar_time: pd.Timestamp
    is_high: bool


@dataclass
class StructureBreak:
    break_type: str        # "BOS" or "CHOCH"
    direction: str         # "BULLISH" or "BEARISH"
    break_price: float
    break_index: int
    bar_time: pd.Timestamp


@dataclass
class OrderBlock:
    direction: str         # "BULLISH" or "BEARISH"
    top: float
    bottom: float
    midpoint: float
    origin_time: pd.Timestamp
    is_mitigated: bool = False


@dataclass
class FairValueGap:
    direction: str
    top: float
    bottom: float
    midpoint: float
    gap_time: pd.Timestamp
    is_filled: bool = False


@dataclass
class LiquidityPool:
    price: float
    is_high: bool
    count: int
    is_swept: bool = False


@dataclass
class MarketStructureResult:
    symbol: str
    timeframe: str
    bias: Bias
    swing_highs: List[SwingPoint] = field(default_factory=list)
    swing_lows: List[SwingPoint] = field(default_factory=list)
    breaks: List[StructureBreak] = field(default_factory=list)
    order_blocks: List[OrderBlock] = field(default_factory=list)
    fvgs: List[FairValueGap] = field(default_factory=list)
    liquidity_pools: List[LiquidityPool] = field(default_factory=list)
    atr: float = 0.0
    last_close: float = 0.0


class MarketStructureAnalyzer:
    def __init__(self, swing_lookback: int = 5, atr_period: int = 14):
        self.lb = swing_lookback
        self.atr_period = atr_period

    def analyze(self, df: pd.DataFrame, symbol: str, timeframe: str) -> MarketStructureResult:
        if len(df) < 50:
            return MarketStructureResult(symbol=symbol, timeframe=timeframe, bias=Bias.NEUTRAL)

        df = df.copy()
        df.columns = [c.lower() for c in df.columns]

        atr = self._atr(df)
        highs, lows = self._swings(df)
        breaks = self._breaks(df, highs, lows)
        bias = self._bias(highs, lows, breaks)
        obs = self._order_blocks(df, breaks, atr)
        fvgs = self._fvgs(df, atr)
        lps = self._liquidity(df, highs, lows, atr)

        return MarketStructureResult(
            symbol=symbol, timeframe=timeframe, bias=bias,
            swing_highs=highs[-10:], swing_lows=lows[-10:],
            breaks=breaks[-5:],
            order_blocks=[o for o in obs if not o.is_mitigated][-5:],
            fvgs=[f for f in fvgs if not f.is_filled][-5:],
            liquidity_pools=[l for l in lps if not l.is_swept][-5:],
            atr=atr, last_close=float(df["close"].iloc[-1]),
        )

    def _swings(self, df: pd.DataFrame) -> Tuple[List[SwingPoint], List[SwingPoint]]:
        highs, lows = [], []
        n, lb = len(df), self.lb
        for i in range(lb, n - lb):
            wh = df["high"].iloc[i - lb: i + lb + 1]
            if df["high"].iloc[i] == wh.max():
                highs.append(SwingPoint(i, float(df["high"].iloc[i]), df.index[i], True))
            wl = df["low"].iloc[i - lb: i + lb + 1]
            if df["low"].iloc[i] == wl.min():
                lows.append(SwingPoint(i, float(df["low"].iloc[i]), df.index[i], False))
        return highs, lows

    def _breaks(self, df, highs, lows) -> List[StructureBreak]:
        breaks = []
        closes = df["close"].values
        n = len(closes)

        for sl in lows[-20:]:
            for i in range(sl.index + 1, min(sl.index + 50, n)):
                if closes[i] < sl.price:
                    rb = self._recent_bias(highs, lows, sl.index)
                    breaks.append(StructureBreak(
                        "BOS" if rb == "BEARISH" else "CHOCH",
                        "BEARISH", sl.price, i, df.index[i]
                    ))
                    break

        for sh in highs[-20:]:
            for i in range(sh.index + 1, min(sh.index + 50, n)):
                if closes[i] > sh.price:
                    rb = self._recent_bias(highs, lows, sh.index)
                    breaks.append(StructureBreak(
                        "BOS" if rb == "BULLISH" else "CHOCH",
                        "BULLISH", sh.price, i, df.index[i]
                    ))
                    break

        breaks.sort(key=lambda b: b.break_index)
        return breaks

    def _recent_bias(self, highs, lows, idx) -> str:
        rh = [h for h in highs if h.index < idx][-3:]
        rl = [l for l in lows if l.index < idx][-3:]
        if len(rh) >= 2 and len(rl) >= 2:
            if rh[-1].price > rh[-2].price and rl[-1].price > rl[-2].price:
                return "BULLISH"
            if rh[-1].price < rh[-2].price and rl[-1].price < rl[-2].price:
                return "BEARISH"
        return "NEUTRAL"

    def _bias(self, highs, lows, breaks) -> Bias:
        if breaks:
            b = breaks[-1]
            return Bias.BULLISH if b.direction == "BULLISH" else Bias.BEARISH

        if len(highs) >= 3 and len(lows) >= 3:
            bull = (highs[-1].price > highs[-2].price and lows[-1].price > lows[-2].price)
            bear = (highs[-1].price < highs[-2].price and lows[-1].price < lows[-2].price)
            if bull: return Bias.BULLISH
            if bear: return Bias.BEARISH

        return Bias.NEUTRAL

    def _order_blocks(self, df, breaks, atr) -> List[OrderBlock]:
        obs = []
        for brk in breaks:
            if brk.break_index < 3:
                continue
            start = max(0, brk.break_index - 15)
            seg = df.iloc[start: brk.break_index]
            last_close = float(df["close"].iloc[-1])

            if brk.direction == "BULLISH":
                bears = seg[seg["close"] < seg["open"]]
                if bears.empty: continue
                c = bears.iloc[-1]
                ob = OrderBlock("BULLISH", float(c["high"]), float(c["low"]),
                                float((c["high"] + c["low"]) / 2), bears.index[-1])
                ob.is_mitigated = last_close < ob.bottom
            else:
                bulls = seg[seg["close"] > seg["open"]]
                if bulls.empty: continue
                c = bulls.iloc[-1]
                ob = OrderBlock("BEARISH", float(c["high"]), float(c["low"]),
                                float((c["high"] + c["low"]) / 2), bulls.index[-1])
                ob.is_mitigated = last_close > ob.top

            obs.append(ob)
        return obs

    def _fvgs(self, df, atr) -> List[FairValueGap]:
        fvgs = []
        min_gap = atr * 0.1 if atr > 0 else 0.0001
        for i in range(1, len(df) - 1):
            c1, c3 = df.iloc[i - 1], df.iloc[i + 1]
            if c3["low"] > c1["high"] and (c3["low"] - c1["high"]) >= min_gap:
                fvg = FairValueGap("BULLISH", float(c3["low"]), float(c1["high"]),
                                   float((c3["low"] + c1["high"]) / 2), df.index[i])
                fvg.is_filled = any(df.iloc[i + 1:]["low"] <= fvg.bottom)
                fvgs.append(fvg)
            elif c1["low"] > c3["high"] and (c1["low"] - c3["high"]) >= min_gap:
                fvg = FairValueGap("BEARISH", float(c1["low"]), float(c3["high"]),
                                   float((c1["low"] + c3["high"]) / 2), df.index[i])
                fvg.is_filled = any(df.iloc[i + 1:]["high"] >= fvg.top)
                fvgs.append(fvg)
        return fvgs

    def _liquidity(self, df, highs, lows, atr) -> List[LiquidityPool]:
        pools = []
        tol = atr * 0.5 if atr > 0 else 0.001
        last_close = float(df["close"].iloc[-1])

        seen_h, seen_l = set(), set()
        for i, sh in enumerate(highs):
            if i in seen_h: continue
            cluster = [j for j, o in enumerate(highs) if j != i and abs(o.price - sh.price) <= tol]
            if cluster:
                [seen_h.add(j) for j in cluster]
                avg = sum(highs[j].price for j in [i] + cluster) / (len(cluster) + 1)
                pools.append(LiquidityPool(avg, True, len(cluster) + 1, last_close > avg))

        for i, sl in enumerate(lows):
            if i in seen_l: continue
            cluster = [j for j, o in enumerate(lows) if j != i and abs(o.price - sl.price) <= tol]
            if cluster:
                [seen_l.add(j) for j in cluster]
                avg = sum(lows[j].price for j in [i] + cluster) / (len(cluster) + 1)
                pools.append(LiquidityPool(avg, False, len(cluster) + 1, last_close < avg))

        return pools

    def _atr(self, df) -> float:
        if len(df) < self.atr_period + 1:
            return float(df["high"].mean() - df["low"].mean())
        h, l, c = df["high"].values, df["low"].values, df["close"].values
        tr = np.maximum(h[1:] - l[1:], np.maximum(
            np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])))
        return float(np.mean(tr[-self.atr_period:]))
