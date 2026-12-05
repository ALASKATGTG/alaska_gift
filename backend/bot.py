import os, asyncio
from aiogram import Bot, Dispatcher
from aiogram.filters import CommandStart
from aiogram.types import Message, WebAppInfo, KeyboardButton, ReplyKeyboardMarkup
from dotenv import load_dotenv
load_dotenv()
TOKEN=os.getenv("BOT_TOKEN","")
WEBAPP_URL=os.getenv("WEBAPP_URL","")
dp=Dispatcher()
@dp.message(CommandStart())
async def start(message:Message):
    if not WEBAPP_URL:
        await message.answer("ALASKA GIFTS ещё настраивается. Попробуй позже.")
        return
    keyboard=ReplyKeyboardMarkup(keyboard=[[KeyboardButton(text="🎁 Открыть ALASKA GIFTS",web_app=WebAppInfo(url=WEBAPP_URL))]],resize_keyboard=True)
    await message.answer("Добро пожаловать в ALASKA GIFTS! Собирай виртуальные подарки, выполняй задания и копи AC. Баланс при регистрации — 0 AC.",reply_markup=keyboard)
async def main():
    if not TOKEN: raise RuntimeError("BOT_TOKEN is not configured")
    bot=Bot(TOKEN)
    await dp.start_polling(bot)
if __name__=="__main__": asyncio.run(main())
