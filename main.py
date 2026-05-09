"""
main.py — SMC Trading System Backend
Run with: uvicorn main:app --host 0.0.0.0 --port 8000 --reload
"""

from fastapi import FastAPI, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from datetime import datetime, timezone, timedelta
from typing import Optional, List
import asyncio
from loguru import logger

from settings import settings
from data_provider import DataProvider
from signal_generator import SignalGenerator, TradeSignal
from risk_manager import RiskManager
from alerts import TelegramAlerter
from database import init_db, SignalRecord, TradeRecord

# ── Init ────────────────────────────────────────────────────────
app = FastAPI(title="SMC Trading System", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Singletons
dp = DataProvider()
sg = SignalGenerator(dp)
rm = RiskManager()
tg = TelegramAlerter()
db_engine, DbSession = init_db(settings.database_url)

# In-memory signal cache (latest signals)
_latest_signals: List[dict] = []
_account_balance: float = 10_000.0   # demo balance


# ═══════════════════════════════════════════════════
# ROUTES
# ═══════════════════════════════════════════════════

@app.get("/")
async def root():
    return {"status": "SMC Trading System running", "version": "1.0.0"}


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "mode": "paper" if settings.paper_trading else "live",
        "utc_time": datetime.now(timezone.utc).isoformat(),
        "pairs": settings.pairs_list,
    }


@app.get("/api/account")
async def account():
    stats = rm.get_stats()
    session = _get_session()
    return {
        "balance": _account_balance,
        "paper_trading": settings.paper_trading,
        "session": session,
        "daily_pnl": stats["pnl"],
        "daily_trades": stats["trades"],
        "consecutive_losses": stats["consecutive_losses"],
        "weekly_pnl": stats["weekly_pnl"],
        "active_pairs": settings.pairs_list,
    }


@app.get("/api/session")
async def session_info():
    session = _get_session()
    h = datetime.now(timezone.utc).hour
    tradable = session in ("LONDON", "NEW_YORK", "OVERLAP")
    return {"session": session, "is_tradable": tradable,
            "utc_hour": h, "utc_time": datetime.now(timezone.utc).strftime("%H:%M UTC")}


@app.post("/api/signals/generate")
async def generate_signals(background_tasks: BackgroundTasks):
    """Scan all pairs for trade signals."""
    global _latest_signals
    results = []

    for symbol in settings.pairs_list:
        try:
            signal = sg.generate_signal(symbol)
            if signal and signal.is_valid:
                sig_dict = _signal_to_dict(signal)
                results.append(sig_dict)

                # Save to DB
                background_tasks.add_task(_save_signal, signal)

                # Send Telegram alert
                if settings.telegram_enabled:
                    background_tasks.add_task(tg.signal, signal)

        except Exception as e:
            logger.error(f"Error analyzing {symbol}: {e}")
            results.append({"symbol": symbol, "error": str(e)})

    _latest_signals = [r for r in results if "error" not in r]

    return {
        "signals_found": len(_latest_signals),
        "pairs_scanned": len(settings.pairs_list),
        "signals": results,
        "scanned_at": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/api/signals")
async def get_signals():
    """Return latest generated signals."""
    return {"signals": _latest_signals, "count": len(_latest_signals)}


@app.get("/api/signals/history")
async def signal_history(limit: int = 20):
    """Return signal history from database."""
    db = DbSession()
    try:
        records = db.query(SignalRecord).order_by(
            SignalRecord.generated_at.desc()
        ).limit(limit).all()
        return {"signals": [_db_sig_to_dict(r) for r in records]}
    finally:
        db.close()


@app.get("/api/analysis/{symbol}")
async def analyze_symbol(symbol: str):
    """Run full top-down analysis for one symbol."""
    symbol = symbol.upper()
    if symbol not in settings.pairs_list:
        return {"error": f"{symbol} not in active pairs"}

    try:
        from market_structure import MarketStructureAnalyzer
        analyzer = MarketStructureAnalyzer()
        result = {}

        for tf, bars in [("D1", 300), ("H4", 300), ("H1", 200), ("M15", 200), ("M5", 100)]:
            df = dp.get_ohlcv(symbol, tf, bars)
            if df is not None and len(df) > 50:
                r = analyzer.analyze(df, symbol, tf)
                result[tf] = {
                    "bias": r.bias.value,
                    "atr": round(r.atr, 6),
                    "last_close": round(r.last_close, 5),
                    "order_blocks": len(r.order_blocks),
                    "fvgs": len(r.fvgs),
                    "liquidity_pools": len(r.liquidity_pools),
                    "last_break": r.breaks[-1].break_type if r.breaks else None,
                }

        return {"symbol": symbol, "timeframes": result,
                "analyzed_at": datetime.now(timezone.utc).isoformat()}

    except Exception as e:
        logger.error(f"Analysis error {symbol}: {e}")
        return {"error": str(e)}


@app.get("/api/risk/status")
async def risk_status():
    check = rm.can_trade(_account_balance)
    stats = rm.get_stats()
    session = _get_session()
    return {
        "can_trade": check.can_trade,
        "reason": check.reason,
        "session": session,
        "is_trading_session": session in ("LONDON", "NEW_YORK", "OVERLAP"),
        "stats": stats,
        "limits": {
            "max_daily_trades": settings.max_daily_trades,
            "max_consecutive_losses": settings.max_consecutive_losses,
            "daily_drawdown_limit_pct": settings.daily_drawdown_limit,
            "weekly_drawdown_limit_pct": settings.weekly_drawdown_limit,
        }
    }


@app.get("/api/trades")
async def get_trades(limit: int = 50, symbol: Optional[str] = None):
    db = DbSession()
    try:
        q = db.query(TradeRecord)
        if symbol:
            q = q.filter(TradeRecord.symbol == symbol.upper())
        trades = q.order_by(TradeRecord.created_at.desc()).limit(limit).all()
        return {"trades": [_db_trade_to_dict(t) for t in trades]}
    finally:
        db.close()


@app.get("/api/performance")
async def performance(days: int = 30):
    db = DbSession()
    try:
        since = datetime.now(timezone.utc) - timedelta(days=days)
        trades = db.query(TradeRecord).filter(
            TradeRecord.status == "CLOSED",
        ).all()

        if not trades:
            return {"message": "No closed trades yet", "days": days}

        pnls = [t.pnl_usd for t in trades if t.pnl_usd is not None]
        if not pnls:
            return {"message": "No completed trades with P&L"}

        wins = [p for p in pnls if p > 0]
        losses = [p for p in pnls if p <= 0]
        gross_profit = sum(wins)
        gross_loss = abs(sum(losses))

        return {
            "total_trades": len(pnls),
            "wins": len(wins),
            "losses": len(losses),
            "win_rate": round(len(wins) / len(pnls), 4) if pnls else 0,
            "total_pnl": round(sum(pnls), 2),
            "profit_factor": round(gross_profit / gross_loss, 2) if gross_loss > 0 else 999,
            "avg_win": round(sum(wins) / len(wins), 2) if wins else 0,
            "avg_loss": round(sum(losses) / len(losses), 2) if losses else 0,
            "best_trade": round(max(pnls), 2),
            "worst_trade": round(min(pnls), 2),
        }
    finally:
        db.close()


# ═══════════════════════════════════════════════════
# BACKGROUND TASKS
# ═══════════════════════════════════════════════════

async def _save_signal(signal: TradeSignal):
    db = DbSession()
    try:
        rec = SignalRecord(
            symbol=signal.symbol,
            direction=signal.direction,
            entry_price=signal.entry_price,
            stop_loss=signal.stop_loss,
            take_profit_1=signal.take_profit_1,
            take_profit_2=signal.take_profit_2,
            total_score=signal.total_score,
            htf_bias=signal.htf_bias,
            session=signal.session,
            reasoning=signal.reasoning,
        )
        db.add(rec)
        db.commit()
    except Exception as e:
        logger.error(f"DB save error: {e}")
        db.rollback()
    finally:
        db.close()


# ═══════════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════════

def _get_session() -> str:
    h = datetime.now(timezone.utc).hour
    if 13 <= h < 17: return "OVERLAP"
    if 8 <= h < 17:  return "LONDON"
    if 13 <= h < 22: return "NEW_YORK"
    if 0 <= h < 9:   return "TOKYO"
    return "SYDNEY"


def _signal_to_dict(s: TradeSignal) -> dict:
    return {
        "symbol": s.symbol, "direction": s.direction,
        "entry_price": round(s.entry_price, 5),
        "stop_loss": round(s.stop_loss, 5),
        "take_profit_1": round(s.take_profit_1, 5),
        "take_profit_2": round(s.take_profit_2, 5),
        "take_profit_3": round(s.take_profit_3, 5),
        "total_score": s.total_score,
        "htf_alignment_score": s.htf_alignment_score,
        "order_block_score": s.order_block_score,
        "liquidity_sweep_score": s.liquidity_sweep_score,
        "fvg_score": s.fvg_score,
        "session_score": s.session_score,
        "htf_bias": s.htf_bias,
        "session": s.session,
        "atr": round(s.atr, 6),
        "reasoning": s.reasoning,
        "generated_at": s.generated_at,
    }


def _db_sig_to_dict(r: SignalRecord) -> dict:
    return {
        "id": r.id, "symbol": r.symbol, "direction": r.direction,
        "entry_price": r.entry_price, "stop_loss": r.stop_loss,
        "take_profit_1": r.take_profit_1, "total_score": r.total_score,
        "htf_bias": r.htf_bias, "session": r.session,
        "generated_at": r.generated_at.isoformat() if r.generated_at else None,
    }


def _db_trade_to_dict(t: TradeRecord) -> dict:
    return {
        "id": t.id, "symbol": t.symbol, "direction": t.direction,
        "entry_price": t.entry_price, "stop_loss": t.stop_loss,
        "exit_price": t.exit_price, "lot_size": t.lot_size,
        "pnl_usd": t.pnl_usd, "status": t.status,
        "trade_score": t.trade_score, "htf_bias": t.htf_bias,
        "session": t.session, "is_paper": t.is_paper,
        "reasoning": t.reasoning,
        "opened_at": t.opened_at.isoformat() if t.opened_at else None,
        "closed_at": t.closed_at.isoformat() if t.closed_at else None,
        "created_at": t.created_at.isoformat() if t.created_at else None,
    }
