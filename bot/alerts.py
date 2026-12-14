"""Jurnalga tushgan xatolar haqida bot egasiga xabar. Bir xil xato soatiga bir marta yuboriladi.

Xabarda xato matni bo'lmaydi, faqat turi va joyi: matnda foydalanuvchi ma'lumoti yoki token
bo'lishi mumkin. To'liq matn server jurnalida qoladi."""

import asyncio
import logging
import traceback
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from time import monotonic

from aiogram import Bot

log = logging.getLogger(__name__)

PERIOD = 3600
ROOT = Path(__file__).resolve().parent.parent
# aiogram: Telegram bilan aloqa uzilganda o'zi qayta ulanadi, uni xabar qilib ham bo'lmaydi
IGNORED = ("aiogram", __name__)


class OwnerAlerts(logging.Handler):
    def __init__(self, service: str, clock: Callable[[], float] = monotonic):
        super().__init__(logging.ERROR)
        self._service, self._clock = service, clock
        self._loop = asyncio.get_running_loop()
        self._sent: dict[str, tuple[float, int]] = {}  # xato -> (yuborilgan vaqt, shundan beri takrorlangani)
        self.queue: asyncio.Queue[str] = asyncio.Queue(maxsize=50)

    def emit(self, record: logging.LogRecord) -> None:
        if record.name.split(".")[0] in IGNORED or record.name in IGNORED:
            return
        try:  # jurnalga boshqa oqimdan (asyncio.to_thread) ham yozilishi mumkin
            self._loop.call_soon_threadsafe(self._add, _describe(record))
        except RuntimeError:  # dastur yopilyapti
            pass

    def _add(self, text: str) -> None:
        at, repeats = self._sent.get(text, (None, 0))
        now = self._clock()
        if at is not None and now - at < PERIOD:
            self._sent[text] = (at, repeats + 1)
            return
        self._sent[text] = (now, 0)
        again = f"\nOldingi xabardan beri yana {repeats} marta takrorlandi." if repeats else ""
        if not self.queue.full():
            self.queue.put_nowait(f"⚠️ Xato ({self._service})\n{text}{again}\nTafsiloti server jurnalida.")


def _describe(record: logging.LogRecord) -> str:
    """record.msg, getMessage() emas: ichidagi qiymatlar (foydalanuvchi ID'si) xatoni har safar yangi qiladi."""
    lines = [f"{record.name}: {str(record.msg)[:200]}"]
    if record.exc_info and record.exc_info[1]:
        error = record.exc_info[1]
        lines.append(type(error).__name__ + (f" ({type(error.__cause__).__name__})" if error.__cause__ else ""))
        frames = [f for f in traceback.extract_tb(error.__traceback__) if _ours(f.filename)]
        if frames:
            lines.append(f"{Path(frames[-1].filename).relative_to(ROOT)}:{frames[-1].lineno}")
    return "\n".join(lines)


def _ours(filename: str) -> bool:
    path = Path(filename)
    return path.is_relative_to(ROOT) and ".venv" not in path.parts and "site-packages" not in path.parts


@asynccontextmanager
async def owner_alerts(bot: Bot, owner_id: int | None, service: str) -> AsyncIterator[None]:
    """OWNER_ID berilmagan bo'lsa, hech narsa qilmaydi."""
    if owner_id is None:
        yield
        return
    handler = OwnerAlerts(service)

    async def deliver() -> None:
        while True:
            text = await handler.queue.get()
            try:
                await bot.send_message(owner_id, text)
            except Exception as error:  # noqa: BLE001
                log.warning("egaga xabar yetmadi: %s", type(error).__name__)

    task = asyncio.create_task(deliver())
    logging.getLogger().addHandler(handler)
    try:
        yield
    finally:
        logging.getLogger().removeHandler(handler)
        task.cancel()
