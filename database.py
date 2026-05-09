"""database.py — SQLite database models"""
from sqlalchemy import Column, Integer, Float, String, Boolean, DateTime, Text, create_engine
from sqlalchemy.orm import declarative_base, sessionmaker
from sqlalchemy.sql import func

Base = declarative_base()


class TradeRecord(Base):
    __tablename__ = "trades"
    id = Column(Integer, primary_key=True)
    symbol = Column(String(20), nullable=False, index=True)
    direction = Column(String(10), nullable=False)
    entry_price = Column(Float, nullable=False)
    stop_loss = Column(Float, nullable=False)
    take_profit_1 = Column(Float, nullable=False)
    take_profit_2 = Column(Float, nullable=True)
    exit_price = Column(Float, nullable=True)
    lot_size = Column(Float, nullable=True)
    risk_pct = Column(Float, nullable=True)
    pnl_usd = Column(Float, nullable=True)
    pnl_pips = Column(Float, nullable=True)
    status = Column(String(20), default="PENDING")
    trade_score = Column(Integer, nullable=True)
    htf_bias = Column(String(20), nullable=True)
    reasoning = Column(Text, nullable=True)
    session = Column(String(20), nullable=True)
    is_paper = Column(Boolean, default=True)
    opened_at = Column(DateTime, nullable=True)
    closed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, server_default=func.now())


class SignalRecord(Base):
    __tablename__ = "signals"
    id = Column(Integer, primary_key=True)
    symbol = Column(String(20), nullable=False)
    direction = Column(String(10), nullable=False)
    entry_price = Column(Float, nullable=False)
    stop_loss = Column(Float, nullable=False)
    take_profit_1 = Column(Float, nullable=False)
    take_profit_2 = Column(Float, nullable=True)
    total_score = Column(Integer, nullable=False)
    htf_bias = Column(String(20), nullable=True)
    session = Column(String(20), nullable=True)
    reasoning = Column(Text, nullable=True)
    is_executed = Column(Boolean, default=False)
    generated_at = Column(DateTime, server_default=func.now())


def init_db(url: str):
    engine = create_engine(url, connect_args={"check_same_thread": False} if "sqlite" in url else {})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    return engine, Session
