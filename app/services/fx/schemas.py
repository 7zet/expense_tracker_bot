"""Wire models of the rate sources, built from real responses (tests/fixtures/fx/).

CBU (`https://cbu.uz/uz/arkhiv-kursov-valyut/json/...`) — a JSON list; every value is a string:
    {"id": 68, "Code": "840", "Ccy": "USD", "CcyNm_RU": "...", "CcyNm_UZ": "...",
     "CcyNm_UZC": "...", "CcyNm_EN": "US Dollar", "Nominal": "1", "Rate": "12147.71",
     "Diff": "26.31", "Date": "11.12.2026"}
`Rate` is per `Nominal` units (IDR, IRR, VND are quoted per 10). `Date` is the day the rate is
valid from; asking for a weekend/holiday/future date returns the last published one.

Frankfurter CBU provider (`https://api.frankfurter.dev/v2/providers/cbu/rates?base=USD&quotes=UZS`)
— a JSON list of `{"date": "2026-12-10", "base": "USD", "quote": "UZS", "rate": 12121.4}`;
`rate` is a JSON number per 1 unit of `base` (nominal already applied). A date without a
publication returns the previous one; a future date returns `[]`; an unknown currency is a 422.
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.domain.fx import FxSource, RatePoint, per_unit


def _no_float(value: object) -> object:
    # Numbers must be parsed straight to Decimal (`json.loads(parse_float=Decimal)`).
    if isinstance(value, float):
        raise ValueError("float rates are not accepted; parse JSON numbers as Decimal")
    return value


class CbuRate(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    code: str = Field(alias="Code")
    ccy: str = Field(alias="Ccy", min_length=3, max_length=3)
    nominal: int = Field(alias="Nominal", gt=0)
    rate: Decimal = Field(alias="Rate", gt=0)
    diff: Decimal | None = Field(default=None, alias="Diff")
    rate_date: date = Field(alias="Date")

    @field_validator("rate", "diff", mode="before")
    @classmethod
    def _decimal_only(cls, value: object) -> object:
        return _no_float(value)

    @field_validator("rate_date", mode="before")
    @classmethod
    def _parse_date(cls, value: object) -> object:
        if isinstance(value, str):
            day, month, year = (int(part) for part in value.strip().split("."))
            return date(year, month, day)
        return value

    def to_point(self) -> RatePoint:
        return RatePoint(
            currency=self.ccy.upper(),
            rate_date=self.rate_date,
            rate_to_uzs=per_unit(self.rate, self.nominal),
            source=FxSource.CBU,
        )


class FrankfurterRate(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    rate_date: date = Field(alias="date")
    base: str
    quote: str
    rate: Decimal = Field(gt=0)

    @field_validator("rate", mode="before")
    @classmethod
    def _decimal_only(cls, value: object) -> object:
        return _no_float(value)
