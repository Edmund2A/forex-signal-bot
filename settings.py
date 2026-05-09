"""
settings.py
————————————
Reads config from environment variables.
On Render: set these in the Render dashboard → Environment tab.
Locally:   put them in a .env file.
"""
import os

def _bool(key, default="false") -> bool:
    return os.getenv(key, default).lower() in ("true", "1", "yes")

def _float(key, default) -> float:
    try: return float(os.getenv(key, str(default)))
    except: return default

def _int(key, default) -> int:
    try: return int(os.getenv(key, str(default)))
    except: return default


class Settings:
    paper_trading          = _bool("PAPER_TRADING", "true")
    auto_trade             = _bool("AUTO_TRADE", "false")
    min_trade_score        = _int("MIN_TRADE_SCORE", 6)
    default_risk_pct       = _float("DEFAULT_RISK_PCT", 1.0)
    max_risk_pct           = _float("MAX_RISK_PCT", 2.0)
    max_daily_trades       = _int("MAX_DAILY_TRADES", 3)
    max_consecutive_losses = _int("MAX_CONSECUTIVE_LOSSES", 3)
    daily_drawdown_limit   = _float("DAILY_DRAWDOWN_LIMIT", 5.0)
    weekly_drawdown_limit  = _float("WEEKLY_DRAWDOWN_LIMIT", 10.0)
    active_pairs           = os.getenv("ACTIVE_PAIRS", "EURUSD,GBPUSD,USDJPY,GBPJPY,XAUUSD")
    database_url           = os.getenv("DATABASE_URL", "sqlite:///./smc_trading.db")

    telegram_enabled       = _bool("TELEGRAM_ENABLED", "false")
    telegram_bot_token     = os.getenv("TELEGRAM_BOT_TOKEN", "")
    telegram_chat_id       = os.getenv("TELEGRAM_CHAT_ID", "")

    email_enabled          = _bool("EMAIL_ENABLED", "false")
    email_host             = os.getenv("EMAIL_HOST", "smtp.gmail.com")
    email_port             = _int("EMAIL_PORT", 587)
    email_user             = os.getenv("EMAIL_USER", "")
    email_password         = os.getenv("EMAIL_PASSWORD", "")
    email_to               = os.getenv("EMAIL_TO", "")

    @property
    def pairs_list(self):
        return [p.strip() for p in self.active_pairs.split(",")]


# Load .env file only when running locally
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

settings = Settings()
