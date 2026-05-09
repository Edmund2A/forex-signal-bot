"""
signal_generator.py
————————————————————
Generates SMC trade signals with scoring:
  HTF bias alignment  → +2
  Strong order block  → +2
  Liquidity sweep     → +2
  FVG confluence      → +1
  Session alignment   → +1
  ─────────────────────────
  Max = 8  |  Min to trade = 6
"""

from __future__ import annotations
from dataclasses import dataclass, field
from typing import Optional, List
from datetime import datetime, timezone
from loguru import logger

from market_structure import MarketStructureAnalyzer, MarketStructureResult, Bias, OrderBlock, FairValueGap
from data_provider import DataProvider
from settings import settings


@dataclass
class TradeSignal:
    symbol: str
    direction: str               # "BUY" | "SELL"
    entry_price: float = 0.0
    stop_loss: float = 0.0
    take_profit_1: float = 0.0   # 1:1
    take_profit_2: float = 0.0   # 1:2
    take_profit_3: float = 0.0   # 1:3
    risk_reward: float = 0.0

    total_score: int = 0
    htf_alignment_score: int = 0
    order_block_score: int = 0
    liquidity_sweep_score: int = 0
    fvg_score: int = 0
    session_score: int = 0
    is_valid: bool = False

    htf_bias: str = "NEUTRAL"
    session: str = ""
    atr: float = 0.0
    reasoning: str = ""
    generated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    # Fibonacci
    fib_50: float = 0.0
    in_premium_discount: bool = False


class SignalGenerator:
    MIN_SCORE = settings.min_trade_score
    MIN_RR = 1.5

    # Session windows (UTC hours)
    LONDON_HOURS = range(8, 17)
    NY_HOURS = range(13, 22)

    def __init__(self, data_provider: DataProvider):
        self.dp = data_provider
        self.analyzer = MarketStructureAnalyzer(swing_lookback=5)

    def generate_signal(self, symbol: str) -> Optional[TradeSignal]:
        logger.info(f"Analyzing {symbol}...")

        # ── Fetch all timeframes ──────────────────────
        results = {}
        for tf, bars in [("D1", 300), ("H4", 300), ("H1", 200), ("M15", 200), ("M5", 100)]:
            df = self.dp.get_ohlcv(symbol, tf, bars)
            if df is not None and len(df) > 50:
                results[tf] = self.analyzer.analyze(df, symbol, tf)

        if len(results) < 3:
            logger.debug(f"{symbol}: Not enough timeframe data")
            return None

        # ── Determine overall bias by weighted vote ───
        weights = {"D1": 3, "H4": 2, "H1": 2, "M15": 1, "M5": 1}
        bull_w = sum(weights[tf] for tf, r in results.items() if r.bias == Bias.BULLISH)
        bear_w = sum(weights[tf] for tf, r in results.items() if r.bias == Bias.BEARISH)
        total_w = sum(weights[tf] for tf in results)

        if bull_w > bear_w and bull_w / total_w >= 0.5:
            overall_bias = Bias.BULLISH
        elif bear_w > bull_w and bear_w / total_w >= 0.5:
            overall_bias = Bias.BEARISH
        else:
            logger.debug(f"{symbol}: No clear bias")
            return None

        aligned = sum(1 for r in results.values() if r.bias == overall_bias)
        if aligned < 3:
            logger.debug(f"{symbol}: Only {aligned}/5 TFs aligned")
            return None

        direction = "BUY" if overall_bias == Bias.BULLISH else "SELL"
        session = self._get_session()
        signal = TradeSignal(symbol=symbol, direction=direction,
                             htf_bias=overall_bias.value, session=session)

        # ── Calculate entry levels ─────────────────────
        signal = self._calc_levels(signal, results)
        if signal.entry_price == 0.0:
            return None

        # ── Score ──────────────────────────────────────
        signal = self._score(signal, results, aligned, session)

        if signal.risk_reward < self.MIN_RR:
            return None

        signal.is_valid = signal.total_score >= self.MIN_SCORE
        if signal.is_valid:
            signal.reasoning = self._reasoning(signal, results)
            logger.info(f"✅ {symbol} {direction} — Score {signal.total_score}/8  RR {signal.risk_reward:.1f}")

        return signal if signal.is_valid else None

    def _calc_levels(self, signal: TradeSignal, results: dict) -> TradeSignal:
        # Get ATR from H1
        atr = results.get("H1", results.get("H4")).atr if "H1" in results else 0.001
        signal.atr = atr

        # Find entry OB from H1 or M15
        entry_ob = None
        for tf in ["H1", "M15", "M5"]:
            if tf in results and results[tf].order_blocks:
                for ob in reversed(results[tf].order_blocks):
                    if ob.direction == ("BULLISH" if signal.direction == "BUY" else "BEARISH"):
                        entry_ob = ob
                        break
            if entry_ob:
                break

        # Find entry FVG
        entry_fvg = None
        for tf in ["H1", "M15"]:
            if tf in results and results[tf].fvgs:
                for fvg in reversed(results[tf].fvgs):
                    if fvg.direction == ("BULLISH" if signal.direction == "BUY" else "BEARISH"):
                        entry_fvg = fvg
                        break
            if entry_fvg:
                break

        if entry_ob:
            if signal.direction == "BUY":
                signal.entry_price = entry_ob.top
                signal.stop_loss = entry_ob.bottom - atr * 0.3
            else:
                signal.entry_price = entry_ob.bottom
                signal.stop_loss = entry_ob.top + atr * 0.3
        elif entry_fvg:
            signal.entry_price = entry_fvg.midpoint
            if signal.direction == "BUY":
                signal.stop_loss = entry_fvg.bottom - atr * 0.3
            else:
                signal.stop_loss = entry_fvg.top + atr * 0.3
        else:
            # Use last swing point as entry reference
            ref = results.get("H1") or results.get("H4")
            if not ref:
                return signal
            if signal.direction == "BUY" and ref.swing_lows:
                signal.entry_price = ref.swing_lows[-1].price + atr * 0.5
                signal.stop_loss = ref.swing_lows[-1].price - atr * 0.3
            elif signal.direction == "SELL" and ref.swing_highs:
                signal.entry_price = ref.swing_highs[-1].price - atr * 0.5
                signal.stop_loss = ref.swing_highs[-1].price + atr * 0.3
            else:
                return signal

        risk = abs(signal.entry_price - signal.stop_loss)
        if risk <= 0:
            return signal

        if signal.direction == "BUY":
            signal.take_profit_1 = signal.entry_price + risk
            signal.take_profit_2 = signal.entry_price + risk * 2
            signal.take_profit_3 = signal.entry_price + risk * 3
        else:
            signal.take_profit_1 = signal.entry_price - risk
            signal.take_profit_2 = signal.entry_price - risk * 2
            signal.take_profit_3 = signal.entry_price - risk * 3

        signal.risk_reward = 2.0

        # Fibonacci 50% zone
        ref = results.get("H4") or results.get("D1")
        if ref and ref.swing_highs and ref.swing_lows:
            sh = ref.swing_highs[-1].price
            sl = ref.swing_lows[-1].price
            signal.fib_50 = sh - (sh - sl) * 0.5
            if signal.direction == "BUY":
                signal.in_premium_discount = signal.entry_price < signal.fib_50
            else:
                signal.in_premium_discount = signal.entry_price > signal.fib_50

        return signal

    def _score(self, signal: TradeSignal, results: dict, aligned: int, session: str) -> TradeSignal:
        score = 0

        # HTF alignment +2
        if aligned >= 3:
            signal.htf_alignment_score = 2
            score += 2

        # Order block +2
        for tf in ["H1", "M15"]:
            if tf in results and results[tf].order_blocks:
                for ob in results[tf].order_blocks:
                    if ob.direction == ("BULLISH" if signal.direction == "BUY" else "BEARISH"):
                        ob_size = ob.top - ob.bottom
                        signal.order_block_score = 2 if ob_size >= signal.atr * 0.5 else 1
                        score += signal.order_block_score
                        break
            if signal.order_block_score > 0:
                break

        # Liquidity sweep +2
        for tf in ["M15", "M5", "H1"]:
            if tf in results and results[tf].liquidity_pools:
                for lp in results[tf].liquidity_pools:
                    if lp.is_swept:
                        signal.liquidity_sweep_score = 2
                        score += 2
                        break
            if signal.liquidity_sweep_score > 0:
                break

        # FVG confluence +1
        for tf in ["H1", "M15"]:
            if tf in results and results[tf].fvgs:
                for fvg in results[tf].fvgs:
                    if fvg.direction == ("BULLISH" if signal.direction == "BUY" else "BEARISH") and not fvg.is_filled:
                        signal.fvg_score = 1
                        score += 1
                        break
            if signal.fvg_score > 0:
                break

        # Session +1
        if session in ("LONDON", "NEW_YORK", "OVERLAP"):
            signal.session_score = 1
            score += 1

        signal.total_score = score
        return signal

    def _get_session(self) -> str:
        h = datetime.now(timezone.utc).hour
        if 13 <= h < 17: return "OVERLAP"
        if 8 <= h < 17:  return "LONDON"
        if 13 <= h < 22: return "NEW_YORK"
        if 0 <= h < 9:   return "TOKYO"
        return "SYDNEY"

    def _reasoning(self, signal: TradeSignal, results: dict) -> str:
        lines = [
            f"━━━ SMC SIGNAL: {signal.symbol} {signal.direction} ━━━",
            f"",
            f"📊 TOP-DOWN BIAS:",
        ]
        for tf in ["D1", "H4", "H1", "M15", "M5"]:
            if tf in results:
                lines.append(f"  {tf:4s} → {results[tf].bias.value}")
        lines += [
            f"  Overall: {signal.htf_bias}",
            f"",
            f"📍 LEVELS:",
            f"  Entry : {signal.entry_price:.5f}",
            f"  SL    : {signal.stop_loss:.5f}",
            f"  TP1   : {signal.take_profit_1:.5f}  (1:1)",
            f"  TP2   : {signal.take_profit_2:.5f}  (1:2)",
            f"  TP3   : {signal.take_profit_3:.5f}  (1:3)",
            f"",
            f"🏆 SCORE: {signal.total_score}/8",
            f"  HTF Alignment  : +{signal.htf_alignment_score}",
            f"  Order Block    : +{signal.order_block_score}",
            f"  Liq Sweep      : +{signal.liquidity_sweep_score}",
            f"  FVG Confluence : +{signal.fvg_score}",
            f"  Session        : +{signal.session_score}",
            f"",
            f"⏰ Session: {signal.session}",
            f"📈 ATR: {signal.atr:.5f}",
            f"{'📌 Entry in ' + ('DISCOUNT' if signal.direction == 'BUY' else 'PREMIUM') + ' zone ✓' if signal.in_premium_discount else ''}",
        ]
        return "\n".join(lines)
