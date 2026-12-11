from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, Index, Numeric, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class FxRate(Base):
    """A published exchange rate: `rate_to_uzs` UZS for 1 unit of `currency` (nominal applied).

    `date` is the day the rate is valid from (CBU's "Date"), not when we fetched it. One row per
    (date, currency, source); a re-fetch only refreshes `rate_to_uzs` / `fetched_at`.
    """

    __tablename__ = "fx_rates"
    __table_args__ = (Index("ix_fx_rates_currency_date", "currency", "date"),)

    date: Mapped[date] = mapped_column(Date, primary_key=True)
    currency: Mapped[str] = mapped_column(String(3), primary_key=True)
    source: Mapped[str] = mapped_column(String(32), primary_key=True)
    rate_to_uzs: Mapped[Decimal] = mapped_column(Numeric(24, 10))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    def __repr__(self) -> str:
        return f"FxRate({self.date} {self.currency}={self.rate_to_uzs} UZS, {self.source})"
