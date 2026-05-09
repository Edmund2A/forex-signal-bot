"""
risk_manager.py
————————————————
Position sizing, drawdown limits, streak tracking.
"""

from __future__ import annotations
from dataclasses import dataclass
from typing import Optional
from datetime import date
import math
from loguru import logger
from settings import settings


@dataclass
class PositionSize:
    lots: float
    risk_pct: float
    risk_usd: float
    stop_pips: float
    is_valid: bool = True
    reason: str = ""


@dataclass
class RiskCheck:
    can_trade: bool
    reason: str = ""


class RiskManager:
    PIP_SIZE = {"USDJPY": 0.01, "GBPJPY": 0.01, "EURJPY": 0.01, "XAUUSD": 0.01, "XTIUSD": 0.01}
    PIP_VALUE = 10.0  # USD per pip per standard lot

    def __init__(self):
        self._daily = {"pnl": 0.0, "trades": 0, "wins": 0, "losses": 0}
        self._weekly_pnl = 0.0
        self._consec_losses = 0
        self._consec_wins = 0
        self._today = date.today()

    def can_trade(self, balance: float) -> RiskCheck:
        self._refresh()

        if self._consec_losses >= settings.max_consecutive_losses:
            return RiskCheck(False, f"Max consecutive losses ({self._consec_losses}) — trading halted today")

        if self._daily["trades"] >= settings.max_daily_trades:
            return RiskCheck(False, f"Max daily trades reached ({settings.max_daily_trades})")

        if balance > 0:
            daily_dd = (-self._daily["pnl"] / balance) * 100
            if daily_dd >= settings.daily_drawdown_limit:
                return RiskCheck(False, f"Daily drawdown limit hit: -{daily_dd:.1f}%")

            weekly_dd = (-self._weekly_pnl / balance) * 100
            if weekly_dd >= settings.weekly_drawdown_limit:
                return RiskCheck(False, f"Weekly drawdown limit hit: -{weekly_dd:.1f}%")

        return RiskCheck(True)

    def calc_position_size(self, symbol: str, balance: float,
                           entry: float, sl: float, atr: float = 0) -> PositionSize:
        if balance <= 0:
            return PositionSize(0, 0, 0, 0, False, "Zero balance")

        # Risk % — scale by streak
        risk_pct = settings.default_risk_pct
        if self._consec_wins >= 2:
            risk_pct = min(risk_pct * 1.2, settings.max_risk_pct)
        elif self._consec_losses >= 2:
            risk_pct *= 0.7

        risk_usd = balance * risk_pct / 100
        pip_size = self.PIP_SIZE.get(symbol, 0.0001)
        stop_pips = abs(entry - sl) / pip_size

        if stop_pips <= 0:
            return PositionSize(0, risk_pct, risk_usd, 0, False, "Zero SL distance")

        lots = risk_usd / (stop_pips * self.PIP_VALUE)
        lots = max(0.01, min(math.floor(lots / 0.01) * 0.01, 100.0))

        return PositionSize(lots=lots, risk_pct=risk_pct,
                            risk_usd=round(lots * stop_pips * self.PIP_VALUE, 2),
                            stop_pips=stop_pips, is_valid=True)

    def record_result(self, pnl_usd: float):
        self._refresh()
        self._daily["pnl"] += pnl_usd
        self._daily["trades"] += 1
        self._weekly_pnl += pnl_usd
        if pnl_usd > 0:
            self._daily["wins"] += 1
            self._consec_wins += 1
            self._consec_losses = 0
        else:
            self._daily["losses"] += 1
            self._consec_losses += 1
            self._consec_wins = 0

    def get_stats(self) -> dict:
        return {**self._daily, "weekly_pnl": self._weekly_pnl,
                "consecutive_losses": self._consec_losses,
                "consecutive_wins": self._consec_wins}

    def _refresh(self):
        today = date.today()
        if today != self._today:
            self._daily = {"pnl": 0.0, "trades": 0, "wins": 0, "losses": 0}
            self._consec_losses = 0
            self._consec_wins = 0
            self._today = today
