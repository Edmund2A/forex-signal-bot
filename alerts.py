"""alerts.py — Telegram signal alerts"""
from datetime import datetime, timezone
from loguru import logger
from settings import settings


class TelegramAlerter:
    BASE = "https://api.telegram.org/bot{token}/sendMessage"

    def __init__(self):
        self.enabled = settings.telegram_enabled
        self.token = settings.telegram_bot_token
        self.chat_id = settings.telegram_chat_id

    async def send(self, text: str) -> bool:
        if not self.enabled or not self.token:
            return False
        try:
            import httpx
            url = self.BASE.format(token=self.token)
            async with httpx.AsyncClient(timeout=10) as c:
                r = await c.post(url, json={"chat_id": self.chat_id, "text": text, "parse_mode": "HTML"})
                r.raise_for_status()
            return True
        except Exception as e:
            logger.error(f"Telegram error: {e}")
            return False

    async def signal(self, sig) -> bool:
        d = "🟢" if sig.direction == "BUY" else "🔴"
        msg = (
            f"{d} <b>SMC SIGNAL — {sig.symbol}</b>\n"
            f"━━━━━━━━━━━━━━━━\n"
            f"<b>Direction:</b> {sig.direction}\n"
            f"<b>Entry:</b> <code>{sig.entry_price:.5f}</code>\n"
            f"<b>Stop Loss:</b> <code>{sig.stop_loss:.5f}</code>\n"
            f"<b>TP1 (1:1):</b> <code>{sig.take_profit_1:.5f}</code>\n"
            f"<b>TP2 (1:2):</b> <code>{sig.take_profit_2:.5f}</code>\n"
            f"━━━━━━━━━━━━━━━━\n"
            f"<b>Score:</b> {sig.total_score}/8\n"
            f"<b>Session:</b> {sig.session}\n"
            f"<b>HTF Bias:</b> {sig.htf_bias}\n"
            f"<i>{datetime.now(timezone.utc).strftime('%H:%M UTC')}</i>\n"
            f"\n<i>⚠️ Not financial advice.</i>"
        )
        return await self.send(msg)

    async def closed(self, symbol, direction, pnl_usd, pnl_pips) -> bool:
        e = "✅" if pnl_usd > 0 else "❌"
        return await self.send(
            f"{e} <b>CLOSED — {symbol}</b>\n"
            f"P&L: <b>${pnl_usd:+.2f}</b> ({pnl_pips:+.1f} pips)"
        )

    async def risk_alert(self, msg: str) -> bool:
        return await self.send(f"⚠️ <b>RISK ALERT</b>\n{msg}")
