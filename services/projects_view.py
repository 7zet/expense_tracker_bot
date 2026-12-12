"""Loyiha qatoriga hisoblanadigan maydonlarni qo'shadi (qarz va foyda saqlanmaydi)."""

from services.fields import CANCELLED


def present(row: dict) -> dict:
    cancelled = row["status"] == CANCELLED
    # Bekor qilingan loyihada qarz yo'q, kutilgan daromad esa olingan avansga teng
    expected = row["paid"] if cancelled or row["price"] is None else row["price"]
    return {
        **{k: v for k, v in row.items() if k != "user_id"},
        "debt": max(expected - row["paid"], 0),
        "profit": expected - row["spent"],
        "cash_profit": row["paid"] - row["spent"],
    }
