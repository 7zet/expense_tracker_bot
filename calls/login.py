"""Qo'ng'iroq qiladigan akkauntga bir marta kirish: uv run --group calls python -m calls.login
API_ID, API_HASH va NUMBER .env da bo'lsa, o'shandan olinadi, qolgani terminalda so'raladi.
Natija faqat data/qongiroq/ papkasiga yoziladi."""

import asyncio
import os
import sys
from getpass import getpass

from dotenv import load_dotenv
from telethon import TelegramClient
from telethon.errors import (
    ApiIdInvalidError,
    FloodWaitError,
    PasswordHashInvalidError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    PhoneNumberBannedError,
    PhoneNumberInvalidError,
    SessionPasswordNeededError,
)

from calls import account

TRIES = 3


def ask(question: str, *, hidden: bool = False, env: str = "") -> str:
    if env and (ready := os.getenv(env, "").strip()):
        return ready
    while True:
        if answer := (getpass if hidden else input)(question).strip():
            return answer


async def sign_in(client: TelegramClient) -> None:
    phone = ask("Telefon raqami (+998...): ", env="NUMBER").replace(" ", "")
    await client.send_code_request(phone)
    print("Kod shu akkauntning Telegram ilovasiga yoki SMS bilan keldi.")
    for left in reversed(range(TRIES)):
        try:
            await client.sign_in(phone, ask("Kod: ").replace(" ", ""))
            return
        except PhoneCodeInvalidError:
            print(f"Kod noto'g'ri. Qolgan urinish: {left}")
        except SessionPasswordNeededError:
            return await password(client)
    sys.exit("Kirib bo'lmadi. Birozdan keyin qayta ishga tushiring.")


async def password(client: TelegramClient) -> None:
    for left in reversed(range(TRIES)):
        try:
            await client.sign_in(password=ask("Ikki bosqichli parol (yozganda ko'rinmaydi): ", hidden=True))
            return
        except PasswordHashInvalidError:
            print(f"Parol noto'g'ri. Qolgan urinish: {left}")
    sys.exit("Kirib bo'lmadi. Parolni eslab, qayta ishga tushiring.")


async def main() -> None:
    folder = account.folder()
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    if account.load(folder) and input("Akkaunt allaqachon ulangan. Qaytadan kiramizmi? (ha/yo'q): ").strip() != "ha":
        return
    load_dotenv()
    if not os.getenv("API_ID") or not os.getenv("API_HASH"):
        print("api_id va api_hash: https://my.telegram.org -> API development tools\n")
    api_id = ask("api_id: ", env="API_ID")
    if not api_id.isdigit():
        sys.exit("api_id faqat raqamlardan iborat bo'ladi.")
    api_hash = ask("api_hash (yozganda ko'rinmaydi): ", hidden=True, env="API_HASH")
    client = TelegramClient(str(folder / "akkaunt.session"), int(api_id), api_hash)
    try:
        await client.connect()
        if not await client.is_user_authorized():
            await sign_in(client)
        me = await client.get_me()
    except ApiIdInvalidError:
        sys.exit("api_id yoki api_hash noto'g'ri.")
    except (PhoneNumberInvalidError, PhoneNumberBannedError) as error:
        sys.exit("Bu raqam bloklangan." if isinstance(error, PhoneNumberBannedError) else "Raqam noto'g'ri yozilgan.")
    except PhoneCodeExpiredError:
        sys.exit("Kod eskirdi. Qayta ishga tushiring.")
    except FloodWaitError as error:
        sys.exit(f"Telegram ko'p urinish sababli {error.seconds // 60 + 1} daqiqa kutishni so'rayapti.")
    finally:
        await client.disconnect()
    account.save(folder, int(api_id), api_hash)
    (folder / "akkaunt.session").chmod(0o600)
    print(f"\n✅ Ulandi: {me.first_name}" + (f" (@{me.username})" if me.username else ""))
    if not me.username:
        print("Bu akkauntga username qo'ying (Telegram sozlamalarida): odamlar uni shu orqali topadi.")


if __name__ == "__main__":
    asyncio.run(main())
