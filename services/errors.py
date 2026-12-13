"""Matnlari foydalanuvchiga ko'rsatsa bo'ladigan xatolar."""


class ServiceError(Exception):
    pass


class InvalidInput(ServiceError):
    pass


class NotFound(ServiceError):
    pass


class Conflict(ServiceError):
    """Yozuv ochilganidan keyin boshqa joyda o'zgargan."""


class Ambiguous(ServiceError):
    """Bir nechta mos yozuv bor: foydalanuvchidan aniqlashtirish kerak."""

    def __init__(self, message: str, candidates: list[dict]):
        super().__init__(message)
        self.candidates = candidates
