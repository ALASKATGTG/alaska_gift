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
    CallbackQuery,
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
    if message.from_user:
        def check_block():
            request = urllib.request.Request(
                f"{API_URL}/api/bot/user-status/{message.from_user.id}",
                headers={"X-Bot-Token": TOKEN},
            )
            with urllib.request.urlopen(request, timeout=8) as response:
                return json.loads(response.read().decode("utf-8"))
        try:
            status = await asyncio.to_thread(check_block)
            if status.get("blocked"):
                await message.answer("⛔ Твой аккаунт заблокирован администрацией ALASKA GIFTS.\nПричина: " + (status.get("reason") or "не указана"))
                return
        except Exception as exc:
            print(f"User block status check failed: {exc}")
    try:
        def check_maintenance():
            request = urllib.request.Request(f"{API_URL}/api/maintenance")
            with urllib.request.urlopen(request, timeout=8) as response:
                return json.loads(response.read().decode("utf-8"))
        maintenance = await asyncio.to_thread(check_maintenance)
        if maintenance.get("active"):
            await message.answer(
                "🛠 ALASKA GIFTS временно закрыт на техническое обслуживание.\\n\\n"
                "Мы проводим доработку и улучшаем приложение. Игровые функции временно недоступны. "
                "Мы отправим сообщение, когда работы завершатся. Спасибо за понимание!"
            )
            return
    except Exception as exc:
        print(f"Maintenance status check failed: {exc}")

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


async def call_staff_api(path: str, payload: dict):
    def send():
        data = json.dumps(payload).encode("utf-8")
        request = urllib.request.Request(
            API_URL + path,
            data=data,
            headers={"Content-Type": "application/json", "X-Bot-Token": TOKEN},
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read().decode("utf-8"))
    return await asyncio.to_thread(send)


@dp.message(Command("setadmin"))
async def set_admin_command(message: Message):
    parts = (message.text or "").split()
    if not message.from_user or len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Использование: /setadmin TELEGRAM_ID")
        return
    try:
        result = await call_staff_api("/api/bot/staff/admin", {
            "actor_id": message.from_user.id, "target_id": int(parts[1]), "action": "add"
        })
        await message.answer(f"✅ Пользователь {result['user_id']} назначен администратором ALASKA GIFTS.")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        await message.answer("⛔ " + (detail[:300] or "Не удалось назначить администратора."))
    except Exception as exc:
        print("setadmin failed:", exc)
        await message.answer("Не удалось связаться с сервером.")


@dp.message(Command("deladmin"))
async def del_admin_command(message: Message):
    parts = (message.text or "").split()
    if not message.from_user or len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Использование: /deladmin TELEGRAM_ID")
        return
    try:
        result = await call_staff_api("/api/bot/staff/admin", {
            "actor_id": message.from_user.id, "target_id": int(parts[1]), "action": "remove"
        })
        await message.answer(f"✅ Роль администратора снята с пользователя {result['user_id']}.")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        await message.answer("⛔ " + (detail[:300] or "Не удалось снять роль."))
    except Exception as exc:
        print("deladmin failed:", exc)
        await message.answer("Не удалось связаться с сервером.")


@dp.message(Command("setmoderator"))
async def set_moderator_command(message: Message):
    parts = (message.text or "").split()
    if not message.from_user or len(parts) < 2 or not parts[1].isdigit():
        await message.answer("Использование: /setmoderator TELEGRAM_ID [chat_reports,user_moderation,view_users,profile_labels]")
        return
    allowed = {"chat_reports", "user_moderation", "view_users", "profile_labels"}
    permissions = parts[2].split(",") if len(parts) > 2 else ["chat_reports", "user_moderation", "view_users"]
    if any(item not in allowed for item in permissions):
        await message.answer("Неизвестное право. Доступно: " + ", ".join(sorted(allowed)))
        return
    try:
        result = await call_staff_api("/api/bot/staff/moderator", {
            "actor_id": message.from_user.id, "target_id": int(parts[1]),
            "action": "add", "permissions": permissions
        })
        await message.answer(f"✅ Пользователь {result['user_id']} назначен модератором. Права: {', '.join(permissions)}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        await message.answer("⛔ " + (detail[:300] or "Не удалось назначить модератора."))
    except Exception as exc:
        print("setmoderator failed:", exc)
        await message.answer("Не удалось связаться с сервером.")


@dp.message(Command("delmoderator"))
async def del_moderator_command(message: Message):
    parts = (message.text or "").split()
    if not message.from_user or len(parts) != 2 or not parts[1].isdigit():
        await message.answer("Использование: /delmoderator TELEGRAM_ID")
        return
    try:
        result = await call_staff_api("/api/bot/staff/moderator", {
            "actor_id": message.from_user.id, "target_id": int(parts[1]), "action": "remove"
        })
        await message.answer(f"✅ Роль модератора снята с пользователя {result['user_id']}.")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        await message.answer("⛔ " + (detail[:300] or "Не удалось снять роль."))
    except Exception as exc:
        print("delmoderator failed:", exc)
        await message.answer("Не удалось связаться с сервером.")


@dp.message(Command("staffhelp"))
async def staff_help_command(message: Message):
    await message.answer(
        "🛡 <b>Команды команды ALASKA</b>\n\n"
        "/setadmin ID — назначить администратора (только создатель)\n"
        "/deladmin ID — снять администратора (только создатель)\n"
        "/setmoderator ID — назначить модератора\n"
        "/setmoderator ID chat_reports,user_moderation,view_users,profile_labels — выбрать права\n"
        "/delmoderator ID — снять модератора",
        parse_mode="HTML",
    )


@dp.callback_query()
async def withdrawal_callback(callback: CallbackQuery):
    data = callback.data or ""
    parts = data.split(":")
    if len(parts) != 3 or parts[0] != "wd" or parts[1] not in ("complete", "reject") or not parts[2].isdigit():
        return

    configured_admins = {
        value.strip() for value in os.getenv("ADMIN_IDS", "").split(",") if value.strip()
    }
    creator_id = os.getenv("CREATOR_ID", "").strip()
    if creator_id:
        configured_admins.add(creator_id)
    if not callback.from_user or str(callback.from_user.id) not in configured_admins:
        await callback.answer("У тебя нет прав администратора.", show_alert=True)
        return

    decision = parts[1]
    endpoint = "complete" if decision == "complete" else "reject"
    if not API_URL or not TOKEN:
        await callback.answer("Сервер не настроен: проверь API_URL и BOT_TOKEN.", show_alert=True)
        return

    # Acknowledge the button immediately so Telegram does not time out
    # while the API updates the database.
    await callback.answer("Заявка обрабатывается…")
    try:
        def process_request():
            payload = json.dumps({"admin_id": callback.from_user.id}).encode("utf-8")
            request = urllib.request.Request(
                f"{API_URL}/api/bot/withdrawals/{parts[2]}/{endpoint}",
                data=payload,
                headers={
                    "Content-Type": "application/json",
                    "X-Bot-Token": TOKEN,
                    "Accept": "application/json",
                },
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=20) as response:
                raw = response.read().decode("utf-8")
                parsed = json.loads(raw) if raw else {}
                if not parsed.get("ok"):
                    raise RuntimeError(parsed.get("detail") or "Сервер не подтвердил обработку заявки.")
                return parsed

        result = await asyncio.to_thread(process_request)
        if callback.message:
            try:
                old_text = callback.message.text or callback.message.caption or ""
                suffix = "✅ ОДОБРЕНО · ДЕМО" if decision == "complete" else "❌ ОТКЛОНЕНО"
                await callback.message.edit_text(
                    old_text + "\\n\\n" + suffix,
                    reply_markup=None,
                    parse_mode="HTML",
                )
            except Exception as edit_error:
                print("Could not update demo request message:", edit_error)
        print(f"Demo withdrawal {parts[2]} processed: {result}")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        try:
            parsed = json.loads(detail)
            detail = str(parsed.get("detail") or parsed.get("message") or detail)
        except Exception:
            pass
        error_text = f"Ошибка API ({exc.code}): {detail[:700]}"
        print("Demo withdrawal API error:", error_text)
        if callback.message:
            await callback.message.answer("⚠️ " + error_text)
    except Exception as exc:
        error_text = f"Не удалось обработать заявку: {type(exc).__name__}: {exc}"
        print("Demo withdrawal action failed:", error_text)
        if callback.message:
            await callback.message.answer("⚠️ " + error_text[:900])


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
