import os
import asyncio
import json
import urllib.request
import urllib.error

from aiogram import Bot, Dispatcher
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    Message,
    WebAppInfo,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    MenuButtonWebApp,
    ReplyKeyboardRemove,
)
from dotenv import load_dotenv

load_dotenv()

TOKEN = os.getenv("BOT_TOKEN", "").strip()
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip()
API_URL = os.getenv("API_URL", "https://alaskagift-production.up.railway.app").strip().rstrip("/")

dp = Dispatcher()


def app_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🎁 Открыть ALASKA GIFTS",
                    web_app=WebAppInfo(url=WEBAPP_URL),
                )
            ]
        ]
    )


async def register_referral(message: Message, referrer_id: int):
    if not message.from_user or not API_URL:
        return False
    payload = {
        "user_id": message.from_user.id,
        "referrer_id": referrer_id,
        "username": message.from_user.username,
        "first_name": message.from_user.first_name or "",
    }
    def send():
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            API_URL + "/api/referrals/register",
            data=data,
            headers={"Content-Type": "application/json", "X-Bot-Token": TOKEN},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=8) as response:
            return json.loads(response.read().decode("utf-8"))
    try:
        result = await asyncio.to_thread(send)
        return bool(result.get("rewarded"))
    except Exception:
        return False


@dp.message(CommandStart())
@dp.message(Command("app"))
async def start(message: Message):
    args = (message.text or "").split(maxsplit=1)
    referral_rewarded = False
    if len(args) > 1 and args[0].split("@")[0] == "/start":
        payload = args[1].strip()
        if payload.startswith("ref_") and payload[4:].isdigit():
            referral_rewarded = await register_referral(message, int(payload[4:]))

    # Убираем устаревшие reply-кнопки и сразу показываем кнопку запуска Mini App.
    await message.answer("Открыть ALASKA GIFTS можно кнопкой ниже.", reply_markup=ReplyKeyboardRemove())

    if not WEBAPP_URL:
        await message.answer("ALASKA GIFTS ещё настраивается. Попробуй позже.")
        return

    welcome = (
        "Добро пожаловать в ALASKA GIFTS! Собирай виртуальные подарки, "
        "выполняй задания и копи AC. Баланс при регистрации — 0 AC.\n\n"
        "Нажми кнопку ниже, чтобы открыть Mini App:"
    )
    if referral_rewarded:
        welcome += "\n\n🎉 Пригласившему пользователю начислено 3 AC!"
    await message.answer(welcome, reply_markup=app_keyboard())


async def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN is not configured")
    if not WEBAPP_URL.startswith("https://"):
        raise RuntimeError("WEBAPP_URL must be a valid HTTPS URL")

    bot = Bot(TOKEN)

    # Возвращаем стандартное меню Telegram без отдельной кнопки под полем ввода.
    await bot.set_chat_menu_button(menu_button=MenuButtonWebApp(text="🎁 ALASKA GIFTS", web_app=WebAppInfo(url=WEBAPP_URL)))

    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
