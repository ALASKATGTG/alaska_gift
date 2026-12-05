import os
import asyncio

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


@dp.message(CommandStart())
@dp.message(Command("app"))
async def start(message: Message):
    # Убираем устаревшие reply-кнопки и сразу показываем кнопку запуска Mini App.
    await message.answer("Открыть ALASKA GIFTS можно кнопкой ниже.", reply_markup=ReplyKeyboardRemove())

    if not WEBAPP_URL:
        await message.answer("ALASKA GIFTS ещё настраивается. Попробуй позже.")
        return

    await message.answer(
        "Добро пожаловать в ALASKA GIFTS! Собирай виртуальные подарки, "
        "выполняй задания и копи AC. Баланс при регистрации — 0 AC.\n\n"
        "Нажми кнопку ниже, чтобы открыть Mini App:",
        reply_markup=app_keyboard(),
    )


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
