import os, json, hmac, hashlib, urllib.parse, urllib.request, re, html, secrets, time
from dotenv import load_dotenv
load_dotenv()
from datetime import datetime, timezone, date
from typing import Optional
import psycopg2
from psycopg2.extras import RealDictCursor
from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
DATABASE_URL = os.getenv("DATABASE_URL", "")
CONFIG_ADMIN_IDS = {int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}
ADMIN_IDS = set(CONFIG_ADMIN_IDS)
CREATOR_ID = int(os.getenv("CREATOR_ID", "0") or 0)
if CREATOR_ID: ADMIN_IDS.add(CREATOR_ID)
TELEGRAM_CHANNEL = os.getenv("TELEGRAM_CHANNEL", "")
DEFAULT_ORIGINS = ["https://alaska-gifts-frontend-production.up.railway.app"]
ORIGINS = [x.strip() for x in os.getenv("FRONTEND_ORIGIN", "").split(",") if x.strip() and x.strip() != "*"]
ORIGINS = list(dict.fromkeys(DEFAULT_ORIGINS + ORIGINS))
app = FastAPI(title="ALASKA GIFTS API", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=list(dict.fromkeys(ORIGINS + ["null"])), allow_origin_regex=r"https://.*", allow_credentials=True, allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"], allow_headers=["Authorization", "Content-Type", "X-Bot-Token", "Accept", "Origin"])

def notify_admins_about_withdrawal(request_id, user_id, username, first_name, gift_name):
    if not BOT_TOKEN or not ADMIN_IDS:
        print("Withdrawal notification skipped: BOT_TOKEN or ADMIN_IDS is missing")
        return
    display_name = html.escape(first_name or "Пользователь")
    user_label = f"@{html.escape(username)}" if username else "username не указан"
    gift_label = html.escape(gift_name or "Подарок")
    message = (
        "🧪 <b>Демо-заявка на получение подарка</b>\n\n"
        f"🎁 Подарок: <b>{gift_label}</b>\n"
        f"👤 Пользователь: {display_name}\n"
        f"🔗 {user_label}\n"
        f"🆔 Telegram ID: <code>{user_id}</code>\n"
        f"📄 Заявка №<code>{request_id}</code>\n\n"
        "Выбери решение. Это только демонстрация: подарок не отправляется и не передаётся."
    )
    keyboard = {
        "inline_keyboard": [
            [
                {"text": "✅ Принять (демо)", "callback_data": f"wd:complete:{request_id}"},
                {"text": "❌ Отклонить", "callback_data": f"wd:reject:{request_id}"}
            ],
            [{"text": "👤 Открыть профиль пользователя", "url": f"tg://user?id={user_id}"}]
        ]
    }
    for admin_id in ADMIN_IDS:
        try:
            payload = urllib.parse.urlencode({
                "chat_id": str(admin_id),
                "text": message,
                "parse_mode": "HTML",
                "reply_markup": json.dumps(keyboard, ensure_ascii=False),
                "disable_web_page_preview": "true",
            }).encode("utf-8")
            request = urllib.request.Request(
                f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
                data=payload,
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=8) as response:
                result = json.loads(response.read().decode("utf-8"))
                if not result.get("ok"):
                    print(f"Withdrawal notification failed for admin {admin_id}: {result}")
        except Exception as exc:
            print(f"Withdrawal notification failed for admin {admin_id}: {exc}")


def notify_admins_about_virtual_premium_win(user_id, username, first_name, case_name, gift_name):
    if not BOT_TOKEN or not ADMIN_IDS:
        print("Premium virtual-win notification skipped: BOT_TOKEN or ADMIN_IDS is missing")
        return
    display_name = html.escape(first_name or "Пользователь")
    user_label = "@" + html.escape(username) if username else "username не указан"
    message = (
        "✨ <b>Выпал виртуальный предмет ALASKA PREMIUM</b>\n\n"
        + "🎁 Предмет: <b>" + html.escape(gift_name) + "</b>\n"
        + "📦 Кейс: <b>" + html.escape(case_name) + "</b>\n"
        + "👤 Пользователь: " + display_name + "\n"
        + "🔗 " + user_label + "\n"
        + "🆔 Telegram ID: <code>" + str(user_id) + "</code>\n\n"
        + "Это виртуальный предмет внутри ALASKA GIFTS, а не подписка Telegram Premium. Продажа, обмен и вывод недоступны."
    )
    for admin_id in ADMIN_IDS:
        try:
            payload = urllib.parse.urlencode({"chat_id": str(admin_id), "text": message, "parse_mode": "HTML", "disable_web_page_preview": "true"}).encode("utf-8")
            request = urllib.request.Request("https://api.telegram.org/bot" + BOT_TOKEN + "/sendMessage", data=payload, method="POST")
            with urllib.request.urlopen(request, timeout=8) as response:
                result = json.loads(response.read().decode("utf-8"))
                if not result.get("ok"):
                    print("Premium virtual-win notification failed for admin", admin_id, result)
        except Exception as exc:
            print("Premium virtual-win notification failed for admin", admin_id, exc)


def db():
    if not DATABASE_URL:
        raise HTTPException(503, "DATABASE_URL is not configured")
    return psycopg2.connect(DATABASE_URL.replace("postgres://", "postgresql://", 1), cursor_factory=RealDictCursor, sslmode="prefer")

def init_db():
    with db() as c, c.cursor() as q:
        q.execute("""
        CREATE TABLE IF NOT EXISTS users(
          tg_id BIGINT PRIMARY KEY, username TEXT, first_name TEXT NOT NULL DEFAULT '',
          balance BIGINT NOT NULL DEFAULT 0 CHECK(balance >= 0),
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), best_gift_value BIGINT NOT NULL DEFAULT 0,
          cases_opened BIGINT NOT NULL DEFAULT 0,
          is_blocked BOOLEAN NOT NULL DEFAULT FALSE,
          blocked_reason TEXT NOT NULL DEFAULT '',
          blocked_at TIMESTAMPTZ,
          blocked_by BIGINT
        );
        ALTER TABLE users ADD COLUMN IF NOT EXISTS last_seen_at TIMESTAMPTZ;
        ALTER TABLE users ADD COLUMN IF NOT EXISTS is_blocked BOOLEAN NOT NULL DEFAULT FALSE;
        ALTER TABLE users ADD COLUMN IF NOT EXISTS blocked_reason TEXT NOT NULL DEFAULT '';
        ALTER TABLE users ADD COLUMN IF NOT EXISTS blocked_at TIMESTAMPTZ;
        ALTER TABLE users ADD COLUMN IF NOT EXISTS blocked_by BIGINT;
        ALTER TABLE users ADD COLUMN IF NOT EXISTS total_exp BIGINT NOT NULL DEFAULT 0;
        ALTER TABLE users ADD COLUMN IF NOT EXISTS alaska_id TEXT;
        ALTER TABLE users ADD COLUMN IF NOT EXISTS profile_bio TEXT NOT NULL DEFAULT '';
        ALTER TABLE users ADD COLUMN IF NOT EXISTS favorite_gift_id BIGINT;
        ALTER TABLE users ADD COLUMN IF NOT EXISTS featured_achievements TEXT[] NOT NULL DEFAULT '{}';
        CREATE UNIQUE INDEX IF NOT EXISTS users_alaska_id_lower_unique ON users(LOWER(alaska_id)) WHERE alaska_id IS NOT NULL;
        CREATE TABLE IF NOT EXISTS app_settings(
          key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT ''
        );
        INSERT INTO app_settings(key,value) VALUES('maintenance_until','')
        ON CONFLICT(key) DO NOTHING;
        INSERT INTO app_settings(key,value) VALUES('maintenance_mode','false')
        ON CONFLICT(key) DO NOTHING;
        INSERT INTO app_settings(key,value) VALUES('upgrader_enabled','true')
        ON CONFLICT(key) DO NOTHING;
        CREATE TABLE IF NOT EXISTS ledger(
          id BIGSERIAL PRIMARY KEY, tg_id BIGINT NOT NULL REFERENCES users(tg_id),
          amount BIGINT NOT NULL, reason TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE OR REPLACE FUNCTION alaska_exp_from_ledger() RETURNS TRIGGER AS $$
        BEGIN
          IF NEW.amount < 0 THEN
            UPDATE users SET total_exp=total_exp+ABS(NEW.amount) WHERE tg_id=NEW.tg_id;
          END IF;
          RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        DROP TRIGGER IF EXISTS ledger_spend_exp_trigger ON ledger;
        CREATE TRIGGER ledger_spend_exp_trigger AFTER INSERT ON ledger
          FOR EACH ROW EXECUTE FUNCTION alaska_exp_from_ledger();
        CREATE TABLE IF NOT EXISTS gifts(
          id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL, emoji TEXT NOT NULL DEFAULT '🎁',
          rarity TEXT NOT NULL DEFAULT 'common', virtual_value BIGINT NOT NULL DEFAULT 0
        );
        ALTER TABLE gifts ADD COLUMN IF NOT EXISTS collectible BOOLEAN NOT NULL DEFAULT FALSE;
        ALTER TABLE gifts ADD COLUMN IF NOT EXISTS active BOOLEAN NOT NULL DEFAULT TRUE;
        CREATE TABLE IF NOT EXISTS cases(
          id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
          price BIGINT NOT NULL CHECK(price >= 0), emoji TEXT NOT NULL DEFAULT '🎁', active BOOLEAN NOT NULL DEFAULT TRUE,
          category TEXT NOT NULL DEFAULT 'standard'
        );
        ALTER TABLE cases ADD COLUMN IF NOT EXISTS category TEXT NOT NULL DEFAULT 'standard';
        CREATE TABLE IF NOT EXISTS case_rewards(
          case_id BIGINT REFERENCES cases(id) ON DELETE CASCADE,
          gift_id BIGINT REFERENCES gifts(id) ON DELETE CASCADE,
          weight INTEGER NOT NULL CHECK(weight > 0), PRIMARY KEY(case_id,gift_id)
        );
        ALTER TABLE case_rewards DROP CONSTRAINT IF EXISTS case_rewards_pkey;
        ALTER TABLE case_rewards ALTER COLUMN gift_id DROP NOT NULL;
        ALTER TABLE case_rewards ADD COLUMN IF NOT EXISTS id BIGSERIAL;
        CREATE UNIQUE INDEX IF NOT EXISTS case_rewards_id_unique ON case_rewards(id);
        ALTER TABLE case_rewards ADD COLUMN IF NOT EXISTS reward_type TEXT NOT NULL DEFAULT 'gift';
        ALTER TABLE case_rewards ADD COLUMN IF NOT EXISTS reward_amount BIGINT NOT NULL DEFAULT 0;
        CREATE TABLE IF NOT EXISTS inventory(
          id BIGSERIAL PRIMARY KEY, tg_id BIGINT REFERENCES users(tg_id),
          gift_id BIGINT REFERENCES gifts(id), acquired_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','sold','withdrawn'))
        );
        ALTER TABLE inventory ADD COLUMN IF NOT EXISTS status TEXT NOT NULL DEFAULT 'active';
        ALTER TABLE inventory ADD COLUMN IF NOT EXISTS withdrawable BOOLEAN NOT NULL DEFAULT TRUE;
        ALTER TABLE inventory ADD COLUMN IF NOT EXISTS sold_at TIMESTAMPTZ;
        ALTER TABLE inventory DROP CONSTRAINT IF EXISTS inventory_status_check;
        ALTER TABLE inventory ADD CONSTRAINT inventory_status_check CHECK(status IN ('active','sold','withdrawn','burned','upgraded','admin_removed'));
        CREATE TABLE IF NOT EXISTS admin_inventory_actions(
          id BIGSERIAL PRIMARY KEY, admin_tg_id BIGINT NOT NULL, user_tg_id BIGINT NOT NULL,
          inventory_id BIGINT, gift_id BIGINT, action TEXT NOT NULL,
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS gift_upgrade_history(
          id BIGSERIAL PRIMARY KEY, tg_id BIGINT NOT NULL REFERENCES users(tg_id),
          source_inventory_id BIGINT NOT NULL, source_gift_id BIGINT NOT NULL REFERENCES gifts(id),
          target_gift_id BIGINT NOT NULL REFERENCES gifts(id), source_value BIGINT NOT NULL,
          target_value BIGINT NOT NULL, chance_basis_points INTEGER NOT NULL,
          success BOOLEAN NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS gift_withdrawals(
          id BIGSERIAL PRIMARY KEY,
          inventory_id BIGINT NOT NULL REFERENCES inventory(id),
          tg_id BIGINT NOT NULL REFERENCES users(tg_id),
          gift_id BIGINT NOT NULL REFERENCES gifts(id),
          status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','completed','rejected')),
          requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          processed_at TIMESTAMPTZ,
          processed_by BIGINT
        );
        ALTER TABLE gift_withdrawals ADD COLUMN IF NOT EXISTS requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW();
        ALTER TABLE gift_withdrawals ADD COLUMN IF NOT EXISTS processed_at TIMESTAMPTZ;
        ALTER TABLE gift_withdrawals ADD COLUMN IF NOT EXISTS processed_by BIGINT;
        CREATE UNIQUE INDEX IF NOT EXISTS one_pending_withdrawal_per_item
          ON gift_withdrawals(inventory_id) WHERE status='pending';
        CREATE TABLE IF NOT EXISTS tasks(
          id BIGSERIAL PRIMARY KEY, title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
          reward BIGINT NOT NULL CHECK(reward > 0), kind TEXT NOT NULL DEFAULT 'manual',
          channel TEXT, url TEXT, active BOOLEAN NOT NULL DEFAULT TRUE
        );
        CREATE TABLE IF NOT EXISTS task_claims(
          tg_id BIGINT REFERENCES users(tg_id), task_id BIGINT REFERENCES tasks(id),
          claimed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), PRIMARY KEY(tg_id,task_id)
        );
        CREATE TABLE IF NOT EXISTS daily_task_claims(
          tg_id BIGINT REFERENCES users(tg_id), task_id BIGINT REFERENCES tasks(id),
          claim_date DATE NOT NULL DEFAULT CURRENT_DATE, claimed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          PRIMARY KEY(tg_id,task_id,claim_date)
        );
        CREATE TABLE IF NOT EXISTS case_history(
          id BIGSERIAL PRIMARY KEY, tg_id BIGINT REFERENCES users(tg_id),
          case_id BIGINT REFERENCES cases(id), gift_id BIGINT REFERENCES gifts(id),
          result TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS user_achievements(
          tg_id BIGINT NOT NULL REFERENCES users(tg_id),
          achievement_key TEXT NOT NULL,
          reward BIGINT NOT NULL DEFAULT 0,
          unlocked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          PRIMARY KEY(tg_id,achievement_key)
        );
        CREATE TABLE IF NOT EXISTS referrals(
          referred_id BIGINT PRIMARY KEY REFERENCES users(tg_id),
          referrer_id BIGINT NOT NULL REFERENCES users(tg_id),
          reward BIGINT NOT NULL DEFAULT 3 CHECK(reward > 0),
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          CHECK(referred_id <> referrer_id)
        );
        CREATE TABLE IF NOT EXISTS referral_task_progress(
          tg_id BIGINT PRIMARY KEY REFERENCES users(tg_id) ON DELETE CASCADE,
          progress_count INTEGER NOT NULL DEFAULT 0 CHECK(progress_count >= 0),
          updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS friendships(
          user_low BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,
          user_high BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          PRIMARY KEY(user_low,user_high), CHECK(user_low < user_high)
        );
        CREATE TABLE IF NOT EXISTS friend_requests(
          id BIGSERIAL PRIMARY KEY,
          sender_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,
          receiver_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,
          status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','accepted','rejected','cancelled')),
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          UNIQUE(sender_id,receiver_id), CHECK(sender_id <> receiver_id)
        );
        CREATE TABLE IF NOT EXISTS app_notifications(
          id BIGSERIAL PRIMARY KEY, tg_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,
          kind TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',
          read_at TIMESTAMPTZ, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS app_notifications_user_created ON app_notifications(tg_id,created_at DESC);
        CREATE TABLE IF NOT EXISTS daily_activity(
          tg_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,
          activity_date DATE NOT NULL, streak_day INTEGER NOT NULL,
          PRIMARY KEY(tg_id,activity_date)
        );
        CREATE TABLE IF NOT EXISTS weekly_progress(
          tg_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,
          week_start DATE NOT NULL, cases_opened INTEGER NOT NULL DEFAULT 0,
          claimed BOOLEAN NOT NULL DEFAULT FALSE, PRIMARY KEY(tg_id,week_start)
        );
        CREATE TABLE IF NOT EXISTS seasonal_events(
          id BIGSERIAL PRIMARY KEY, title TEXT NOT NULL, theme TEXT NOT NULL DEFAULT 'winter',
          starts_at TIMESTAMPTZ, ends_at TIMESTAMPTZ, active BOOLEAN NOT NULL DEFAULT FALSE,
          config JSONB NOT NULL DEFAULT '{}'::jsonb
        );
        CREATE TABLE IF NOT EXISTS season_collections(
          id BIGSERIAL PRIMARY KEY,
          season_id BIGINT NOT NULL REFERENCES seasonal_events(id) ON DELETE CASCADE,
          title TEXT NOT NULL,
          description TEXT NOT NULL DEFAULT '',
          reward_exp INTEGER NOT NULL DEFAULT 500 CHECK(reward_exp>=0),
          frame_title TEXT NOT NULL DEFAULT '',
          frame_icon TEXT NOT NULL DEFAULT '❄',
          active BOOLEAN NOT NULL DEFAULT TRUE,
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS season_collection_items(
          collection_id BIGINT NOT NULL REFERENCES season_collections(id) ON DELETE CASCADE,
          gift_id BIGINT NOT NULL REFERENCES gifts(id) ON DELETE CASCADE,
          PRIMARY KEY(collection_id,gift_id)
        );
        CREATE TABLE IF NOT EXISTS season_collection_claims(
          tg_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,
          collection_id BIGINT NOT NULL REFERENCES season_collections(id) ON DELETE CASCADE,
          claimed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          PRIMARY KEY(tg_id,collection_id)
        );
        CREATE TABLE IF NOT EXISTS cosmetic_items(
          id BIGSERIAL PRIMARY KEY, kind TEXT NOT NULL CHECK(kind IN ('title','frame')),
          title TEXT NOT NULL, icon TEXT NOT NULL DEFAULT '✦', description TEXT NOT NULL DEFAULT '',
          unlock_level INTEGER NOT NULL DEFAULT 1, active BOOLEAN NOT NULL DEFAULT TRUE
        );
        ALTER TABLE cosmetic_items ADD COLUMN IF NOT EXISTS price_ac INTEGER NOT NULL DEFAULT 100;
        CREATE TABLE IF NOT EXISTS user_cosmetics(
          tg_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,
          cosmetic_id BIGINT NOT NULL REFERENCES cosmetic_items(id) ON DELETE CASCADE,
          acquired_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), PRIMARY KEY(tg_id,cosmetic_id)
        );
        CREATE TABLE IF NOT EXISTS user_equipped_cosmetics(
          tg_id BIGINT PRIMARY KEY REFERENCES users(tg_id) ON DELETE CASCADE,
          title_id BIGINT REFERENCES cosmetic_items(id), frame_id BIGINT REFERENCES cosmetic_items(id)
        );
        CREATE TABLE IF NOT EXISTS season_pass_levels(
          season_id BIGINT NOT NULL REFERENCES seasonal_events(id) ON DELETE CASCADE,
          level INTEGER NOT NULL CHECK(level BETWEEN 1 AND 200),
          title TEXT NOT NULL,
          reward_type TEXT NOT NULL CHECK(reward_type IN ('ac','exp','title','frame')),
          reward_value BIGINT NOT NULL DEFAULT 0 CHECK(reward_value>=0),
          reward_name TEXT NOT NULL DEFAULT '',
          reward_icon TEXT NOT NULL DEFAULT '🎁',
          PRIMARY KEY(season_id,level)
        );
        CREATE TABLE IF NOT EXISTS season_pass_level_claims(
          tg_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,
          season_id BIGINT NOT NULL REFERENCES seasonal_events(id) ON DELETE CASCADE,
          level INTEGER NOT NULL,
          claimed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          PRIMARY KEY(tg_id,season_id,level)
        );
        CREATE TABLE IF NOT EXISTS season_pass_claims(
          tg_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,
          season_id BIGINT NOT NULL REFERENCES seasonal_events(id) ON DELETE CASCADE,
          milestone INTEGER NOT NULL, claimed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          PRIMARY KEY(tg_id,season_id,milestone)
        );
        CREATE TABLE IF NOT EXISTS custom_achievements(
          id BIGSERIAL PRIMARY KEY, achievement_key TEXT NOT NULL UNIQUE,
          title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
          reward_exp INTEGER NOT NULL DEFAULT 500, active BOOLEAN NOT NULL DEFAULT TRUE,
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS missions(
          id BIGSERIAL PRIMARY KEY,
          title TEXT NOT NULL,
          description TEXT NOT NULL DEFAULT '',
          period TEXT NOT NULL CHECK(period IN ('daily','weekly')),
          metric TEXT NOT NULL CHECK(metric IN ('cases_opened','daily_checkin','friends_added','upgrade_attempts','gifts_collected')),
          target INTEGER NOT NULL CHECK(target BETWEEN 1 AND 100000),
          reward_ac BIGINT NOT NULL DEFAULT 0 CHECK(reward_ac BETWEEN 0 AND 100000),
          reward_exp INTEGER NOT NULL DEFAULT 0 CHECK(reward_exp BETWEEN 0 AND 100000),
          active BOOLEAN NOT NULL DEFAULT TRUE,
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS mission_progress(
          tg_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,
          mission_id BIGINT NOT NULL REFERENCES missions(id) ON DELETE CASCADE,
          period_start DATE NOT NULL,
          progress INTEGER NOT NULL DEFAULT 0 CHECK(progress >= 0),
          claimed BOOLEAN NOT NULL DEFAULT FALSE,
          updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          PRIMARY KEY(tg_id,mission_id,period_start)
        );
        CREATE INDEX IF NOT EXISTS mission_progress_user_period ON mission_progress(tg_id,period_start);
        CREATE TABLE IF NOT EXISTS collection_set_claims(
          tg_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,
          rarity TEXT NOT NULL, claimed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          PRIMARY KEY(tg_id,rarity)
        );
        CREATE TABLE IF NOT EXISTS tournament_claims(
          tg_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,
          week_start DATE NOT NULL, rank INTEGER NOT NULL, exp_reward INTEGER NOT NULL,
          claimed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), PRIMARY KEY(tg_id,week_start)
        );
        CREATE TABLE IF NOT EXISTS promo_codes(
          id BIGSERIAL PRIMARY KEY,
          code TEXT NOT NULL UNIQUE,
          reward BIGINT NOT NULL CHECK(reward > 0),
          max_uses INTEGER NOT NULL CHECK(max_uses > 0),
          used_count INTEGER NOT NULL DEFAULT 0 CHECK(used_count >= 0),
          active BOOLEAN NOT NULL DEFAULT TRUE,
          created_by BIGINT NOT NULL,
          created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS promo_redemptions(
          id BIGSERIAL PRIMARY KEY,
          promo_id BIGINT NOT NULL REFERENCES promo_codes(id),
          tg_id BIGINT NOT NULL REFERENCES users(tg_id),
          redeemed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
          UNIQUE(promo_id,tg_id)
        );
        """)
        q.execute("""INSERT INTO missions(title,description,period,metric,target,reward_ac,reward_exp)
          SELECT 'Ежедневный старт','Открой 3 кейса за день','daily','cases_opened',3,10,50
          WHERE NOT EXISTS (SELECT 1 FROM missions WHERE title='Ежедневный старт' AND period='daily')""")
        q.execute("""INSERT INTO missions(title,description,period,metric,target,reward_ac,reward_exp)
          SELECT 'Мастер апгрейда','Выполни 3 попытки апгрейда за неделю','weekly','upgrade_attempts',3,50,200
          WHERE NOT EXISTS (SELECT 1 FROM missions WHERE title='Мастер апгрейда' AND period='weekly')""")
        cosmetics_seed = [
          ("title","Новичок ALASKA","✦","Стартовый титул",1),
          ("title","Исследователь","🧭","Открой 5-й уровень",5),
          ("title","Коллекционер","💎","Открой 10-й уровень",10),
          ("title","Легенда ALASKA","👑","Открой 25-й уровень",25),
          ("frame","Фиолетовый контур","🟣","Стартовая рамка профиля",1),
          ("frame","Северное сияние","🌌","Открой 10-й уровень",10),
          ("frame","Ледяной кристалл","❄️","Открой 25-й уровень",25),
        ]
        for kind,title,icon,description,unlock_level in cosmetics_seed:
            q.execute("INSERT INTO cosmetic_items(kind,title,icon,description,unlock_level) SELECT %s,%s,%s,%s,%s WHERE NOT EXISTS (SELECT 1 FROM cosmetic_items WHERE kind=%s AND title=%s)",(kind,title,icon,description,unlock_level,kind,title))

        # Каталог подарков ALASKA GIFTS: обновляем по названию, не меняя существующие ID.
        gift_catalog = [
          ("Мишка","🧸","common",15),
          ("Сердце","❤️","common",15),
          ("Роза","🌹","common",25),
          ("Торт","🎂","rare",50),
          ("Букет цветов","💐","rare",50),
          ("Ракета","🚀","rare",50),
          ("Золотой кубок","🏆","epic",100),
          ("Кольцо с бриллиантом","💍","epic",100),
          ("Алмаз","💎","epic",100),
          ("Шампанское","🍾","rare",50),
        ]
        gift_ids = {}
        for name, emoji, rarity, value in gift_catalog:
            q.execute("SELECT id FROM gifts WHERE name=%s ORDER BY id LIMIT 1",(name,))
            row=q.fetchone()
            if row:
                gift_ids[name]=row["id"]
                q.execute("UPDATE gifts SET emoji=%s,rarity=%s,virtual_value=%s WHERE id=%s",
                          (emoji,rarity,value,row["id"]))
            else:
                q.execute("INSERT INTO gifts(name,emoji,rarity,virtual_value) VALUES(%s,%s,%s,%s) RETURNING id",
                          (name,emoji,rarity,value))
                gift_ids[name]=q.fetchone()["id"]

        # Убираем устаревший демонстрационный кейс, сохраняя историю открытий.
        q.execute("UPDATE cases SET active=FALSE WHERE name='Первый кейс'")
        case_catalog = [
          ("ХАЛЯВА","Лёгкий старт коллекции",25,"🎁",[
            ("Мишка",30),("Сердце",40),("Букет цветов",10),("Роза",20)
          ]),
          ("СОЛИДНЫЙ","Подарки более высокой редкости",50,"💜",[
            ("Мишка",30),("Роза",40),("Кольцо с бриллиантом",10),("Алмаз",10),("Золотой кубок",10)
          ]),
        ]
        for name, description, price, emoji, rewards in case_catalog:
            q.execute("SELECT id FROM cases WHERE name=%s ORDER BY id LIMIT 1",(name,))
            row=q.fetchone()
            if row:
                cid=row["id"]
                q.execute("UPDATE cases SET description=%s,price=%s,emoji=%s,active=TRUE WHERE id=%s",
                          (description,price,emoji,cid))
            else:
                q.execute("INSERT INTO cases(name,description,price,emoji,active) VALUES(%s,%s,%s,%s,TRUE) RETURNING id",
                          (name,description,price,emoji))
                cid=q.fetchone()["id"]
            q.execute("DELETE FROM case_rewards WHERE case_id=%s",(cid,))
            for gift_name, chance in rewards:
                q.execute("INSERT INTO case_rewards(case_id,gift_id,weight) VALUES(%s,%s,%s)",
                          (cid,gift_ids[gift_name],chance))


        # Коллекционные подарки ALASKA GIFTS. Стоимость устанавливает администратор в панели.
        collectible_catalog = [
          ("Record Player","📀"),("Crystal Ball","🔮"),("Flying Broom","🧹"),
          ("Bunny Muffin","🐰"),("Mad Pumpkin","🎃"),("Sleigh Bell","🔔"),
          ("UFC Strike","🥊"),("Trapped Heart","💝"),("Snow Globe","🌨️"),
          ("Hanging Star","⭐"),("Sky Stilettos","👠"),("Bonded Ring","💍"),
          ("Instant Ramen","🍜"),("Lol Pop","🍭"),("Swag Bag","🛍️"),
          ("Pool Float","🛟"),("Happy Brownie","🍫"),("Ice Cream","🍦"),
          ("Restless Jar","🫙"),("Fresh Socks","🧦"),("Clover Pin","🍀"),
          ("Faith Amulet","🧿"),("Whip Cupcake","🧁"),("Light Sword","⚔️"),("Plush Pepe","🐸"),
          ("Victory Medal","🏅"),("Pet Snake","🐍"),("Candy Cane","🍬"),
          ("Spiced Wine","🍷"),("Lush Bouquet","💐"),("Timeless Book","📖"),("ALASKA PREMIUM · 3 месяца","💜"),("ALASKA PREMIUM · 6 месяцев","💎"),("ALASKA PREMIUM · 12 месяцев","👑")
        ]
        collectible_ids = {}
        for name, emoji in collectible_catalog:
            q.execute("SELECT id FROM gifts WHERE name=%s ORDER BY id LIMIT 1", (name,))
            row = q.fetchone()
            if row:
                collectible_ids[name] = row["id"]
                q.execute("UPDATE gifts SET emoji=%s,rarity='collectible',collectible=TRUE WHERE id=%s",
                          (emoji,row["id"]))
            else:
                q.execute("""INSERT INTO gifts(name,emoji,rarity,virtual_value,collectible)
                             VALUES(%s,%s,'collectible',0,TRUE) RETURNING id""",(name,emoji))
                collectible_ids[name] = q.fetchone()["id"]

        # Plush Pepe добавлен отдельно от кейсов; фиксированная стоимость по запросу.
        q.execute("UPDATE gifts SET virtual_value=3000000,rarity='collectible',collectible=TRUE,active=TRUE WHERE name='Plush Pepe'")

        # Виртуальный кейс ALASKA PREMIUM: три коллекционных предмета с равными шансами.
        premium_names = ["ALASKA PREMIUM · 3 месяца", "ALASKA PREMIUM · 6 месяцев", "ALASKA PREMIUM · 12 месяцев"]
        q.execute("SELECT id FROM cases WHERE name=%s ORDER BY id LIMIT 1", ("ALASKA PREMIUM",))
        premium_case = q.fetchone()
        if premium_case:
            premium_case_id = premium_case["id"]
            q.execute("UPDATE cases SET description=%s,price=1800,emoji=%s,active=TRUE,category=%s WHERE id=%s",
                      ("Три виртуальных коллекционных предмета. Не являются подпиской Telegram.", "💜", "custom_virtual", premium_case_id))
        else:
            q.execute("INSERT INTO cases(name,description,price,emoji,active,category) VALUES(%s,%s,1800,%s,TRUE,%s) RETURNING id",
                      ("ALASKA PREMIUM", "Три виртуальных коллекционных предмета. Не являются подпиской Telegram.", "💜", "custom_virtual"))
            premium_case_id = q.fetchone()["id"]
        q.execute("DELETE FROM case_rewards WHERE case_id=%s", (premium_case_id,))
        for premium_name in premium_names:
            q.execute("INSERT INTO case_rewards(case_id,gift_id,weight) VALUES(%s,%s,1)",
                      (premium_case_id, collectible_ids[premium_name]))
        # Полностью отключаем подарок «Корона»: убираем из кейсов и всех каталогов.
        q.execute("UPDATE gifts SET active=FALSE WHERE name='Корона'")
        q.execute("""DELETE FROM case_rewards
                     WHERE gift_id IN (SELECT id FROM gifts WHERE name='Корона')""")

        # Старые демонстрационные коллекционные кейсы больше не создаём.
        # Переводим прежние 10 кейсов в архив, чтобы администратор создал свои через панель.
        q.execute("""UPDATE cases SET active=FALSE,category='legacy_collectible'
                     WHERE category='collectible' AND name IN (
                       'COLLECTION 01','COLLECTION 02','COLLECTION 03','COLLECTION 04','COLLECTION 05',
                       'COLLECTION 06','COLLECTION 07','COLLECTION 08','COLLECTION 09','COLLECTION 10'
                     )""")

        # Кейс «ЗВЁЗДЫ»: призы начисляются в основной баланс AC.
        q.execute("SELECT id FROM cases WHERE name=%s ORDER BY id LIMIT 1",("ЗВЁЗДЫ",))
        stars_case=q.fetchone()
        if stars_case:
            stars_id=stars_case["id"]
            q.execute("UPDATE cases SET description=%s,price=100,emoji=%s,active=TRUE WHERE id=%s",
                      ("Выиграй от 50 до 200 AC на баланс","⭐",stars_id))
        else:
            q.execute("INSERT INTO cases(name,description,price,emoji,active) VALUES(%s,%s,100,%s,TRUE) RETURNING id",
                      ("ЗВЁЗДЫ","Выиграй от 50 до 200 AC на баланс","⭐"))
            stars_id=q.fetchone()["id"]
        q.execute("DELETE FROM case_rewards WHERE case_id=%s",(stars_id,))
        for amount, chance in [(50,25),(100,50),(150,15),(200,10)]:
            q.execute("""INSERT INTO case_rewards(case_id,gift_id,weight,reward_type,reward_amount)
                         VALUES(%s,NULL,%s,'balance',%s)""",(stars_id,chance,amount))

        q.execute("SELECT COUNT(*) AS n FROM gifts")
        if q.fetchone()["n"] == 0:
            q.executemany("INSERT INTO gifts(name,emoji,rarity,virtual_value) VALUES(%s,%s,%s,%s)", [
              ("Мишка","🧸","common",100),("Сердце","❤️","common",120),("Роза","🌹","common",25),
              ("Алмаз","💎","epic",600)])
        # Единая фиксированная стоимость Розы. Обновляем все дубликаты,
        # чтобы старые записи не показывались с прежней ценой.
        q.execute("UPDATE gifts SET virtual_value=25 WHERE name='Роза'")
        q.execute("SELECT COUNT(*) AS n FROM cases")
        if q.fetchone()["n"] == 0:
            q.execute("INSERT INTO cases(name,description,price,emoji) VALUES(%s,%s,%s,%s) RETURNING id",
                      ("Первый кейс","Начни свою коллекцию",100,"🎁"))
            cid=q.fetchone()["id"]
            q.execute("SELECT id FROM gifts ORDER BY id")
            ids=[r["id"] for r in q.fetchall()]
            for gid,w in zip(ids,[45,30,15,8,2]):
                q.execute("INSERT INTO case_rewards(case_id,gift_id,weight) VALUES(%s,%s,%s)",(cid,gid,w))
        q.execute("SELECT COUNT(*) AS n FROM tasks")
        if q.fetchone()["n"] == 0:
            q.execute("INSERT INTO tasks(title,description,reward,kind,url) VALUES(%s,%s,%s,%s,%s)",
                      ("Ежедневный бонус","Заходи каждый день и забирай награду",50,"daily",""))
            q.execute("INSERT INTO tasks(title,description,reward,kind,url,channel) VALUES(%s,%s,%s,%s,%s,%s)",
                      ("Подписка на канал","Подпишись на наш Telegram-канал",100,"channel","https://t.me/alaskatgkk","@alaskatgkk"))
        # Обновляем существующее задание подписки, если оно уже было создано ранее.
        q.execute("""UPDATE tasks SET title=%s, description=%s, reward=%s, url=%s, channel=%s
                     WHERE kind='channel'""",
                  ("Подписка на канал","Подпишись на Telegram-канал ALASKA и подтверди подписку",
                   15, "https://t.me/alaskatgkk", TELEGRAM_CHANNEL or "@alaskatgkk"))
        q.execute("UPDATE tasks SET reward=5 WHERE kind='daily'")
        # Ручное задание: реакции в канале, подтверждение пользователя без автопроверки.
        q.execute("""INSERT INTO tasks(title,description,reward,kind,url)
                     SELECT %s,%s,5,%s,%s
                     WHERE NOT EXISTS (SELECT 1 FROM tasks WHERE kind=%s)""",
                  ("Поставить реакции в канале","Поставь реакции на публикации канала ALASKA. Выполнение не проверяется автоматически — после этого подтверди задание.",
                   "reaction_manual","https://t.me/alaskatgkk","reaction_manual"))
    print("Database initialized")

@app.on_event("startup")
def startup():
    if DATABASE_URL:
        init_db()

def verify_init_data(raw: str):
    if not BOT_TOKEN:
        raise HTTPException(503, "BOT_TOKEN is not configured")
    try:
        data=dict(urllib.parse.parse_qsl(raw, keep_blank_values=True))
        received=data.pop("hash")
        check="\n".join(f"{k}={v}" for k,v in sorted(data.items()))
        secret=hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        expected=hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, received):
            raise ValueError("signature")
        auth_date=int(data.get("auth_date","0"))
        if datetime.now(timezone.utc).timestamp()-auth_date > 86400:
            raise ValueError("expired")
        user=json.loads(data["user"])
        return user
    except Exception:
        raise HTTPException(401, "Invalid or expired Telegram session")

def current_user(authorization: Optional[str]):
    if not authorization or not authorization.startswith("tma "):
        raise HTTPException(401, "Open this app inside Telegram")
    user = verify_init_data(authorization[4:])
    uid = int(user["id"])
    with db() as c, c.cursor() as q:
        q.execute("SELECT is_blocked,blocked_reason FROM users WHERE tg_id=%s", (uid,))
        state = q.fetchone()
        if state and state["is_blocked"] and uid not in ADMIN_IDS:
            reason = state.get("blocked_reason") or "Доступ ограничен администрацией"
            raise HTTPException(403, "Аккаунт заблокирован. Причина: " + reason)
    return user

def ensure_user(u):
    uid=int(u["id"])
    with db() as c, c.cursor() as q:
        q.execute("""INSERT INTO users(tg_id,username,first_name,last_seen_at) VALUES(%s,%s,%s,NOW())
          ON CONFLICT(tg_id) DO UPDATE SET username=EXCLUDED.username,first_name=EXCLUDED.first_name,last_seen_at=NOW()""",
          (uid,u.get("username"),u.get("first_name","")))
        q.execute("SELECT * FROM users WHERE tg_id=%s",(uid,))
        return q.fetchone()

class ReferralStart(BaseModel):
    user_id: int
    referrer_id: int
    username: Optional[str] = None
    first_name: str = ""

@app.post("/api/support/requests")
def create_support_request(body:dict, authorization:Optional[str]=Header(None)):
    user=current_user(authorization); me=ensure_user(user); uid=int(user["id"])
    kind=str(body.get("kind") or "support").strip().lower()
    subject=str(body.get("subject") or "").strip()
    message=str(body.get("message") or "").strip()
    if kind not in ("support","suggestion"):
        raise HTTPException(400,"Неизвестный тип обращения")
    if len(subject)>120: raise HTTPException(400,"Тема — не более 120 символов")
    if len(message)<5 or len(message)>2000:
        raise HTTPException(400,"Сообщение должно содержать от 5 до 2000 символов")
    with db() as c,c.cursor() as q:
        q.execute("""SELECT COUNT(*) AS n FROM support_requests
                     WHERE tg_id=%s AND created_at>NOW()-INTERVAL '1 hour'""",(uid,))
        if int(q.fetchone()["n"])>=5:
            raise HTTPException(429,"Можно отправить не более 5 обращений в час")
        q.execute("""INSERT INTO support_requests(tg_id,kind,subject,message)
                     VALUES(%s,%s,%s,%s) RETURNING id,created_at""",(uid,kind,subject,message))
        row=q.fetchone()
    if BOT_TOKEN and ADMIN_IDS:
        display=html.escape(me.get("first_name") or user.get("first_name") or "Пользователь")
        username=("@"+html.escape(user.get("username"))) if user.get("username") else "не указан"
        kind_title="🆘 Поддержка" if kind=="support" else "💡 Пожелание сервису"
        text_message=(f"<b>{kind_title} · обращение №{row['id']}</b>\n\n"
          f"👤 {display} ({username})\n🆔 <code>{uid}</code>\n"
          f"📌 {html.escape(subject or 'Без темы')}\n\n{html.escape(message)}")
        for admin_id in ADMIN_IDS:
            try:
                payload=urllib.parse.urlencode({"chat_id":str(admin_id),"text":text_message,"parse_mode":"HTML","disable_web_page_preview":"true"}).encode("utf-8")
                req=urllib.request.Request(f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",data=payload,method="POST")
                with urllib.request.urlopen(req,timeout=8) as response:
                    result=json.loads(response.read().decode("utf-8"))
                    if not result.get("ok"): print("Support notification failed:",admin_id,result)
            except Exception as exc:
                print("Support notification failed:",admin_id,exc)
    return {"ok":True,"id":row["id"],"created_at":row["created_at"]}

@app.get("/api/admin/support/requests")
def list_support_requests(authorization:Optional[str]=Header(None)):
    user=current_user(authorization)
    if int(user["id"]) not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    with db() as c,c.cursor() as q:
        q.execute("""SELECT r.id,r.kind,r.subject,r.message,r.status,r.created_at,r.updated_at,
                     u.tg_id,u.username,u.first_name,u.alaska_id
                     FROM support_requests r JOIN users u ON u.tg_id=r.tg_id
                     ORDER BY CASE r.status WHEN 'new' THEN 0 WHEN 'in_progress' THEN 1 ELSE 2 END,
                     r.created_at DESC LIMIT 300""")
        rows=q.fetchall()
    return {"requests":rows}

@app.patch("/api/admin/support/requests/{request_id}")
def update_support_request(request_id:int,body:dict,authorization:Optional[str]=Header(None)):
    user=current_user(authorization); admin=int(user["id"])
    if admin not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    status=str(body.get("status") or "")
    if status not in ("new","in_progress","closed"): raise HTTPException(400,"Некорректный статус")
    with db() as c,c.cursor() as q:
        q.execute("""UPDATE support_requests SET status=%s,updated_at=NOW(),reviewed_by=%s
                     WHERE id=%s RETURNING id""",(status,admin,request_id))
        if not q.fetchone(): raise HTTPException(404,"Обращение не найдено")
    return {"ok":True,"status":status}

@app.post("/api/referrals/register")
def register_referral(payload: ReferralStart, x_bot_token: Optional[str]=Header(None)):
    if not BOT_TOKEN or not x_bot_token or not hmac.compare_digest(x_bot_token, BOT_TOKEN):
        raise HTTPException(403, "Forbidden")
    if payload.user_id <= 0 or payload.referrer_id <= 0 or payload.user_id == payload.referrer_id:
        raise HTTPException(400, "Invalid referral")
    with db() as c, c.cursor() as q:
        # Referrer must exist; a placeholder row is safe if they have not opened the Mini App yet.
        q.execute("INSERT INTO users(tg_id) VALUES(%s) ON CONFLICT(tg_id) DO NOTHING", (payload.referrer_id,))
        q.execute("""INSERT INTO users(tg_id,username,first_name) VALUES(%s,%s,%s)
                     ON CONFLICT(tg_id) DO NOTHING RETURNING tg_id""",
                  (payload.user_id, payload.username, payload.first_name or ""))
        new_user = q.fetchone()
        if not new_user:
            return {"ok": True, "rewarded": False, "reason": "already_registered"}
        q.execute("""INSERT INTO referrals(referred_id,referrer_id,reward)
                     VALUES(%s,%s,3) ON CONFLICT(referred_id) DO NOTHING RETURNING referred_id""",
                  (payload.user_id, payload.referrer_id))
        if not q.fetchone():
            return {"ok": True, "rewarded": False, "reason": "already_referred"}
        q.execute("UPDATE users SET balance=balance+3 WHERE tg_id=%s", (payload.referrer_id,))
        q.execute("INSERT INTO ledger(tg_id,amount,reason) VALUES(%s,3,%s)",
                  (payload.referrer_id, "Реферальное вознаграждение"))
        q.execute("""INSERT INTO referral_task_progress(tg_id,progress_count)
                     VALUES(%s,1) ON CONFLICT(tg_id) DO UPDATE
                     SET progress_count=referral_task_progress.progress_count+1,updated_at=NOW()""",
                  (payload.referrer_id,))
    return {"ok": True, "rewarded": True, "reward": 3}

@app.get("/health")
def health():
    return {"ok":True,"service":"ALASKA GIFTS"}

def upgrader_state():
    with db() as c, c.cursor() as q:
        q.execute("SELECT value FROM app_settings WHERE key='upgrader_enabled'")
        row=q.fetchone()
    return {"active": (row or {}).get("value", "true").lower() == "true"}


def maintenance_state():
    with db() as c, c.cursor() as q:
        q.execute("SELECT key,value FROM app_settings WHERE key IN ('maintenance_until','maintenance_mode')")
        settings={row['key']: row['value'] for row in q.fetchall()}
        value=settings.get('maintenance_until') or ''
        q.execute("SELECT COALESCE(NULLIF(%s,'')::timestamptz>NOW(),FALSE) AS timed_active", (value,))
        timed_active=q.fetchone()['timed_active']
    active=(settings.get('maintenance_mode','false').lower()=='true') or bool(timed_active)
    return {'active': bool(active), 'until': value if timed_active else None,
            'message': 'ALASKA GIFTS временно закрыт на техническое обслуживание. Мы проводим доработку и сообщим, когда приложение снова откроется.'}


def broadcast_maintenance_notice():
    if not BOT_TOKEN:
        print('Maintenance broadcast skipped: BOT_TOKEN is missing')
        return
    with db() as c, c.cursor() as q:
        q.execute('SELECT tg_id FROM users')
        user_ids=[int(row['tg_id']) for row in q.fetchall()]
    message=('🛠 <b>ALASKA GIFTS временно закрывается на доработку</b>\n\n'
             'Мы проводим технические работы и улучшаем приложение. На время работ игровые функции будут недоступны.\n\n'
             'При повторном открытии приложения ты также увидишь уведомление. '
             'Мы сообщим отдельным сообщением, когда ALASKA GIFTS снова заработает.\n\n'
             'Спасибо за понимание!')
    sent=0
    failed=0
    for user_id in user_ids:
        try:
            payload=urllib.parse.urlencode({'chat_id':str(user_id),'text':message,'parse_mode':'HTML','disable_web_page_preview':'true'}).encode('utf-8')
            request=urllib.request.Request('https://api.telegram.org/bot'+BOT_TOKEN+'/sendMessage',data=payload,method='POST')
            with urllib.request.urlopen(request,timeout=8) as response:
                result=json.loads(response.read().decode('utf-8'))
                if result.get('ok'): sent+=1
                else: failed+=1
        except Exception as exc:
            failed+=1
            print('Maintenance broadcast failed for',user_id,exc)
        time.sleep(0.05)
    print(f'Maintenance broadcast complete: sent={sent}, failed={failed}, total={len(user_ids)}')


@app.get('/api/maintenance')
def get_maintenance():
    return maintenance_state()

@app.get("/api/upgrader")
def get_upgrader_state():
    return upgrader_state()


@app.post("/api/admin/upgrader")
def set_upgrader_state(body: dict, authorization: Optional[str] = Header(None)):
    u = current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS:
        raise HTTPException(403, "Доступ запрещён")
    enabled = body.get("enabled")
    if not isinstance(enabled, bool):
        raise HTTPException(400, "Укажи enabled: true или false")
    value = "true" if enabled else "false"
    with db() as c, c.cursor() as q:
        q.execute("""INSERT INTO app_settings(key,value) VALUES('upgrader_enabled',%s)
                     ON CONFLICT(key) DO UPDATE SET value=EXCLUDED.value""", (value,))
    return {"ok": True, "active": enabled}

@app.post("/api/admin/maintenance/start")
def start_maintenance(background_tasks: BackgroundTasks, authorization: Optional[str]=Header(None)):
    u=current_user(authorization)
    if int(u['id']) not in ADMIN_IDS:
        raise HTTPException(403,'Доступ запрещён')
    state=maintenance_state()
    with db() as c, c.cursor() as q:
        q.execute("INSERT INTO app_settings(key,value) VALUES('maintenance_mode','true') ON CONFLICT(key) DO UPDATE SET value='true'")
        q.execute("UPDATE app_settings SET value='' WHERE key='maintenance_until'")
    if not state['active']:
        background_tasks.add_task(broadcast_maintenance_notice)
    return {'ok':True,'active':True,'until':None,'broadcast_queued':not state['active']}

@app.post("/api/admin/maintenance/stop")
def stop_maintenance(authorization: Optional[str]=Header(None)):
    u=current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS:
        raise HTTPException(403,"Доступ запрещён")
    with db() as c, c.cursor() as q:
        q.execute("UPDATE app_settings SET value='' WHERE key='maintenance_until'")
        q.execute("UPDATE app_settings SET value='false' WHERE key='maintenance_mode'")
    return {"ok":True,"active":False,"until":None}

@app.on_event("startup")
def init_staff_roles():
    if not DATABASE_URL: return
    with db() as c, c.cursor() as q:
        q.execute("""CREATE TABLE IF NOT EXISTS staff_roles(
            tg_id BIGINT PRIMARY KEY REFERENCES users(tg_id) ON DELETE CASCADE,
            permissions JSONB NOT NULL DEFAULT '[]'::jsonb,
            assigned_by BIGINT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""")
        q.execute("""CREATE TABLE IF NOT EXISTS user_labels(
            tg_id BIGINT PRIMARY KEY REFERENCES users(tg_id) ON DELETE CASCADE,
            label VARCHAR(24) NOT NULL,
            color VARCHAR(16) NOT NULL DEFAULT '#ff6262',
            assigned_by BIGINT NOT NULL,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""")
        q.execute("""CREATE TABLE IF NOT EXISTS admin_roles(
            tg_id BIGINT PRIMARY KEY REFERENCES users(tg_id) ON DELETE CASCADE,
            assigned_by BIGINT NOT NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )""")
        q.execute("""CREATE TABLE IF NOT EXISTS support_requests(
            id BIGSERIAL PRIMARY KEY,
            tg_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,
            kind TEXT NOT NULL CHECK(kind IN ('support','suggestion')),
            subject VARCHAR(120) NOT NULL DEFAULT '',
            message TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'new' CHECK(status IN ('new','in_progress','closed')),
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            reviewed_by BIGINT
        )""")
        q.execute("CREATE INDEX IF NOT EXISTS support_requests_status_created_idx ON support_requests(status,created_at DESC)")
        q.execute("SELECT tg_id FROM admin_roles")
        ADMIN_IDS.update(int(row["tg_id"]) for row in q.fetchall())

def staff_has_permission(user, permission):
    uid=int(user["id"])
    if uid in ADMIN_IDS: return True
    with db() as c, c.cursor() as q:
        q.execute("SELECT permissions FROM staff_roles WHERE tg_id=%s",(uid,)); row=q.fetchone()
    return bool(row and permission in (row.get("permissions") or []))

@app.post("/api/bot/staff/admin")
def bot_manage_admin(body:dict, x_bot_token:Optional[str]=Header(None)):
    if not BOT_TOKEN or not x_bot_token or not hmac.compare_digest(x_bot_token,BOT_TOKEN):
        raise HTTPException(403,"Доступ бота запрещён")
    actor=int(body.get("actor_id") or 0); target=int(body.get("target_id") or 0)
    action=str(body.get("action") or "")
    if actor!=CREATOR_ID or not CREATOR_ID:
        raise HTTPException(403,"Назначать администраторов может только создатель")
    if target<=0 or target==CREATOR_ID: raise HTTPException(400,"Некорректный ID пользователя")
    if action not in ("add","remove"): raise HTTPException(400,"Некорректное действие")
    if action=="remove" and target in CONFIG_ADMIN_IDS:
        raise HTTPException(400,"Этот администратор закреплён в ADMIN_IDS Railway. Удали его ID из переменной окружения.")
    with db() as c,c.cursor() as q:
        q.execute("SELECT tg_id FROM users WHERE tg_id=%s",(target,))
        if not q.fetchone(): raise HTTPException(404,"Пользователь ещё не запускал ALASKA GIFTS")
        if action=="add":
            q.execute("INSERT INTO admin_roles(tg_id,assigned_by) VALUES(%s,%s) ON CONFLICT(tg_id) DO NOTHING",(target,actor))
            ADMIN_IDS.add(target)
            q.execute("DELETE FROM staff_roles WHERE tg_id=%s",(target,))
        else:
            q.execute("DELETE FROM admin_roles WHERE tg_id=%s",(target,))
            ADMIN_IDS.discard(target)
    return {"ok":True,"action":action,"user_id":target}

@app.post("/api/bot/staff/moderator")
def bot_manage_moderator(body:dict, x_bot_token:Optional[str]=Header(None)):
    if not BOT_TOKEN or not x_bot_token or not hmac.compare_digest(x_bot_token,BOT_TOKEN):
        raise HTTPException(403,"Доступ бота запрещён")
    actor=int(body.get("actor_id") or 0); target=int(body.get("target_id") or 0)
    action=str(body.get("action") or "")
    if actor not in ADMIN_IDS: raise HTTPException(403,"Назначать модераторов может только администратор")
    if target<=0 or target in ADMIN_IDS or target==CREATOR_ID: raise HTTPException(400,"Нельзя назначить модератором администратора")
    if action not in ("add","remove"): raise HTTPException(400,"Некорректное действие")
    permissions=body.get("permissions") or ["chat_reports","user_moderation","view_users"]
    allowed={"chat_reports","user_moderation","view_users","profile_labels"}
    if action=="add" and (not isinstance(permissions,list) or not permissions or any(p not in allowed for p in permissions)):
        raise HTTPException(400,"Недопустимые права модератора")
    with db() as c,c.cursor() as q:
        q.execute("SELECT tg_id FROM users WHERE tg_id=%s",(target,))
        if not q.fetchone(): raise HTTPException(404,"Пользователь ещё не запускал ALASKA GIFTS")
        if action=="remove": q.execute("DELETE FROM staff_roles WHERE tg_id=%s",(target,))
        else:
            q.execute("""INSERT INTO staff_roles(tg_id,permissions,assigned_by) VALUES(%s,%s::jsonb,%s)
                         ON CONFLICT(tg_id) DO UPDATE SET permissions=EXCLUDED.permissions,assigned_by=EXCLUDED.assigned_by,updated_at=NOW()""",
                      (target,json.dumps(permissions),actor))
    return {"ok":True,"action":action,"user_id":target,"permissions":permissions if action=="add" else []}

@app.get("/api/admin/moderators")
def list_moderators(authorization:Optional[str]=Header(None)):
    user=current_user(authorization)
    if int(user["id"]) not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    with db() as c,c.cursor() as q:
        q.execute("""SELECT r.tg_id,u.first_name,u.username,u.alaska_id,r.permissions,r.assigned_by,r.created_at
                     FROM staff_roles r JOIN users u ON u.tg_id=r.tg_id ORDER BY r.created_at DESC""")
        rows=q.fetchall()
    return {"moderators":rows,"available_permissions":["chat_reports","user_moderation","view_users","profile_labels"]}

@app.post("/api/admin/moderators")
def save_moderator(body:dict,authorization:Optional[str]=Header(None)):
    user=current_user(authorization); admin=int(user["id"])
    if admin not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    try: target=int(body.get("user_id") or 0)
    except (TypeError,ValueError): raise HTTPException(400,"Некорректный Telegram ID")
    if target<=0 or target in ADMIN_IDS or target==CREATOR_ID: raise HTTPException(400,"Нельзя назначить модератором администратора")
    allowed={"chat_reports","user_moderation","view_users","profile_labels"}
    permissions=body.get("permissions") or []
    if not isinstance(permissions,list) or any(p not in allowed for p in permissions): raise HTTPException(400,"Недопустимое разрешение")
    with db() as c,c.cursor() as q:
        q.execute("SELECT tg_id FROM users WHERE tg_id=%s",(target,))
        if not q.fetchone(): raise HTTPException(404,"Пользователь не найден")
        if not permissions:
            q.execute("DELETE FROM staff_roles WHERE tg_id=%s",(target,))
            return {"ok":True,"removed":True}
        q.execute("""INSERT INTO staff_roles(tg_id,permissions,assigned_by) VALUES(%s,%s::jsonb,%s)
                     ON CONFLICT(tg_id) DO UPDATE SET permissions=EXCLUDED.permissions,assigned_by=EXCLUDED.assigned_by,updated_at=NOW()""",
                  (target,json.dumps(permissions),admin))
    return {"ok":True,"user_id":target,"permissions":permissions}

@app.delete("/api/admin/moderators/{user_id}")
def remove_moderator(user_id:int,authorization:Optional[str]=Header(None)):
    user=current_user(authorization)
    if int(user["id"]) not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    with db() as c,c.cursor() as q: q.execute("DELETE FROM staff_roles WHERE tg_id=%s",(user_id,))
    return {"ok":True}

@app.get("/api/bootstrap")
def bootstrap(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); me=ensure_user(u); uid=int(u["id"])
    role_permissions=[]
    if uid not in ADMIN_IDS:
        with db() as rc,rc.cursor() as rq:
            rq.execute("SELECT permissions FROM staff_roles WHERE tg_id=%s",(uid,)); role_row=rq.fetchone()
            role_permissions=(role_row or {}).get("permissions") or []
    with db() as c, c.cursor() as q:
        q.execute("SELECT id,name,description,price,emoji,category FROM cases WHERE active=TRUE ORDER BY category,price")
        cases=q.fetchall()
        q.execute("""SELECT t.*, (tc.tg_id IS NOT NULL OR dc.tg_id IS NOT NULL) AS claimed FROM tasks t
          LEFT JOIN task_claims tc ON tc.task_id=t.id AND tc.tg_id=%s AND t.kind<>'daily'
          LEFT JOIN daily_task_claims dc ON dc.task_id=t.id AND dc.tg_id=%s AND dc.claim_date=CURRENT_DATE AND t.kind='daily'
          WHERE t.active=TRUE ORDER BY t.id""",(uid,uid))
        tasks=q.fetchall()
        # Keep sale eligibility for active virtual collectibles. Withdrawal is disabled separately.
        q.execute("""UPDATE inventory i SET withdrawable=TRUE
          FROM gifts g
          WHERE i.gift_id=g.id AND i.tg_id=%s AND i.status='active'
            AND g.name NOT IN ('ALASKA PREMIUM · 3 месяца','ALASKA PREMIUM · 6 месяцев','ALASKA PREMIUM · 12 месяцев')
            AND i.withdrawable=FALSE""",(uid,))
        q.execute("""SELECT i.id,i.gift_id,g.name,g.emoji,g.rarity,g.virtual_value,g.collectible,i.acquired_at,i.withdrawable,
          EXISTS(SELECT 1 FROM gift_withdrawals w WHERE w.inventory_id=i.id AND w.status='pending') AS withdrawal_pending
          FROM inventory i JOIN gifts g ON g.id=i.gift_id WHERE i.tg_id=%s AND i.status='active' AND g.active=TRUE
          AND g.name NOT IN ('ALASKA PREMIUM · 3 месяца','ALASKA PREMIUM · 6 месяцев','ALASKA PREMIUM · 12 месяцев')
          ORDER BY i.acquired_at DESC LIMIT 100""",(uid,))
        inventory=q.fetchall()
        q.execute("SELECT id,name,emoji,rarity,virtual_value FROM gifts WHERE collectible=TRUE AND active=TRUE AND virtual_value>0 ORDER BY virtual_value,name")
        upgrade_gifts=q.fetchall()
        q.execute("""SELECT COUNT(*) AS n FROM inventory i JOIN gifts g ON g.id=i.gift_id
                     WHERE i.tg_id=%s AND i.status='active' AND g.active=TRUE
                     AND g.name NOT IN ('ALASKA PREMIUM · 3 месяца','ALASKA PREMIUM · 6 месяцев','ALASKA PREMIUM · 12 месяцев')""",(uid,)); gift_count=q.fetchone()["n"]
        q.execute("SELECT COUNT(*) AS n FROM case_history WHERE tg_id=%s",(uid,)); opens=q.fetchone()["n"]
        q.execute("SELECT COUNT(*) AS n, COALESCE(SUM(reward),0) AS earned FROM referrals WHERE referrer_id=%s",(uid,))
        referral_stats=q.fetchone()
        q.execute("SELECT progress_count FROM referral_task_progress WHERE tg_id=%s",(uid,))
        referral_task_row=q.fetchone()
        referral_task_progress=referral_task_row["progress_count"] if referral_task_row else 0
        q.execute("SELECT EXISTS(SELECT 1 FROM user_achievements WHERE tg_id=%s AND achievement_key='100_cases') AS unlocked",(uid,))
        achievement_unlocked=q.fetchone()["unlocked"]
        q.execute("SELECT COUNT(*) AS n FROM friendships WHERE user_low=%s OR user_high=%s",(uid,uid)); friend_count=q.fetchone()["n"]
        q.execute("""SELECT COUNT(*) AS n FROM inventory i JOIN gifts g ON g.id=i.gift_id
                     WHERE i.tg_id=%s AND i.status='active' AND g.rarity='epic' AND g.active=TRUE""",(uid,)); epic_count=q.fetchone()["n"]
        q.execute("SELECT total_exp FROM users WHERE tg_id=%s",(uid,)); current_exp=int(q.fetchone()["total_exp"])
        milestones=[("first_case","Первый кейс",opens>=1),("cases_10_exp","10 кейсов",opens>=10),("cases_50_exp","50 кейсов",opens>=50),("cases_500_exp","500 кейсов",opens>=500),("friend_1","Первый друг",friend_count>=1),("friends_10","10 друзей",friend_count>=10),("friends_50","50 друзей",friend_count>=50),("gifts_10","10 подарков",gift_count>=10),("gifts_50","50 подарков",gift_count>=50),("gifts_100","100 подарков",gift_count>=100),("secret_case_1000","Тайна тысячи",opens>=1000),("secret_epic_25","Охотник за эпиком",epic_count>=25),("secret_friends_100","Сеть контактов",friend_count>=100)]
        for akey,atitle,eligible in milestones:
            if eligible:
                q.execute("INSERT INTO user_achievements(tg_id,achievement_key,reward) VALUES(%s,%s,500) ON CONFLICT DO NOTHING RETURNING achievement_key",(uid,akey))
                if q.fetchone():
                    q.execute("UPDATE users SET total_exp=total_exp+500 WHERE tg_id=%s",(uid,))
                    add_app_notice(q,uid,"achievement","Достижение получено: "+atitle,"Начислено 500 EXP.")
        for _ in range(4):
            q.execute("SELECT total_exp FROM users WHERE tg_id=%s",(uid,)); current_exp=int(q.fetchone()["total_exp"])
            current_level=level_from_exp(current_exp)["level"]; unlocked_level=False
            for target in (5,10,25,50):
                if current_level>=target:
                    akey="level_"+str(target)
                    q.execute("INSERT INTO user_achievements(tg_id,achievement_key,reward) VALUES(%s,%s,500) ON CONFLICT DO NOTHING RETURNING achievement_key",(uid,akey))
                    if q.fetchone():
                        q.execute("UPDATE users SET total_exp=total_exp+500 WHERE tg_id=%s",(uid,))
                        add_app_notice(q,uid,"achievement","Достигнут уровень "+str(target),"Награда за достижение: 500 EXP.")
                        unlocked_level=True
            if not unlocked_level: break
        q.execute("SELECT total_exp FROM users WHERE tg_id=%s",(uid,)); final_exp=int(q.fetchone()["total_exp"])
        if level_from_exp(final_exp)["level"] > level_from_exp(me.get("total_exp",0))["level"]:
            add_app_notice(q,uid,"level_up","Новый уровень ALASKA","Поздравляем! Твой уровень теперь "+str(level_from_exp(final_exp)["level"])+".")
        q.execute("SELECT tg_id,username,first_name,balance,cases_opened FROM users WHERE NOT (tg_id = ANY(%s)) ORDER BY balance DESC LIMIT 10",(list(ADMIN_IDS),))
        top=q.fetchall()
    level_data=level_from_exp(me.get("total_exp",0))
    with db() as lc,lc.cursor() as lq:
        lq.execute("SELECT label,color FROM user_labels WHERE tg_id=%s",(uid,))
        own_label=lq.fetchone()
    return {"user":{"id":uid,"name":me["first_name"],"username":me["username"],"balance":me["balance"],
      "alaska_id":me.get("alaska_id"),"total_exp":me.get("total_exp",0),"level":level_data["level"],
      "level_exp":level_data["level_exp"],"next_level_exp":level_data["next_level_exp"],
      "profile_bio":me.get("profile_bio",""),"favorite_gift_id":me.get("favorite_gift_id"),
      "featured_achievements":me.get("featured_achievements",[]),
      "best_gift_value":me["best_gift_value"],"cases_opened":opens,"gift_count":gift_count,
      "referrals_count":referral_stats["n"],"referral_earned":referral_stats["earned"],
      "referral_task_progress":referral_task_progress,"is_admin":uid in ADMIN_IDS,"is_creator":uid==CREATOR_ID and CREATOR_ID!=0,"is_moderator":bool(role_permissions),"staff_permissions":role_permissions,"staff_role":"CREATOR" if uid==CREATOR_ID and CREATOR_ID!=0 else ("ADMIN" if uid in ADMIN_IDS else ("MODERATOR" if role_permissions else None)),"staff_label":(own_label or {}).get("label"),"staff_label_color":(own_label or {}).get("color")},
      "cases":cases,"tasks":tasks,"inventory":inventory,"upgrade_gifts":upgrade_gifts,"rating":top,
      "achievement":{"key":"100_cases","title":"Марафон кейсов","description":"Открой 100 кейсов и получи 500 EXP","reward":500,"target":100,"unlocked":achievement_unlocked}}

@app.get("/api/cases/{case_id}")
def get_case_details(case_id: int, authorization: Optional[str] = Header(None)):
    current_user(authorization)
    with db() as c, c.cursor() as q:
        q.execute("""SELECT id,name,description,price,emoji,category
                     FROM cases WHERE id=%s AND active=TRUE""", (case_id,))
        case = q.fetchone()
        if not case:
            raise HTTPException(404, "Кейс не найден")
        q.execute("""SELECT g.id,g.name,g.emoji,g.rarity,g.virtual_value,
                            cr.weight AS weight,cr.reward_type,cr.reward_amount
                     FROM case_rewards cr
                     LEFT JOIN gifts g ON g.id=cr.gift_id
                     WHERE cr.case_id=%s AND (g.active=TRUE OR cr.reward_type='balance')
                     ORDER BY cr.weight DESC,g.name""", (case_id,))
        rewards = q.fetchall()
        total = sum(int(item["weight"]) for item in rewards)
        for item in rewards:
            item["chance"] = round(int(item["weight"]) * 100 / total, 2) if total else 0
            item.pop("weight", None)
    return {"case": case, "rewards": rewards}


@app.post("/api/cases/{case_id}/open")
def open_case(case_id:int, quantity:int=1, authorization: Optional[str]=Header(None)):
    if quantity < 1 or quantity > 10:
        raise HTTPException(400,"За один раз можно открыть от 1 до 10 кейсов")
    u=current_user(authorization); me=ensure_user(u); uid=int(u["id"])
    with db() as c, c.cursor() as q:
        q.execute("SELECT * FROM cases WHERE id=%s AND active=TRUE FOR UPDATE",(case_id,)); case=q.fetchone()
        if not case: raise HTTPException(404,"Кейс не найден")
        total_price=int(case["price"])*quantity
        q.execute("SELECT balance FROM users WHERE tg_id=%s FOR UPDATE",(uid,)); balance=q.fetchone()["balance"]
        if balance < total_price: raise HTTPException(400,"Недостаточно AC для выбранного количества кейсов")
        q.execute("""SELECT g.id,g.name,g.emoji,g.rarity,g.virtual_value,cr.weight,
                            cr.reward_type,cr.reward_amount
          FROM case_rewards cr LEFT JOIN gifts g ON g.id=cr.gift_id
          WHERE cr.case_id=%s AND (g.active=TRUE OR cr.reward_type='balance')""",(case_id,))
        rewards=q.fetchall()
        if not rewards: raise HTTPException(409,"В кейсе пока нет наград")
        import random
        selected_rewards=random.choices(rewards,weights=[x["weight"] for x in rewards],k=quantity)
        q.execute("UPDATE users SET balance=balance-%s,cases_opened=cases_opened+%s WHERE tg_id=%s",
                  (total_price,quantity,uid))
        q.execute("INSERT INTO weekly_progress(tg_id,week_start,cases_opened) VALUES(%s,date_trunc('week',CURRENT_DATE)::date,%s) ON CONFLICT(tg_id,week_start) DO UPDATE SET cases_opened=weekly_progress.cases_opened+EXCLUDED.cases_opened",
                  (uid,quantity))
        update_mission_progress(q,uid,"cases_opened",quantity)
        q.execute("INSERT INTO ledger(tg_id,amount,reason) VALUES(%s,%s,%s)",
                  (uid,-total_price,f"Открытие кейса {case['name']} ×{quantity}"))
        results=[]
        premium_wins=[]
        for reward in selected_rewards:
            if reward["reward_type"]=="balance":
                amount=int(reward["reward_amount"])
                q.execute("UPDATE users SET balance=balance+%s WHERE tg_id=%s",(amount,uid))
                q.execute("INSERT INTO ledger(tg_id,amount,reason) VALUES(%s,%s,%s)",
                          (uid,amount,"Выигрыш в кейсе "+case["name"]))
                q.execute("INSERT INTO case_history(tg_id,case_id,gift_id,result) VALUES(%s,%s,NULL,'balance')",
                          (uid,case_id))
                results.append({"type":"balance","amount":amount,"name":f"+{amount} AC","emoji":"⭐"})
            else:
                gift=reward
                is_premium_prize = gift["name"] in (
                    "ALASKA PREMIUM · 3 месяца",
                    "ALASKA PREMIUM · 6 месяцев",
                    "ALASKA PREMIUM · 12 месяцев",
                )
                inventory_id = None
                can_withdraw = not is_premium_prize
                if is_premium_prize:
                    # ALASKA PREMIUM is shown only in the opening-result popup.
                    # It is deliberately not inserted into the user's inventory.
                    premium_wins.append(gift["name"])
                else:
                    q.execute("UPDATE users SET best_gift_value=GREATEST(best_gift_value,%s) WHERE tg_id=%s",
                              (gift["virtual_value"],uid))
                    q.execute("INSERT INTO inventory(tg_id,gift_id,withdrawable) VALUES(%s,%s,%s) RETURNING id",
                              (uid,gift["id"],can_withdraw))
                    inventory_id=q.fetchone()["id"]
                    update_mission_progress(q,uid,"gifts_collected",1)
                q.execute("INSERT INTO case_history(tg_id,case_id,gift_id,result) VALUES(%s,%s,%s,'gift')",
                          (uid,case_id,gift["id"]))
                result_item = {**{k:gift[k] for k in ("id","name","emoji","rarity","virtual_value")},
                               "type":"premium_virtual" if is_premium_prize else "gift"}
                if inventory_id is not None:
                    result_item.update({"inventory_id":inventory_id,"withdrawable":can_withdraw})
                results.append(result_item)
        q.execute("SELECT cases_opened,balance FROM users WHERE tg_id=%s",(uid,))
        user_state=q.fetchone()
        new_balance=user_state["balance"]
        achievement=None
        if user_state["cases_opened"] >= 100:
            q.execute("""INSERT INTO user_achievements(tg_id,achievement_key,reward)
                         VALUES(%s,'100_cases',500) ON CONFLICT DO NOTHING RETURNING achievement_key""",(uid,))
            if q.fetchone():
                q.execute("UPDATE users SET total_exp=total_exp+500 WHERE tg_id=%s",(uid,))
                add_app_notice(q,uid,"achievement","Достижение получено: Марафон кейсов","Начислено 500 EXP.")
                achievement={"key":"100_cases","title":"Марафон кейсов","reward":500}
        for item in results:
            item["balance"]=new_balance
        response={"ok":True,"gifts":results,"balance":new_balance,"achievement":achievement,"opened":quantity}
        if quantity==1:
            response["gift"]=results[0]
    for premium_name in premium_wins:
        notify_admins_about_virtual_premium_win(uid, u.get("username"), u.get("first_name", ""), case["name"], premium_name)
    return response

@app.post("/api/referrals/claim-bear")
def claim_referral_bear(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); ensure_user(u); uid=int(u["id"])
    with db() as c, c.cursor() as q:
        q.execute("SELECT progress_count FROM referral_task_progress WHERE tg_id=%s FOR UPDATE",(uid,))
        row=q.fetchone()
        progress=int(row["progress_count"]) if row else 0
        if progress < 10:
            raise HTTPException(400, f"Нужно пригласить ещё {10-progress} пользователей по своей ссылке")
        q.execute("SELECT id FROM gifts WHERE name='Мишка' AND active=TRUE ORDER BY id LIMIT 1")
        bear=q.fetchone()
        if not bear:
            raise HTTPException(503,"Подарок «Мишка» временно недоступен")
        q.execute("""UPDATE referral_task_progress SET progress_count=progress_count-10,updated_at=NOW()
                     WHERE tg_id=%s AND progress_count>=10 RETURNING progress_count""",(uid,))
        updated=q.fetchone()
        if not updated:
            raise HTTPException(409,"Награда уже была получена. Обнови приложение.")
        q.execute("INSERT INTO inventory(tg_id,gift_id,withdrawable) VALUES(%s,%s,FALSE) RETURNING id",
                  (uid,bear["id"]))
        inventory_id=q.fetchone()["id"]
    return {"ok":True,"reward":"Мишка","emoji":"🧸","inventory_id":inventory_id,
            "progress":updated["progress_count"],"message":"Мишка добавлен в твой инвентарь!"}


@app.post("/api/tasks/{task_id}/claim")
def claim_task(task_id:int, authorization: Optional[str]=Header(None)):
    u=current_user(authorization); ensure_user(u); uid=int(u["id"])
    with db() as c, c.cursor() as q:
        q.execute("SELECT * FROM tasks WHERE id=%s AND active=TRUE",(task_id,)); task=q.fetchone()
        if not task: raise HTTPException(404,"Задание не найдено")
        if task["kind"]=="channel":
            if not task["channel"]: raise HTTPException(400,"Канал ещё не настроен администратором")
            try:
                import urllib.request
                url=f"https://api.telegram.org/bot{BOT_TOKEN}/getChatMember?chat_id={urllib.parse.quote(task['channel'])}&user_id={uid}"
                result=json.loads(urllib.request.urlopen(url,timeout=8).read())
                if not result.get("ok") or result["result"]["status"] not in ("member","administrator","creator"):
                    raise HTTPException(400,"Сначала подпишись на канал")
            except HTTPException: raise
            except Exception: raise HTTPException(400,"Не удалось проверить подписку. Попробуй позже")
        if task["kind"]=="daily":
            q.execute("INSERT INTO daily_task_claims(tg_id,task_id) VALUES(%s,%s) ON CONFLICT DO NOTHING RETURNING task_id",(uid,task_id))
        else:
            q.execute("INSERT INTO task_claims(tg_id,task_id) VALUES(%s,%s) ON CONFLICT DO NOTHING RETURNING task_id",(uid,task_id))
        if not q.fetchone(): raise HTTPException(409,"Задание уже получено сегодня" if task["kind"]=="daily" else "Задание уже получено")
        q.execute("UPDATE users SET balance=balance+%s WHERE tg_id=%s",(task["reward"],uid))
        q.execute("INSERT INTO ledger(tg_id,amount,reason) VALUES(%s,%s,%s)",(uid,task["reward"],"Задание: "+task["title"]))
        q.execute("SELECT balance FROM users WHERE tg_id=%s",(uid,)); balance=q.fetchone()["balance"]
    return {"ok":True,"reward":task["reward"],"balance":balance}

@app.post("/api/inventory/{inventory_id}/upgrade")
def upgrade_inventory_gift(inventory_id:int, body:dict, authorization:Optional[str]=Header(None)):
    u=current_user(authorization); ensure_user(u); uid=int(u["id"])
    try:
        target_gift_id=int(body.get("target_gift_id",0))
    except (TypeError,ValueError):
        raise HTTPException(400,"Некорректный целевой подарок")
    if target_gift_id<=0:
        raise HTTPException(400,"Выбери подарок для апгрейда")
    with db() as c,c.cursor() as q:
        q.execute("SELECT value FROM app_settings WHERE key='upgrader_enabled' FOR SHARE")
        setting = q.fetchone()
        if setting and setting["value"].lower() != "true":
            raise HTTPException(503, "Апгрейдер временно закрыт администратором. Попробуй позже.")
        q.execute("""SELECT i.id,i.gift_id,i.withdrawable,g.name,g.emoji,g.virtual_value,g.collectible
                     FROM inventory i JOIN gifts g ON g.id=i.gift_id
                     WHERE i.id=%s AND i.tg_id=%s AND i.status='active' AND g.active=TRUE
                     FOR UPDATE OF i""",(inventory_id,uid))
        source=q.fetchone()
        if not source: raise HTTPException(404,"Исходный подарок не найден в инвентаре")
        if source["withdrawable"] or not source["collectible"]:
            raise HTTPException(400,"В апгрейде участвуют только виртуальные коллекционные предметы")
        q.execute("SELECT 1 FROM gift_withdrawals WHERE inventory_id=%s AND status='pending'",(inventory_id,))
        if q.fetchone(): raise HTTPException(409,"Подарок заблокирован ожидающей заявкой")
        q.execute("""SELECT id,name,emoji,virtual_value,collectible FROM gifts
                     WHERE id=%s AND active=TRUE FOR SHARE""",(target_gift_id,))
        target=q.fetchone()
        if not target or not target["collectible"] or int(target["virtual_value"])<=0:
            raise HTTPException(400,"Целевой подарок недоступен для апгрейда")
        if int(target["id"])==int(source["gift_id"]):
            raise HTTPException(400,"Нельзя улучшить подарок на такой же")
        source_value=max(0,int(source["virtual_value"]))
        target_value=int(target["virtual_value"])
        if source_value<=0:
            raise HTTPException(400,"У исходного подарка не задана стоимость")
        # Базовый шанс рассчитывается по соотношению стоимостей (потолок 75%).
        base_chance_bp=min(7500,(source_value*10000)//target_value)
        # Фактический шанс вдвое ниже базового.
        chance_bp=base_chance_bp//2
        success=secrets.randbelow(10000)<chance_bp
        q.execute("""INSERT INTO gift_upgrade_history
                     (tg_id,source_inventory_id,source_gift_id,target_gift_id,source_value,target_value,chance_basis_points,success)
                     VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
                  (uid,inventory_id,source["gift_id"],target["id"],source_value,target_value,chance_bp,success))
        if success:
            q.execute("UPDATE inventory SET status='upgraded' WHERE id=%s",(inventory_id,))
            q.execute("""INSERT INTO inventory(tg_id,gift_id,withdrawable)
                         VALUES(%s,%s,FALSE) RETURNING id""",(uid,target["id"]))
            new_inventory_id=q.fetchone()["id"]
        else:
            q.execute("UPDATE inventory SET status='burned' WHERE id=%s",(inventory_id,))
            new_inventory_id=None
        update_mission_progress(q,uid,"upgrade_attempts",1)
        q.execute("SELECT balance FROM users WHERE tg_id=%s",(uid,))
        balance=q.fetchone()["balance"]
    return {"ok":True,"success":success,"base_chance":round(base_chance_bp/100,2),
            "chance":round(chance_bp/100,2),
            "source_name":source["name"],"source_emoji":source["emoji"],
            "target_name":target["name"],"target_emoji":target["emoji"],
            "target_value":target_value,"inventory_id":new_inventory_id,"balance":balance,
            "message":"Апгрейд успешен!" if success else "Неудача. Исходный подарок сгорел."}


@app.post("/api/inventory/sell-selected")
def sell_selected_inventory_gifts(body: dict, authorization: Optional[str] = Header(None)):
    u = current_user(authorization); ensure_user(u); uid = int(u["id"])
    raw_ids = body.get("inventory_ids", [])
    if not isinstance(raw_ids, list) or not raw_ids or len(raw_ids) > 100:
        raise HTTPException(400, "Выбери от 1 до 100 предметов")
    try:
        ids = sorted(set(int(x) for x in raw_ids))
    except (TypeError, ValueError):
        raise HTTPException(400, "Некорректный список предметов")
    if len(ids) != len(raw_ids) or any(x <= 0 for x in ids):
        raise HTTPException(400, "В списке есть повторяющиеся или некорректные предметы")
    with db() as c, c.cursor() as q:
        q.execute("""SELECT i.id,g.name,g.virtual_value,i.withdrawable,
          EXISTS(SELECT 1 FROM gift_withdrawals w WHERE w.inventory_id=i.id AND w.status='pending') AS withdrawal_pending
          FROM inventory i JOIN gifts g ON g.id=i.gift_id
          WHERE i.id = ANY(%s) AND i.tg_id=%s AND i.status='active' AND g.active=TRUE
          FOR UPDATE OF i""", (ids, uid))
        items = q.fetchall()
        if len(items) != len(ids):
            raise HTTPException(409, "Некоторые предметы уже недоступны. Обнови инвентарь.")
        if any(not item["withdrawable"] for item in items):
            raise HTTPException(400, "Некоторые выбранные предметы нельзя продавать")
        if any(item["withdrawal_pending"] for item in items):
            raise HTTPException(409, "Среди выбранных предметов есть предмет с ожидающей заявкой")
        total = sum(max(0, int(item["virtual_value"])) for item in items)
        if total <= 0:
            raise HTTPException(400, "У выбранных предметов нет стоимости для продажи")
        q.execute("UPDATE inventory SET status='sold',sold_at=NOW() WHERE id = ANY(%s) AND tg_id=%s AND status='active'", (ids, uid))
        q.execute("UPDATE users SET balance=balance+%s WHERE tg_id=%s", (total, uid))
        q.execute("INSERT INTO ledger(tg_id,amount,reason) VALUES(%s,%s,%s)",
                  (uid, total, "Продажа нескольких виртуальных подарков (" + str(len(items)) + " шт.)"))
        q.execute("SELECT balance FROM users WHERE tg_id=%s", (uid,))
        balance = q.fetchone()["balance"]
    return {"ok": True, "sold_count": len(items), "sold_for": total, "balance": balance}


@app.post("/api/inventory/{inventory_id}/sell")
def sell_inventory_gift(inventory_id:int, authorization:Optional[str]=Header(None)):
    u=current_user(authorization); ensure_user(u); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        q.execute("""SELECT i.id,g.name,g.virtual_value,i.withdrawable FROM inventory i JOIN gifts g ON g.id=i.gift_id
          WHERE i.id=%s AND i.tg_id=%s AND i.status='active' AND g.active=TRUE FOR UPDATE OF i""",(inventory_id,uid))
        item=q.fetchone()
        if not item: raise HTTPException(404,"Подарок не найден в инвентаре")
        if not item["withdrawable"]:
            raise HTTPException(400,"Этот виртуальный предмет нельзя продавать")
        q.execute("SELECT 1 FROM gift_withdrawals WHERE inventory_id=%s AND status='pending'",(inventory_id,))
        if q.fetchone(): raise HTTPException(409,"Подарок заблокирован: заявка на вывод рассматривается")
        amount=int(item["virtual_value"])
        q.execute("UPDATE users SET balance=balance+%s WHERE tg_id=%s",(amount,uid))
        q.execute("INSERT INTO ledger(tg_id,amount,reason) VALUES(%s,%s,%s)",(uid,amount,"Продажа подарка: "+item["name"]))
        q.execute("UPDATE inventory SET status='sold',sold_at=NOW() WHERE id=%s",(inventory_id,))
        q.execute("SELECT balance FROM users WHERE tg_id=%s",(uid,)); balance=q.fetchone()["balance"]
    return {"ok":True,"sold_for":amount,"balance":balance}

@app.post("/api/inventory/{inventory_id}/withdraw")
def request_gift_withdrawal(inventory_id:int, authorization:Optional[str]=Header(None)):
    user=current_user(authorization); ensure_user(user); uid=int(user["id"])
    with db() as c,c.cursor() as q:
        q.execute("""SELECT i.id,i.withdrawable,g.id AS gift_id,g.name
                     FROM inventory i JOIN gifts g ON g.id=i.gift_id
                     WHERE i.id=%s AND i.tg_id=%s AND i.status='active' AND g.active=TRUE
                     FOR UPDATE OF i""",(inventory_id,uid))
        item=q.fetchone()
        if not item: raise HTTPException(404,"Подарок не найден в инвентаре")
        if not item["withdrawable"]: raise HTTPException(400,"Для этого виртуального предмета заявка недоступна")
        q.execute("SELECT id FROM gift_withdrawals WHERE inventory_id=%s AND status='pending'",(inventory_id,))
        if q.fetchone(): raise HTTPException(409,"Заявка на этот подарок уже рассматривается")
        q.execute("""INSERT INTO gift_withdrawals(inventory_id,tg_id,gift_id,status)
                     VALUES(%s,%s,%s,'pending') RETURNING id""",(inventory_id,uid,item["gift_id"]))
        request_id=int(q.fetchone()["id"])
        add_app_notice(q,uid,"withdrawal","Демо-заявка отправлена",
                       "Администратор получил запрос на рассмотрение. Фактической передачи подарка не происходит.")
    notify_admins_about_withdrawal(request_id,uid,user.get("username"),user.get("first_name"),item["name"])
    return {"ok":True,"request_id":request_id,"status":"pending","demo":True}

def process_demo_withdrawal(request_id:int, decision:str, admin_id:int):
    if decision not in ("completed","rejected"): raise HTTPException(400,"Некорректное решение")
    with db() as c,c.cursor() as q:
        q.execute("""SELECT w.id,w.tg_id,g.name FROM gift_withdrawals w
                     JOIN gifts g ON g.id=w.gift_id WHERE w.id=%s FOR UPDATE OF w""",(request_id,))
        row=q.fetchone()
        if not row: raise HTTPException(404,"Заявка не найдена")
        if row["status"]!="pending": raise HTTPException(409,"Заявка уже обработана")
        q.execute("""UPDATE gift_withdrawals SET status=%s,processed_at=NOW(),processed_by=%s
                     WHERE id=%s AND status='pending'""",(decision,admin_id,request_id))
        title="Демо-заявка одобрена" if decision=="completed" else "Демо-заявка отклонена"
        body=("Администратор одобрил заявку на «"+row["name"]+"». Это только демонстрация — подарок не отправлялся."
              if decision=="completed" else
              "Администратор отклонил заявку на «"+row["name"]+"». Подарок остался в инвентаре.")
        add_app_notice(q,int(row["tg_id"]),"withdrawal",title,body)
        user_id=int(row["tg_id"])
        gift_name=row["name"]
    # Inform the player in Telegram as well; no gift transfer is performed.
    if BOT_TOKEN:
        try:
            text_msg=("✅ Ваша демо-заявка №"+str(request_id)+" на «"+gift_name+"» одобрена. Подарок не отправлялся."
                      if decision=="completed" else
                      "❌ Ваша демо-заявка №"+str(request_id)+" на «"+gift_name+"» отклонена. Подарок остался в инвентаре.")
            payload=urllib.parse.urlencode({"chat_id":str(user_id),"text":text_msg}).encode("utf-8")
            req=urllib.request.Request("https://api.telegram.org/bot"+BOT_TOKEN+"/sendMessage",data=payload,method="POST")
            with urllib.request.urlopen(req,timeout=8) as response:
                json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            print("Demo withdrawal decision notification failed:",exc)
    return {"ok":True,"status":decision,"demo":True}

@app.get("/api/admin/withdrawals")
def admin_withdrawals(authorization:Optional[str]=Header(None)):
    user=current_user(authorization)
    if int(user["id"]) not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    with db() as c,c.cursor() as q:
        q.execute("""SELECT w.id,w.inventory_id,w.tg_id,w.status,w.requested_at,
                            u.username,u.first_name,g.name AS gift_name,g.emoji
                     FROM gift_withdrawals w JOIN users u ON u.tg_id=w.tg_id
                     JOIN gifts g ON g.id=w.gift_id ORDER BY w.requested_at DESC LIMIT 100""")
        return {"requests":q.fetchall(),"demo":True}

@app.post("/api/admin/withdrawals/{request_id}/complete")
def complete_gift_withdrawal(request_id:int, authorization:Optional[str]=Header(None)):
    user=current_user(authorization); admin_id=int(user["id"])
    if admin_id not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    return process_demo_withdrawal(request_id,"completed",admin_id)

@app.post("/api/admin/withdrawals/{request_id}/reject")
def reject_gift_withdrawal(request_id:int, authorization:Optional[str]=Header(None)):
    user=current_user(authorization); admin_id=int(user["id"])
    if admin_id not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    return process_demo_withdrawal(request_id,"rejected",admin_id)

class BotWithdrawalAction(BaseModel):
    admin_id: int


def verify_bot_admin(admin_id: int, x_bot_token: Optional[str]):
    if not BOT_TOKEN or not x_bot_token or not hmac.compare_digest(x_bot_token, BOT_TOKEN):
        raise HTTPException(403, "Forbidden")
    if admin_id not in ADMIN_IDS:
        raise HTTPException(403, "Admin access denied")
@app.get("/api/bot/user-status/{user_id}")
def bot_user_status(user_id:int, x_bot_token:Optional[str]=Header(None)):
    if not BOT_TOKEN or not x_bot_token or not hmac.compare_digest(x_bot_token,BOT_TOKEN):
        raise HTTPException(403,"Forbidden")
    with db() as c,c.cursor() as q:
        q.execute("SELECT is_blocked,blocked_reason FROM users WHERE tg_id=%s",(user_id,))
        row=q.fetchone()
    return {"blocked":bool(row and row["is_blocked"]),"reason":(row or {}).get("blocked_reason","")}



@app.post("/api/bot/withdrawals/{request_id}/complete")
def bot_complete_withdrawal(request_id: int, body: BotWithdrawalAction, x_bot_token: Optional[str]=Header(None)):
    verify_bot_admin(body.admin_id,x_bot_token)
    return process_demo_withdrawal(request_id,"completed",body.admin_id)

@app.post("/api/bot/withdrawals/{request_id}/reject")
def bot_reject_withdrawal(request_id: int, body: BotWithdrawalAction, x_bot_token: Optional[str]=Header(None)):
    verify_bot_admin(body.admin_id,x_bot_token)
    return process_demo_withdrawal(request_id,"rejected",body.admin_id)

class PromoCreate(BaseModel):
    code:str=Field(min_length=3,max_length=32)
    reward:int=Field(gt=0,le=1000000)
    max_uses:int=Field(gt=0,le=1000000)

class PromoRedeem(BaseModel):
    code:str=Field(min_length=3,max_length=32)

@app.post("/api/promos/redeem")
def redeem_promo(body:PromoRedeem, authorization:Optional[str]=Header(None)):
    u=current_user(authorization); me=ensure_user(u); uid=int(u["id"])
    code=body.code.strip().upper()
    if not re.fullmatch(r"[A-Z0-9_-]{3,32}",code):
        raise HTTPException(400,"Промокод может содержать только латинские буквы, цифры, дефис и подчёркивание")
    with db() as c,c.cursor() as q:
        q.execute("SELECT id,code,reward,max_uses,used_count,active FROM promo_codes WHERE code=%s FOR UPDATE",(code,))
        promo=q.fetchone()
        if not promo or not promo["active"]:
            raise HTTPException(404,"Промокод не найден или отключён")
        if promo["used_count"]>=promo["max_uses"]:
            raise HTTPException(409,"Лимит использований этого промокода исчерпан")
        q.execute("SELECT 1 FROM promo_redemptions WHERE promo_id=%s AND tg_id=%s",(promo["id"],uid))
        if q.fetchone():
            raise HTTPException(409,"Ты уже использовал этот промокод")
        q.execute("UPDATE promo_codes SET used_count=used_count+1 WHERE id=%s",(promo["id"],))
        q.execute("INSERT INTO promo_redemptions(promo_id,tg_id) VALUES(%s,%s)",(promo["id"],uid))
        q.execute("UPDATE users SET balance=balance+%s WHERE tg_id=%s",(promo["reward"],uid))
        q.execute("INSERT INTO ledger(tg_id,amount,reason) VALUES(%s,%s,%s)",
                  (uid,promo["reward"],"Промокод "+promo["code"]))
        q.execute("SELECT balance FROM users WHERE tg_id=%s",(uid,))
        balance=q.fetchone()["balance"]
    return {"ok":True,"reward":promo["reward"],"balance":balance,"message":f"Промокод активирован! Начислено {promo['reward']} AC"}


class CaseRewardInput(BaseModel):
    gift_id: int = Field(gt=0)
    chance: int = Field(gt=0, le=100)


class CaseBuilderInput(BaseModel):
    name: str = Field(min_length=2, max_length=60)
    description: str = Field(default="", max_length=240)
    price: int = Field(ge=0, le=1000000000)
    emoji: str = Field(default="🎁", min_length=1, max_length=8)
    rewards: list[CaseRewardInput] = Field(min_length=1, max_length=50)


def validate_case_rewards(q, rewards):
    total = sum(item.chance for item in rewards)
    if total != 100:
        raise HTTPException(400, "Сумма шансов всех подарков должна быть ровно 100%")
    gift_ids = [item.gift_id for item in rewards]
    if len(set(gift_ids)) != len(gift_ids):
        raise HTTPException(400, "Один подарок нельзя добавить в кейс дважды")
    q.execute("SELECT id FROM gifts WHERE id = ANY(%s) AND active=TRUE", (gift_ids,))
    found = {row["id"] for row in q.fetchall()}
    if found != set(gift_ids):
        raise HTTPException(400, "Один или несколько подарков не найдены")


@app.get("/api/admin/case-builder")
def admin_case_builder(authorization: Optional[str] = Header(None)):
    u = current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS:
        raise HTTPException(403, "Доступ запрещён")
    with db() as c, c.cursor() as q:
        q.execute("SELECT id,name,emoji,rarity,virtual_value,collectible FROM gifts WHERE active=TRUE ORDER BY collectible DESC,name")
        gifts = q.fetchall()
        q.execute("""SELECT id,name,description,price,emoji,active FROM cases
                     WHERE category='custom_virtual' ORDER BY id DESC""")
        cases = q.fetchall()
        for case in cases:
            q.execute("""SELECT g.id AS gift_id,g.name,g.emoji,cr.weight AS chance
                         FROM case_rewards cr JOIN gifts g ON g.id=cr.gift_id
                         WHERE cr.case_id=%s ORDER BY g.name""", (case["id"],))
            case["rewards"] = q.fetchall()
    return {"gifts": gifts, "cases": cases}


@app.post("/api/admin/cases")
def create_admin_case(body: CaseBuilderInput, authorization: Optional[str] = Header(None)):
    u = current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS:
        raise HTTPException(403, "Доступ запрещён")
    with db() as c, c.cursor() as q:
        validate_case_rewards(q, body.rewards)
        q.execute("""INSERT INTO cases(name,description,price,emoji,active,category)
                     VALUES(%s,%s,%s,%s,TRUE,'custom_virtual') RETURNING id""",
                  (body.name.strip(), body.description.strip(), body.price, body.emoji))
        case_id = q.fetchone()["id"]
        for reward in body.rewards:
            q.execute("""INSERT INTO case_rewards(case_id,gift_id,weight,reward_type,reward_amount)
                         VALUES(%s,%s,%s,'gift',0)""",
                      (case_id, reward.gift_id, reward.chance))
    return {"ok": True, "id": case_id}


@app.patch("/api/admin/cases/{case_id}")
def update_admin_case(case_id: int, body: CaseBuilderInput,
                      authorization: Optional[str] = Header(None)):
    u = current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS:
        raise HTTPException(403, "Доступ запрещён")
    with db() as c, c.cursor() as q:
        q.execute("SELECT id FROM cases WHERE id=%s AND category='custom_virtual' FOR UPDATE", (case_id,))
        if not q.fetchone():
            raise HTTPException(404, "Авторский кейс не найден")
        validate_case_rewards(q, body.rewards)
        q.execute("""UPDATE cases SET name=%s,description=%s,price=%s,emoji=%s
                     WHERE id=%s AND category='custom_virtual'""",
                  (body.name.strip(), body.description.strip(), body.price, body.emoji, case_id))
        q.execute("DELETE FROM case_rewards WHERE case_id=%s", (case_id,))
        for reward in body.rewards:
            q.execute("""INSERT INTO case_rewards(case_id,gift_id,weight,reward_type,reward_amount)
                         VALUES(%s,%s,%s,'gift',0)""",
                      (case_id, reward.gift_id, reward.chance))
    return {"ok": True, "id": case_id}


@app.delete("/api/admin/cases/{case_id}")
def delete_admin_case(case_id: int, authorization: Optional[str] = Header(None)):
    u = current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS:
        raise HTTPException(403, "Доступ запрещён")
    with db() as c, c.cursor() as q:
        q.execute("""UPDATE cases SET active=FALSE
                     WHERE id=%s AND category='custom_virtual' RETURNING id""", (case_id,))
        if not q.fetchone():
            raise HTTPException(404, "Авторский кейс не найден")
    return {"ok": True}


@app.post("/api/admin/cases/{case_id}/activate")
def activate_admin_case(case_id: int, authorization: Optional[str] = Header(None)):
    u = current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS:
        raise HTTPException(403, "Доступ запрещён")
    with db() as c, c.cursor() as q:
        q.execute("""UPDATE cases SET active=TRUE
                     WHERE id=%s AND category='custom_virtual' RETURNING id""", (case_id,))
        if not q.fetchone():
            raise HTTPException(404, "Авторский кейс не найден")
    return {"ok": True}


class CollectiblePriceUpdate(BaseModel):
    virtual_value: int = Field(ge=0, le=1000000000)

@app.get("/api/admin/collectible-gifts")
def admin_collectible_gifts(authorization:Optional[str]=Header(None)):
    u=current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    with db() as c,c.cursor() as q:
        q.execute("""SELECT id,name,emoji,virtual_value FROM gifts
                     WHERE collectible=TRUE AND active=TRUE ORDER BY name""")
        return {"gifts":q.fetchall()}

@app.patch("/api/admin/collectible-gifts/{gift_id}")
def update_collectible_price(gift_id:int, body:CollectiblePriceUpdate,
                             authorization:Optional[str]=Header(None)):
    u=current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    with db() as c,c.cursor() as q:
        q.execute("""UPDATE gifts SET virtual_value=%s
                     WHERE id=%s AND collectible=TRUE AND active=TRUE
                     RETURNING id,name,emoji,virtual_value""",(body.virtual_value,gift_id))
        gift=q.fetchone()
        if not gift: raise HTTPException(404,"Коллекционный подарок не найден")
        return {"ok":True,"gift":gift}

@app.post("/api/admin/promos")
def create_promo(body:PromoCreate, authorization:Optional[str]=Header(None)):
    u=current_user(authorization); admin=int(u["id"])
    if admin not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    code=body.code.strip().upper()
    if not re.fullmatch(r"[A-Z0-9_-]{3,32}",code):
        raise HTTPException(400,"Код: только латинские буквы, цифры, дефис и подчёркивание")
    with db() as c,c.cursor() as q:
        q.execute("""INSERT INTO promo_codes(code,reward,max_uses,created_by)
                     VALUES(%s,%s,%s,%s) ON CONFLICT(code) DO NOTHING RETURNING id""",
                  (code,body.reward,body.max_uses,admin))
        created=q.fetchone()
        if not created: raise HTTPException(409,"Такой промокод уже существует")
    return {"ok":True,"id":created["id"],"code":code,"reward":body.reward,"max_uses":body.max_uses,"used_count":0}

@app.get("/api/admin/promos")
def list_promos(authorization:Optional[str]=Header(None)):
    u=current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    with db() as c,c.cursor() as q:
        q.execute("""SELECT id,code,reward,max_uses,used_count,active,created_at
                     FROM promo_codes ORDER BY created_at DESC LIMIT 200""")
        return {"promos":q.fetchall()}

class BalanceChange(BaseModel):
    user_id:int
    amount:int=Field(ne=0,ge=-1000000,le=1000000)
    reason:str=Field(default="Начисление администратора",max_length=120)

@app.post("/api/admin/balance")
def admin_balance(body:BalanceChange, authorization:Optional[str]=Header(None)):
    u=current_user(authorization); admin=int(u["id"])
    if not CREATOR_ID or admin != CREATOR_ID: raise HTTPException(403,"Только создатель может изменять баланс")
    with db() as c,c.cursor() as q:
        q.execute("SELECT balance FROM users WHERE tg_id=%s FOR UPDATE",(body.user_id,)); row=q.fetchone()
        if not row: raise HTTPException(404,"Пользователь не найден")
        if row["balance"]+body.amount < 0: raise HTTPException(400,"Баланс не может быть отрицательным")
        q.execute("UPDATE users SET balance=balance+%s WHERE tg_id=%s",(body.amount,body.user_id))
        q.execute("INSERT INTO ledger(tg_id,amount,reason) VALUES(%s,%s,%s)",(body.user_id,body.amount,body.reason))
    return {"ok":True}

@app.get("/api/admin/users")
def admin_users(authorization:Optional[str]=Header(None)):
    u=current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    with db() as c,c.cursor() as q:
        q.execute("SELECT tg_id,username,first_name,balance,cases_opened,created_at,is_blocked,blocked_reason FROM users ORDER BY created_at DESC LIMIT 200")
        return {"users":q.fetchall()}
class AdminGiftGrant(BaseModel):
    gift_id: int = Field(gt=0)

class AdminBlockInput(BaseModel):
    blocked: bool
    reason: str = Field(default="", max_length=200)

@app.get("/api/admin/users/{user_id}/inventory")
def admin_user_inventory(user_id:int, authorization:Optional[str]=Header(None)):
    u=current_user(authorization); admin=int(u["id"])
    if admin not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    with db() as c,c.cursor() as q:
        q.execute("SELECT tg_id,username,first_name,balance,is_blocked,blocked_reason FROM users WHERE tg_id=%s",(user_id,))
        user=q.fetchone()
        if not user: raise HTTPException(404,"Пользователь не найден")
        q.execute("""SELECT i.id,i.gift_id,g.name,g.emoji,g.rarity,g.virtual_value,g.collectible,
                            i.withdrawable,i.acquired_at,
                            EXISTS(SELECT 1 FROM gift_withdrawals w WHERE w.inventory_id=i.id AND w.status='pending') AS withdrawal_pending
                     FROM inventory i JOIN gifts g ON g.id=i.gift_id
                     WHERE i.tg_id=%s AND i.status='active' AND g.active=TRUE
                       AND g.name NOT IN ('ALASKA PREMIUM · 3 месяца','ALASKA PREMIUM · 6 месяцев','ALASKA PREMIUM · 12 месяцев')
                     ORDER BY i.acquired_at DESC""",(user_id,))
        items=q.fetchall()
        q.execute("SELECT id,name,emoji,virtual_value FROM gifts WHERE active=TRUE AND collectible=TRUE ORDER BY name")
        catalog=q.fetchall()
    return {"user":user,"inventory":items,"gift_catalog":catalog}

@app.post("/api/admin/users/{user_id}/inventory")
def admin_grant_inventory(user_id:int, body:AdminGiftGrant, authorization:Optional[str]=Header(None)):
    u=current_user(authorization); admin=int(u["id"])
    if admin not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    with db() as c,c.cursor() as q:
        q.execute("SELECT tg_id FROM users WHERE tg_id=%s FOR UPDATE",(user_id,))
        if not q.fetchone(): raise HTTPException(404,"Пользователь не найден")
        q.execute("SELECT id,name,emoji,collectible FROM gifts WHERE id=%s AND active=TRUE AND collectible=TRUE",(body.gift_id,))
        gift=q.fetchone()
        if not gift: raise HTTPException(404,"Виртуальный коллекционный подарок не найден")
        q.execute("INSERT INTO inventory(tg_id,gift_id,withdrawable) VALUES(%s,%s,FALSE) RETURNING id",(user_id,body.gift_id))
        inventory_id=q.fetchone()["id"]
        q.execute("INSERT INTO admin_inventory_actions(admin_tg_id,user_tg_id,inventory_id,gift_id,action) VALUES(%s,%s,%s,%s,'grant')",(admin,user_id,inventory_id,body.gift_id))
    return {"ok":True,"inventory_id":inventory_id,"gift":gift}

@app.delete("/api/admin/users/{user_id}/inventory/{inventory_id}")
def admin_remove_inventory(user_id:int, inventory_id:int, authorization:Optional[str]=Header(None)):
    u=current_user(authorization); admin=int(u["id"])
    if admin not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    with db() as c,c.cursor() as q:
        q.execute("""SELECT i.gift_id,i.withdrawable,g.name
                     FROM inventory i JOIN gifts g ON g.id=i.gift_id
                     WHERE i.id=%s AND i.tg_id=%s AND i.status='active' AND g.active=TRUE
                     FOR UPDATE OF i""",(inventory_id,user_id))
        item=q.fetchone()
        if not item: raise HTTPException(404,"Активный предмет пользователя не найден")
        if item["withdrawable"]: raise HTTPException(400,"Можно забирать только виртуальные коллекционные предметы")
        q.execute("SELECT 1 FROM gift_withdrawals WHERE inventory_id=%s AND status='pending'",(inventory_id,))
        if q.fetchone(): raise HTTPException(409,"По этому предмету есть незавершённая заявка")
        q.execute("UPDATE inventory SET status='admin_removed' WHERE id=%s",(inventory_id,))
        q.execute("INSERT INTO admin_inventory_actions(admin_tg_id,user_tg_id,inventory_id,gift_id,action) VALUES(%s,%s,%s,%s,'remove')",(admin,user_id,inventory_id,item["gift_id"]))
    return {"ok":True,"removed":item["name"]}

@app.put("/api/moderation/users/{user_id}/label")
def set_moderation_label(user_id:int,body:dict,authorization:Optional[str]=Header(None)):
    actor=current_user(authorization)
    if not staff_has_permission(actor,"profile_labels"):
        raise HTTPException(403,"Недостаточно прав для назначения приписок")
    if user_id in ADMIN_IDS or user_id==CREATOR_ID:
        raise HTTPException(400,"Нельзя менять приписки создателя или администратора")
    label=str(body.get("label") or "").strip().upper()
    color=str(body.get("color") or "").strip().lower()
    allowed_colors={"#ff6262","#ff9f43","#f5d547","#42d392","#43b9ff","#a879ff","#ff78bd","#b7bdc8"}
    if not label:
        with db() as c,c.cursor() as q: q.execute("DELETE FROM user_labels WHERE tg_id=%s",(user_id,))
        return {"ok":True,"removed":True}
    if len(label)>24 or not re.fullmatch(r"[A-ZА-Я0-9 _-]+",label):
        raise HTTPException(400,"Приписка: до 24 символов, только буквы, цифры, пробел, дефис или _")
    if color not in allowed_colors: raise HTTPException(400,"Выбери цвет из палитры")
    with db() as c,c.cursor() as q:
        q.execute("SELECT tg_id FROM users WHERE tg_id=%s",(user_id,))
        if not q.fetchone(): raise HTTPException(404,"Пользователь не найден")
        q.execute("""INSERT INTO user_labels(tg_id,label,color,assigned_by) VALUES(%s,%s,%s,%s)
                     ON CONFLICT(tg_id) DO UPDATE SET label=EXCLUDED.label,color=EXCLUDED.color,
                     assigned_by=EXCLUDED.assigned_by,updated_at=NOW()""",(user_id,label,color,int(actor["id"])))
    return {"ok":True,"label":label,"color":color}

@app.get("/api/moderation/users")
def moderation_users(authorization:Optional[str]=Header(None)):
    user=current_user(authorization)
    if not (staff_has_permission(user,"view_users") or staff_has_permission(user,"user_moderation") or staff_has_permission(user,"profile_labels")):
        raise HTTPException(403,"Недостаточно прав")
    with db() as c,c.cursor() as q:
        q.execute("""SELECT u.tg_id,u.username,u.first_name,u.balance,u.cases_opened,u.is_blocked,u.blocked_reason,
                     l.label AS staff_label,l.color AS staff_label_color
                     FROM users u LEFT JOIN user_labels l ON l.tg_id=u.tg_id
                     WHERE NOT (u.tg_id=ANY(%s)) ORDER BY u.created_at DESC LIMIT 200""",(list(ADMIN_IDS),))
        rows=q.fetchall()
    return {"users":rows}

@app.patch("/api/admin/users/{user_id}/block")
def admin_set_user_block(user_id:int, body:AdminBlockInput, authorization:Optional[str]=Header(None)):
    u=current_user(authorization); admin=int(u["id"])
    if not staff_has_permission(u,"user_moderation"): raise HTTPException(403,"Недостаточно прав")
    if user_id in ADMIN_IDS or user_id==CREATOR_ID: raise HTTPException(400,"Нельзя блокировать администратора")
    with db() as c,c.cursor() as q:
        q.execute("SELECT tg_id FROM users WHERE tg_id=%s",(user_id,))
        if not q.fetchone(): raise HTTPException(404,"Пользователь не найден")
        q.execute("""UPDATE users SET is_blocked=%s,blocked_reason=%s,
                     blocked_at=CASE WHEN %s THEN NOW() ELSE NULL END,
                     blocked_by=CASE WHEN %s THEN %s ELSE NULL END WHERE tg_id=%s""",
                  (body.blocked,body.reason.strip() if body.blocked else "",body.blocked,body.blocked,admin,user_id))
    return {"ok":True,"blocked":body.blocked}



# ALASKA community systems: internal IDs, friends, rankings and analytics.
def level_from_exp(total_exp: int):
    exp=max(0,int(total_exp or 0)); level=1; remaining=exp
    while remaining >= level*1000:
        remaining -= level*1000
        level += 1
    return {"level":level,"exp":exp,"level_exp":remaining,"next_level_exp":level*1000}

def add_app_notice(q, tg_id, kind, title, body=""):
    q.execute("INSERT INTO app_notifications(tg_id,kind,title,body) VALUES(%s,%s,%s,%s)",(tg_id,kind,title,body))

def update_mission_progress(q, tg_id, metric, amount=1):
    if int(amount or 0) <= 0:
        return
    q.execute("SELECT id,target FROM missions WHERE active=TRUE AND metric=%s",(metric,))
    missions_to_update=q.fetchall()
    for mission in missions_to_update:
        mission_id=int(mission["id"])
        target=int(mission["target"])
        q.execute("""INSERT INTO mission_progress(tg_id,mission_id,period_start,progress)
          SELECT %s,m.id,CASE WHEN m.period='daily' THEN CURRENT_DATE ELSE date_trunc('week',CURRENT_DATE)::date END,%s
          FROM missions m WHERE m.id=%s AND m.active=TRUE
          ON CONFLICT(tg_id,mission_id,period_start) DO UPDATE
          SET progress=LEAST(mission_progress.progress+EXCLUDED.progress,%s),
              updated_at=NOW()
          WHERE mission_progress.claimed=FALSE""",(tg_id,int(amount),mission_id,target))

class AlaskaIdInput(BaseModel):
    alaska_id: str = Field(min_length=4,max_length=24,pattern=r"^[A-Za-z0-9_]{4,24}$")

class FriendRequestInput(BaseModel):
    alaska_id: str = Field(min_length=4,max_length=24)

class ProfileShowcaseInput(BaseModel):
    bio: str = Field(default="",max_length=160)
    favorite_gift_id: Optional[int] = None
    featured_achievements: list[str] = Field(default_factory=list,max_length=3)

@app.put("/api/profile/alaska-id")
def set_alaska_id(body: AlaskaIdInput, authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"]); value=body.alaska_id.lower()
    with db() as c,c.cursor() as q:
        q.execute("SELECT alaska_id FROM users WHERE tg_id=%s FOR UPDATE",(uid,))
        if not q.fetchone(): raise HTTPException(404,"Профиль не найден")
        q.execute("SELECT tg_id FROM users WHERE LOWER(alaska_id)=%s AND tg_id<>%s",(value,uid))
        if q.fetchone(): raise HTTPException(409,"Этот ALASKA ID уже занят")
        q.execute("UPDATE users SET alaska_id=%s WHERE tg_id=%s",(value,uid))
    return {"ok":True,"alaska_id":value}

@app.get("/api/friends/search")
def search_friend(alaska_id: str, authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"]); value=alaska_id.strip().lower()
    if not re.fullmatch(r"[a-z0-9_]{4,24}",value): raise HTTPException(400,"Некорректный ALASKA ID")
    with db() as c,c.cursor() as q:
        q.execute("SELECT tg_id,alaska_id,first_name,total_exp,balance FROM users WHERE LOWER(alaska_id)=%s AND tg_id<>%s",(value,uid))
        row=q.fetchone()
    if not row: raise HTTPException(404,"Пользователь не найден")
    row.update(level_from_exp(row["total_exp"]))
    return {"user":row}

@app.post("/api/friends/request")
def send_friend_request(body: FriendRequestInput, authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"]); value=body.alaska_id.strip().lower()
    if not re.fullmatch(r"[a-z0-9_]{4,24}",value): raise HTTPException(400,"Некорректный ALASKA ID")
    with db() as c,c.cursor() as q:
        q.execute("SELECT tg_id,alaska_id FROM users WHERE LOWER(alaska_id)=%s",(value,)); target=q.fetchone()
        if not target: raise HTTPException(404,"Пользователь не найден")
        other=int(target["tg_id"])
        if other==uid: raise HTTPException(400,"Нельзя добавить самого себя")
        low,high=sorted((uid,other))
        q.execute("SELECT 1 FROM friendships WHERE user_low=%s AND user_high=%s",(low,high))
        if q.fetchone(): raise HTTPException(409,"Вы уже друзья")
        q.execute("SELECT 1 FROM friend_requests WHERE sender_id=%s AND receiver_id=%s AND status='pending'",(other,uid))
        incoming=q.fetchone()
        if incoming: raise HTTPException(409,"У этого пользователя уже есть заявка для вас — примите её")
        q.execute("INSERT INTO friend_requests(sender_id,receiver_id) VALUES(%s,%s) ON CONFLICT(sender_id,receiver_id) DO UPDATE SET status='pending',created_at=NOW() RETURNING id",(uid,other))
        add_app_notice(q,other,"friend_request","Новая заявка в друзья", "Пользователь "+(u.get("first_name") or "Игрок")+" отправил вам заявку.")
    return {"ok":True}

@app.get("/api/friends")
def get_friends(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        q.execute("""SELECT u.tg_id,u.alaska_id,u.first_name,u.total_exp,u.balance,u.last_seen_at,
                     (u.last_seen_at>=NOW()-INTERVAL '5 minutes') AS is_online,
                     (SELECT COUNT(*) FROM inventory i JOIN gifts g ON g.id=i.gift_id WHERE i.tg_id=u.tg_id AND i.status='active' AND g.name NOT IN ('ALASKA PREMIUM · 3 месяца','ALASKA PREMIUM · 6 месяцев','ALASKA PREMIUM · 12 месяцев')) AS gift_count
                     FROM friendships f JOIN users u ON u.tg_id=CASE WHEN f.user_low=%s THEN f.user_high ELSE f.user_low END
                     WHERE f.user_low=%s OR f.user_high=%s ORDER BY u.alaska_id""",(uid,uid,uid))
        friends=q.fetchall()
        for p in friends: p.update(level_from_exp(p["total_exp"]))
        q.execute("""SELECT r.id,r.sender_id,r.receiver_id,r.created_at,u.alaska_id,u.first_name
                     FROM friend_requests r JOIN users u ON u.tg_id=r.sender_id
                     WHERE r.receiver_id=%s AND r.status='pending' ORDER BY r.created_at DESC""",(uid,))
        incoming=q.fetchall()
        q.execute("""SELECT r.id,r.receiver_id,u.alaska_id,u.first_name
                     FROM friend_requests r JOIN users u ON u.tg_id=r.receiver_id
                     WHERE r.sender_id=%s AND r.status='pending' ORDER BY r.created_at DESC""",(uid,))
        outgoing=q.fetchall()
    return {"friends":friends,"incoming":incoming,"outgoing":outgoing}

@app.post("/api/friends/requests/{request_id}/{decision}")
def decide_friend_request(request_id:int,decision:str,authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    if decision not in ("accept","reject"): raise HTTPException(400,"Недопустимое действие")
    with db() as c,c.cursor() as q:
        q.execute("SELECT sender_id FROM friend_requests WHERE id=%s AND receiver_id=%s AND status='pending' FOR UPDATE",(request_id,uid))
        req=q.fetchone()
        if not req: raise HTTPException(404,"Заявка не найдена")
        if decision=="accept":
            low,high=sorted((uid,int(req["sender_id"])))
            q.execute("INSERT INTO friendships(user_low,user_high) VALUES(%s,%s) ON CONFLICT DO NOTHING",(low,high))
            if q.rowcount:
                update_mission_progress(q,uid,"friends_added",1)
                update_mission_progress(q,int(req["sender_id"]),"friends_added",1)
            q.execute("UPDATE friend_requests SET status='accepted' WHERE id=%s",(request_id,))
            add_app_notice(q,int(req["sender_id"]),"friend_accepted","Заявка принята","Теперь вы друзья в ALASKA GIFTS.")
        else: q.execute("UPDATE friend_requests SET status='rejected' WHERE id=%s",(request_id,))
    return {"ok":True}

@app.delete("/api/friends/{friend_id}")
def delete_friend(friend_id:int,authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"]); low,high=sorted((uid,friend_id))
    with db() as c,c.cursor() as q:
        q.execute("DELETE FROM friendships WHERE user_low=%s AND user_high=%s",(low,high))
        if q.rowcount==0: raise HTTPException(404,"Друг не найден")
    return {"ok":True}

@app.get("/api/ratings")
def get_ratings(kind:str="balance",scope:str="global",authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    if kind not in ("balance","level","gifts"): raise HTTPException(400,"Некорректная категория")
    if scope not in ("global","friends"): raise HTTPException(400,"Некорректная область")
    with db() as c,c.cursor() as q:
        if scope=="friends":
            q.execute("SELECT CASE WHEN user_low=%s THEN user_high ELSE user_low END AS friend_id FROM friendships WHERE user_low=%s OR user_high=%s",(uid,uid,uid))
            ids=[int(x["friend_id"]) for x in q.fetchall()]+[uid]
            q.execute("""SELECT u.tg_id,u.alaska_id,u.username,u.first_name,u.balance,u.total_exp,sr.permissions AS staff_permissions,ul.label AS staff_label,ul.color AS staff_label_color,
                         (SELECT COUNT(*) FROM inventory i WHERE i.tg_id=u.tg_id AND i.status='active') AS gift_count
                         FROM users u LEFT JOIN staff_roles sr ON sr.tg_id=u.tg_id LEFT JOIN user_labels ul ON ul.tg_id=u.tg_id WHERE u.tg_id=ANY(%s)""",(ids,))
        else:
            q.execute("""SELECT u.tg_id,u.alaska_id,u.username,u.first_name,u.balance,u.total_exp,sr.permissions AS staff_permissions,ul.label AS staff_label,ul.color AS staff_label_color,
                         (SELECT COUNT(*) FROM inventory i WHERE i.tg_id=u.tg_id AND i.status='active') AS gift_count
                         FROM users u LEFT JOIN staff_roles sr ON sr.tg_id=u.tg_id LEFT JOIN user_labels ul ON ul.tg_id=u.tg_id""",())
        rows=q.fetchall()
    for p in rows:
        p.update(level_from_exp(p["total_exp"]))
        p["is_creator"] = int(p["tg_id"]) == CREATOR_ID and CREATOR_ID != 0
        p["is_admin"] = int(p["tg_id"]) in ADMIN_IDS and not p["is_creator"]
        p["is_moderator"] = bool(p.get("staff_permissions"))
        p.pop("staff_permissions",None)
    key={"balance":"balance","level":"level","gifts":"gift_count"}[kind]
    rows.sort(key=lambda p:(p[key],p["total_exp"],p["tg_id"]),reverse=True)
    return {"rating":rows[:100],"my_position":next((i+1 for i,p in enumerate(rows) if int(p["tg_id"])==uid),None)}

@app.get("/api/notifications")
def get_notifications(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        q.execute("SELECT id,kind,title,body,read_at,created_at FROM app_notifications WHERE tg_id=%s ORDER BY created_at DESC LIMIT 100",(uid,))
        items=q.fetchall()
    return {"notifications":items,"unread":sum(1 for x in items if x["read_at"] is None)}

@app.post("/api/notifications/{notice_id}/read")
def read_notification(notice_id:int,authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q: q.execute("UPDATE app_notifications SET read_at=NOW() WHERE id=%s AND tg_id=%s",(notice_id,uid))
    return {"ok":True}

@app.put("/api/profile/showcase")
def update_showcase(body:ProfileShowcaseInput,authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    if len(body.featured_achievements)>3: raise HTTPException(400,"Можно закрепить не более трёх достижений")
    with db() as c,c.cursor() as q:
        if body.favorite_gift_id is not None:
            q.execute("SELECT 1 FROM inventory WHERE tg_id=%s AND gift_id=%s AND status='active' LIMIT 1",(uid,body.favorite_gift_id))
            if not q.fetchone(): raise HTTPException(400,"Любимый подарок должен быть в инвентаре")
        selected=list(dict.fromkeys(body.featured_achievements))
        if len(selected)>3: raise HTTPException(400,"Можно закрепить не более трёх достижений")
        if selected:
            q.execute("SELECT COUNT(*) AS n FROM user_achievements WHERE tg_id=%s AND achievement_key=ANY(%s)",(uid,selected))
            if int(q.fetchone()["n"])!=len(selected): raise HTTPException(400,"Можно закреплять только полученные достижения")
        q.execute("UPDATE users SET profile_bio=%s,favorite_gift_id=%s,featured_achievements=%s WHERE tg_id=%s",(body.bio,body.favorite_gift_id,selected,uid))
    return {"ok":True}

@app.get("/api/admin/analytics")
def admin_analytics(period:str="7d",authorization: Optional[str]=Header(None)):
    u=current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    if period not in ("today","7d","30d","all"): raise HTTPException(400,"Некорректный период")
    interval={"today":"1 day","7d":"7 days","30d":"30 days","all":None}[period]
    with db() as c,c.cursor() as q:
        where="" if interval is None else "WHERE created_at >= NOW() - INTERVAL %s"
        params=() if interval is None else (interval,)
        q.execute("SELECT COUNT(*) AS total,COUNT(*) FILTER (WHERE created_at>=CURRENT_DATE) AS today,COUNT(*) FILTER (WHERE created_at>=NOW()-INTERVAL '7 days') AS week FROM users")
        users=q.fetchone()
        q.execute("SELECT COUNT(DISTINCT tg_id) AS active FROM case_history "+where,params)
        active=q.fetchone()["active"]
        q.execute("SELECT COUNT(*) AS total,COALESCE(SUM(amount) FILTER (WHERE amount>0),0) AS ac_in,ABS(COALESCE(SUM(amount) FILTER (WHERE amount<0),0)) AS ac_out FROM ledger "+where,params)
        ledger=q.fetchone()
        q.execute("SELECT COUNT(*) AS gifts FROM inventory i JOIN gifts g ON g.id=i.gift_id WHERE i.status='active' AND g.name NOT IN ('ALASKA PREMIUM · 3 месяца','ALASKA PREMIUM · 6 месяцев','ALASKA PREMIUM · 12 месяцев')")
        gifts=q.fetchone()["gifts"]
        q.execute("SELECT COUNT(*) AS opens FROM case_history "+where,params)
        opens=q.fetchone()["opens"]
        q.execute("SELECT COUNT(*) AS referrals FROM referrals "+where,params)
        referrals=q.fetchone()["referrals"]
        q.execute("SELECT COALESCE(SUM(total_exp),0) AS exp FROM users")
        exp=q.fetchone()["exp"]
        q.execute("SELECT u.tg_id,u.alaska_id,u.first_name,u.total_exp,u.balance FROM users u WHERE NOT (u.tg_id=ANY(%s)) ORDER BY u.total_exp DESC LIMIT 10",(list(ADMIN_IDS),))
        top=q.fetchall()
        for p in top: p.update(level_from_exp(p["total_exp"]))
    return {"period":period,"users":users,"active_users":active,"opens":opens,"gifts":gifts,"referrals":referrals,"ac":ledger,"total_exp":exp,"top_levels":top}



class SeasonEventInput(BaseModel):
    title: str = Field(min_length=2,max_length=80)
    starts_at: Optional[datetime] = None
    ends_at: Optional[datetime] = None
    active: bool = False

@app.post("/api/activity/check-in")
def activity_check_in(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    with db() as c, c.cursor() as q:
        q.execute("SELECT tg_id FROM users WHERE tg_id=%s FOR UPDATE",(uid,))
        q.execute("SELECT streak_day FROM daily_activity WHERE tg_id=%s AND activity_date=CURRENT_DATE",(uid,))
        today=q.fetchone()
        if today:
            streak=int(today["streak_day"]); awarded=False; bonus=0
        else:
            q.execute("SELECT activity_date,streak_day FROM daily_activity WHERE tg_id=%s ORDER BY activity_date DESC LIMIT 1",(uid,))
            previous=q.fetchone()
            streak=int(previous["streak_day"])+1 if previous and previous["activity_date"]==date.today()-__import__("datetime").timedelta(days=1) else 1
            bonus=10 if streak%7==0 else 0
            q.execute("INSERT INTO daily_activity(tg_id,activity_date,streak_day) VALUES(%s,CURRENT_DATE,%s)",(uid,streak))
            q.execute("UPDATE users SET total_exp=total_exp+100,balance=balance+%s WHERE tg_id=%s",(bonus,uid))
            if bonus:
                q.execute("INSERT INTO ledger(tg_id,amount,reason) VALUES(%s,%s,%s)",(uid,bonus,"Награда за 7-й день активности"))
            add_app_notice(q,uid,"daily_reward","Ежедневная награда","Начислено 100 EXP"+(" и 10 AC за 7-й день серии." if bonus else "."))
            update_mission_progress(q,uid,"daily_checkin",1)
            awarded=True
    return {"ok":True,"streak":streak,"exp_reward":100 if awarded else 0,"ac_reward":bonus,"awarded":awarded}

@app.get("/api/activity")
def get_activity(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        q.execute("SELECT streak_day,activity_date FROM daily_activity WHERE tg_id=%s ORDER BY activity_date DESC LIMIT 1",(uid,))
        last=q.fetchone()
        q.execute("SELECT cases_opened,claimed FROM weekly_progress WHERE tg_id=%s AND week_start=date_trunc('week',CURRENT_DATE)::date",(uid,))
        week=q.fetchone() or {"cases_opened":0,"claimed":False}
    return {"streak":int(last["streak_day"]) if last and last["activity_date"]==date.today() else 0,"weekly":{"cases_opened":week["cases_opened"],"target":20,"reward":50,"claimed":week["claimed"]}}

@app.post("/api/activity/weekly-claim")
def claim_weekly_activity(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        q.execute("SELECT cases_opened,claimed FROM weekly_progress WHERE tg_id=%s AND week_start=date_trunc('week',CURRENT_DATE)::date FOR UPDATE",(uid,))
        row=q.fetchone()
        if not row or int(row["cases_opened"])<20: raise HTTPException(400,"Сначала открой 20 кейсов за эту неделю")
        if row["claimed"]: raise HTTPException(409,"Награда за эту неделю уже получена")
        q.execute("UPDATE weekly_progress SET claimed=TRUE WHERE tg_id=%s AND week_start=date_trunc('week',CURRENT_DATE)::date",(uid,))
        q.execute("UPDATE users SET balance=balance+50 WHERE tg_id=%s",(uid,))
        q.execute("INSERT INTO ledger(tg_id,amount,reason) VALUES(%s,50,'Еженедельное задание: 20 кейсов')",(uid,))
        add_app_notice(q,uid,"weekly_reward","Еженедельное задание выполнено","Начислено 50 AC за открытие 20 кейсов.")
    return {"ok":True,"reward":50}

@app.get("/api/season")
def get_season():
    with db() as c,c.cursor() as q:
        q.execute("SELECT id,title,theme,starts_at,ends_at,active FROM seasonal_events WHERE active=TRUE AND (starts_at IS NULL OR starts_at<=NOW()) AND (ends_at IS NULL OR ends_at>NOW()) ORDER BY id DESC LIMIT 1")
        event=q.fetchone()
    return {"event":event,"winter_hub":{"title":"ALASKA WINTER","theme":"winter","status":"coming_soon"}}

@app.post("/api/admin/season")
def configure_season(body:SeasonEventInput,authorization: Optional[str]=Header(None)):
    u=current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    if body.starts_at and body.ends_at and body.ends_at<=body.starts_at: raise HTTPException(400,"Дата окончания должна быть позже даты начала")
    with db() as c,c.cursor() as q:
        if body.active: q.execute("UPDATE seasonal_events SET active=FALSE")
        q.execute("INSERT INTO seasonal_events(title,theme,starts_at,ends_at,active) VALUES(%s,'winter',%s,%s,%s) RETURNING id",(body.title,body.starts_at,body.ends_at,body.active))
        event=q.fetchone()
        if body.active:
            q.execute("INSERT INTO app_notifications(tg_id,kind,title,body) SELECT tg_id,'season_start',%s,%s FROM users",(body.title,"Началось зимнее событие ALASKA GIFTS."))
    return {"ok":True,"event":event}

@app.post("/api/notifications/read-all")
def read_all_notifications(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q: q.execute("UPDATE app_notifications SET read_at=NOW() WHERE tg_id=%s AND read_at IS NULL",(uid,))
    return {"ok":True}

@app.delete("/api/notifications")
def clear_notifications(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q: q.execute("DELETE FROM app_notifications WHERE tg_id=%s",(uid,))
    return {"ok":True}

@app.get("/api/profile/{user_id}")
def public_profile(user_id:int,authorization: Optional[str]=Header(None)):
    current_user(authorization)
    with db() as c,c.cursor() as q:
        q.execute("""SELECT tg_id,username,alaska_id,first_name,profile_bio,favorite_gift_id,featured_achievements,balance,total_exp,cases_opened,created_at,
                     (SELECT COUNT(*) FROM inventory i JOIN gifts g ON g.id=i.gift_id WHERE i.tg_id=users.tg_id AND i.status='active' AND g.name NOT IN ('ALASKA PREMIUM · 3 месяца','ALASKA PREMIUM · 6 месяцев','ALASKA PREMIUM · 12 месяцев')) AS gift_count,
                     (SELECT COUNT(DISTINCT i.gift_id) FROM inventory i JOIN gifts g ON g.id=i.gift_id WHERE i.tg_id=users.tg_id AND i.status='active' AND g.collectible=TRUE) AS unique_gifts
                     FROM users WHERE tg_id=%s""",(user_id,))
        profile=q.fetchone()
        if not profile: raise HTTPException(404,"Профиль не найден")
        q.execute("SELECT permissions FROM staff_roles WHERE tg_id=%s",(user_id,))
        staff=q.fetchone(); permissions=(staff or {}).get("permissions") or []
        profile["staff_role"]="CREATOR" if user_id==CREATOR_ID and CREATOR_ID else ("ADMIN" if user_id in ADMIN_IDS else ("MODERATOR" if permissions else None))
        q.execute("SELECT label,color FROM user_labels WHERE tg_id=%s",(user_id,))
        user_label=q.fetchone()
        profile["staff_label"]=(user_label or {}).get("label")
        profile["staff_label_color"]=(user_label or {}).get("color")
        q.execute("SELECT g.name,g.emoji FROM gifts g WHERE g.id=%s",(profile["favorite_gift_id"],))
        profile["favorite_gift"]=q.fetchone()
        profile.update(level_from_exp(profile["total_exp"]))
        q.execute("SELECT achievement_key,reward,unlocked_at FROM user_achievements WHERE tg_id=%s ORDER BY unlocked_at DESC LIMIT 20",(user_id,))
        profile["achievements"]=q.fetchall()
        q.execute("""SELECT ci.kind,ci.title,ci.icon FROM user_equipped_cosmetics ue
                     JOIN cosmetic_items ci ON ci.id=ue.title_id OR ci.id=ue.frame_id
                     WHERE ue.tg_id=%s""",(user_id,))
        profile["cosmetics"]=q.fetchall()
    return {"profile":profile}

@app.get("/api/missions")
def get_missions(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        q.execute("""SELECT m.id,m.title,m.description,m.period,m.metric,m.target,m.reward_ac,m.reward_exp,
          COALESCE(p.progress,0) AS progress,COALESCE(p.claimed,FALSE) AS claimed
          FROM missions m
          LEFT JOIN mission_progress p ON p.mission_id=m.id AND p.tg_id=%s
            AND p.period_start=CASE WHEN m.period='daily' THEN CURRENT_DATE ELSE date_trunc('week',CURRENT_DATE)::date END
          WHERE m.active=TRUE ORDER BY CASE m.period WHEN 'daily' THEN 1 ELSE 2 END,m.id""",(uid,))
        rows=q.fetchall()
    return {"missions":rows}

@app.post("/api/missions/{mission_id}/claim")
def claim_mission(mission_id:int,authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        q.execute("SELECT id,period,title,target,reward_ac,reward_exp FROM missions WHERE id=%s AND active=TRUE FOR UPDATE",(mission_id,))
        mission=q.fetchone()
        if not mission: raise HTTPException(404,"Миссия не найдена")
        q.execute("""INSERT INTO mission_progress(tg_id,mission_id,period_start,progress)
          VALUES(%s,%s,CASE WHEN %s='daily' THEN CURRENT_DATE ELSE date_trunc('week',CURRENT_DATE)::date END,0)
          ON CONFLICT DO NOTHING""",(uid,mission_id,mission["period"]))
        q.execute("""SELECT progress,claimed FROM mission_progress WHERE tg_id=%s AND mission_id=%s
          AND period_start=CASE WHEN %s='daily' THEN CURRENT_DATE ELSE date_trunc('week',CURRENT_DATE)::date END FOR UPDATE""",
          (uid,mission_id,mission["period"]))
        progress=q.fetchone()
        if not progress or int(progress["progress"])<int(mission["target"]):
            raise HTTPException(400,"Миссия ещё не выполнена")
        if progress["claimed"]: raise HTTPException(409,"Награда за эту миссию уже получена")
        q.execute("""UPDATE mission_progress SET claimed=TRUE,updated_at=NOW()
          WHERE tg_id=%s AND mission_id=%s AND period_start=CASE WHEN %s='daily' THEN CURRENT_DATE ELSE date_trunc('week',CURRENT_DATE)::date END""",
          (uid,mission_id,mission["period"]))
        if int(mission["reward_ac"]):
            q.execute("UPDATE users SET balance=balance+%s WHERE tg_id=%s",(mission["reward_ac"],uid))
            q.execute("INSERT INTO ledger(tg_id,amount,reason) VALUES(%s,%s,%s)",(uid,mission["reward_ac"],"Награда за миссию: "+mission["title"]))
        if int(mission["reward_exp"]):
            q.execute("UPDATE users SET total_exp=total_exp+%s WHERE tg_id=%s",(mission["reward_exp"],uid))
        add_app_notice(q,uid,"mission_reward","Миссия выполнена: "+mission["title"],
          ("+"+str(mission["reward_ac"])+" AC " if mission["reward_ac"] else "")+
          ("+"+str(mission["reward_exp"])+" EXP" if mission["reward_exp"] else ""))
    return {"ok":True,"reward_ac":mission["reward_ac"],"reward_exp":mission["reward_exp"]}

@app.get("/api/admin/missions")
def admin_list_missions(authorization: Optional[str]=Header(None)):
    u=current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    with db() as c,c.cursor() as q:
        q.execute("SELECT id,title,description,period,metric,target,reward_ac,reward_exp,active FROM missions ORDER BY id DESC")
        rows=q.fetchall()
    return {"missions":rows}

@app.post("/api/admin/missions")
def admin_create_mission(body:dict,authorization: Optional[str]=Header(None)):
    u=current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    title=str(body.get("title") or "").strip()
    description=str(body.get("description") or "").strip()
    period=str(body.get("period") or "daily")
    metric=str(body.get("metric") or "cases_opened")
    try:
        target=int(body.get("target",1)); reward_ac=int(body.get("reward_ac",0)); reward_exp=int(body.get("reward_exp",0))
    except (TypeError,ValueError): raise HTTPException(400,"Проверь числовые параметры миссии")
    if len(title)<2 or len(title)>64 or len(description)>240: raise HTTPException(400,"Проверь название и описание миссии")
    if period not in ("daily","weekly"): raise HTTPException(400,"Период должен быть ежедневным или еженедельным")
    if metric not in ("cases_opened","daily_checkin","friends_added","upgrade_attempts","gifts_collected"): raise HTTPException(400,"Недопустимый тип прогресса")
    if not 1<=target<=100000 or not 0<=reward_ac<=100000 or not 0<=reward_exp<=100000 or reward_ac+reward_exp<=0:
        raise HTTPException(400,"Проверь цель и награду миссии")
    with db() as c,c.cursor() as q:
        q.execute("""INSERT INTO missions(title,description,period,metric,target,reward_ac,reward_exp)
          VALUES(%s,%s,%s,%s,%s,%s,%s) RETURNING id,title,description,period,metric,target,reward_ac,reward_exp,active""",
          (title,description,period,metric,target,reward_ac,reward_exp))
        item=q.fetchone()
    return {"ok":True,"mission":item}

@app.get("/api/achievements")
def list_achievements(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        q.execute("SELECT achievement_key,reward,unlocked_at FROM user_achievements WHERE tg_id=%s ORDER BY unlocked_at DESC",(uid,))
        rows=q.fetchall()
        q.execute("SELECT achievement_key,title FROM custom_achievements WHERE active=TRUE")
        custom_titles={x["achievement_key"]:x["title"] for x in q.fetchall()}
    titles={"first_case":"Первый кейс","cases_10_exp":"10 открытий","cases_50_exp":"50 открытий","cases_100_exp":"100 открытий","cases_500_exp":"500 открытий","friend_1":"Первый друг","friends_10":"10 друзей","friends_50":"50 друзей","gifts_10":"10 подарков в коллекции","gifts_50":"50 подарков в коллекции","gifts_100":"100 подарков в коллекции","level_5":"Уровень 5","level_10":"Уровень 10","level_25":"Уровень 25","level_50":"Уровень 50"}
    return {"achievements":[{"key":x["achievement_key"],"title":custom_titles.get(x["achievement_key"],titles.get(x["achievement_key"],x["achievement_key"])),"reward":x["reward"],"unlocked_at":x["unlocked_at"],"secret":x["achievement_key"].startswith("secret_")} for x in rows]}

@app.get("/api/collection")
def get_collection(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        q.execute("""SELECT g.id,g.name,g.emoji,g.rarity,g.virtual_value,
                     COUNT(i.id) FILTER (WHERE i.status='active') AS owned
                     FROM gifts g LEFT JOIN inventory i ON i.gift_id=g.id AND i.tg_id=%s
                     WHERE g.active=TRUE AND g.collectible=TRUE
                       AND g.name NOT IN ('ALASKA PREMIUM · 3 месяца','ALASKA PREMIUM · 6 месяцев','ALASKA PREMIUM · 12 месяцев')
                     GROUP BY g.id ORDER BY g.name""",(uid,))
        items=q.fetchall()
        q.execute("""SELECT g.rarity,COUNT(DISTINCT g.id) AS total,
                     COUNT(DISTINCT g.id) FILTER (WHERE EXISTS(
                       SELECT 1 FROM inventory i WHERE i.tg_id=%s AND i.gift_id=g.id AND i.status='active'
                     )) AS owned
                     FROM gifts g WHERE g.active=TRUE AND g.collectible=TRUE
                       AND g.name NOT IN ('ALASKA PREMIUM · 3 месяца','ALASKA PREMIUM · 6 месяцев','ALASKA PREMIUM · 12 месяцев')
                     GROUP BY g.rarity ORDER BY CASE g.rarity WHEN 'common' THEN 1 WHEN 'rare' THEN 2 WHEN 'epic' THEN 3 ELSE 4 END""",(uid,))
        sets=q.fetchall()
        q.execute("SELECT rarity FROM collection_set_claims WHERE tg_id=%s",(uid,))
        claimed={x["rarity"] for x in q.fetchall()}
        set_titles={"common":"Основы коллекции","rare":"Редкие находки","epic":"Эпические сокровища"}
        for item in sets:
            item["title"]=set_titles.get(item["rarity"],"Особая коллекция")
            item["reward_exp"]=500
            item["claimed"]=item["rarity"] in claimed
            item["completed"]=int(item["total"])>0 and int(item["owned"])>=int(item["total"])
    return {"items":items,"sets":sets,"total_owned":sum(int(x["owned"]) for x in items),"unique_owned":sum(1 for x in items if int(x["owned"])>0),"catalog_total":len(items)}


# ALASKA progression extensions: cosmetics, season pass, collection sets and weekly tournaments.
@app.get("/api/profile/cosmetics")
def get_profile_cosmetics(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"]); me=ensure_user(u); level=level_from_exp(me["total_exp"])["level"]
    with db() as c,c.cursor() as q:
        q.execute("INSERT INTO user_equipped_cosmetics(tg_id) VALUES(%s) ON CONFLICT(tg_id) DO NOTHING",(uid,))
        q.execute("""INSERT INTO user_cosmetics(tg_id,cosmetic_id)
                     SELECT %s,id FROM cosmetic_items WHERE active=TRUE AND unlock_level<=%s
                     ON CONFLICT(tg_id,cosmetic_id) DO NOTHING""",(uid,level))
        q.execute("""SELECT ci.id,ci.kind,ci.title,ci.icon,ci.description,ci.unlock_level,ci.price_ac,
                     (uc.tg_id IS NOT NULL) AS owned,
                     CASE WHEN ci.kind='title' THEN ue.title_id=ci.id ELSE ue.frame_id=ci.id END AS equipped
                     FROM cosmetic_items ci LEFT JOIN user_cosmetics uc ON uc.cosmetic_id=ci.id AND uc.tg_id=%s
                     CROSS JOIN user_equipped_cosmetics ue WHERE ue.tg_id=%s AND ci.active=TRUE
                     ORDER BY ci.kind,ci.unlock_level,ci.id""",(uid,uid))
        items=q.fetchall()
        q.execute("""SELECT ci.id,ci.kind,ci.title,ci.icon FROM user_equipped_cosmetics ue
                     LEFT JOIN cosmetic_items ci ON ci.id=ue.title_id OR ci.id=ue.frame_id
                     WHERE ue.tg_id=%s""",(uid,))
        equipped=q.fetchall()
    return {"items":items,"equipped":equipped,"level":level}


@app.post("/api/profile/cosmetics/{item_id}/buy")
def buy_profile_cosmetic(item_id:int,authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"]); me=ensure_user(u)
    with db() as c,c.cursor() as q:
        q.execute("SELECT id,kind,title,price_ac,unlock_level FROM cosmetic_items WHERE id=%s AND active=TRUE",(item_id,)); item=q.fetchone()
        if not item: raise HTTPException(404,"Элемент оформления не найден")
        q.execute("SELECT 1 FROM user_cosmetics WHERE tg_id=%s AND cosmetic_id=%s",(uid,item_id))
        if q.fetchone(): raise HTTPException(409,"Этот элемент уже есть в коллекции")
        price=max(0,int(item["price_ac"] or 0))
        q.execute("SELECT balance FROM users WHERE tg_id=%s FOR UPDATE",(uid,)); wallet=q.fetchone()
        if not wallet or int(wallet["balance"])<price: raise HTTPException(400,"Недостаточно AC")
        if price>0:
            q.execute("UPDATE users SET balance=balance-%s WHERE tg_id=%s",(price,uid))
            q.execute("INSERT INTO ledger(tg_id,amount,reason) VALUES(%s,%s,%s)",(uid,-price,"Покупка оформления: "+item["title"]))
        q.execute("INSERT INTO user_cosmetics(tg_id,cosmetic_id) VALUES(%s,%s) ON CONFLICT DO NOTHING",(uid,item_id))
    return {"ok":True,"title":item["title"],"price_ac":price,"balance":int(wallet["balance"])-price}

@app.post("/api/profile/cosmetics/equip")
def equip_profile_cosmetic(body:dict,authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"]); item_id=int(body.get("item_id") or 0)
    if body.get("kind") not in ("title","frame") or item_id<=0: raise HTTPException(400,"Некорректный предмет оформления")
    with db() as c,c.cursor() as q:
        q.execute("""SELECT ci.kind FROM cosmetic_items ci JOIN user_cosmetics uc ON uc.cosmetic_id=ci.id
                     WHERE ci.id=%s AND uc.tg_id=%s AND ci.active=TRUE""",(item_id,uid)); item=q.fetchone()
        if not item or item["kind"]!=body["kind"]: raise HTTPException(403,"Этот элемент оформления ещё не открыт")
        q.execute("INSERT INTO user_equipped_cosmetics(tg_id) VALUES(%s) ON CONFLICT(tg_id) DO NOTHING",(uid,))
        column="title_id" if body["kind"]=="title" else "frame_id"
        q.execute(f"UPDATE user_equipped_cosmetics SET {column}=%s WHERE tg_id=%s",(item_id,uid))
    return {"ok":True}


@app.get("/api/season/pass")
def get_season_pass(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        q.execute("""SELECT id,title,starts_at,ends_at FROM seasonal_events WHERE active=TRUE
                     AND (starts_at IS NULL OR starts_at<=NOW()) AND (ends_at IS NULL OR ends_at>NOW())
                     ORDER BY id DESC LIMIT 1""")
        season=q.fetchone()
        if not season: return {"season":None,"progress":0,"max_level":0,"levels":[],"milestones":[]}
        q.execute("""SELECT COUNT(*) AS n FROM case_history
                     WHERE tg_id=%s AND created_at>=COALESCE(%s,'-infinity'::timestamptz)
                     AND (%s IS NULL OR created_at<=%s)""",(uid,season["starts_at"],season["ends_at"],season["ends_at"]))
        progress=int(q.fetchone()["n"])
        q.execute("SELECT level FROM season_pass_level_claims WHERE tg_id=%s AND season_id=%s",(uid,season["id"]))
        claimed={int(x["level"]) for x in q.fetchall()}
        q.execute("""SELECT level,title,reward_type,reward_value,reward_name,reward_icon
                     FROM season_pass_levels WHERE season_id=%s ORDER BY level""",(season["id"],))
        levels=q.fetchall()
    for x in levels:
        x["claimed"]=int(x["level"]) in claimed
        x["unlocked"]=progress>=int(x["level"])
        kind=x["reward_type"]; value=int(x["reward_value"] or 0)
        x["reward"]=f"{value} AC" if kind=="ac" else (f"{value} EXP" if kind=="exp" else f'{x["reward_icon"]} {x["reward_name"]}')
    return {"season":season,"progress":progress,"max_level":len(levels),"levels":levels,"milestones":levels}



@app.get("/api/admin/season/latest")
def admin_get_latest_season(authorization: Optional[str]=Header(None)):
    u=current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    with db() as c,c.cursor() as q:
        q.execute("SELECT id,title,starts_at,ends_at,active FROM seasonal_events ORDER BY id DESC LIMIT 1")
        season=q.fetchone()
        if not season: return {"season":None,"levels":[],"locked":False}
        q.execute("SELECT level,title,reward_type,reward_value,reward_name,reward_icon FROM season_pass_levels WHERE season_id=%s ORDER BY level",(season["id"],))
        levels=q.fetchall()
        q.execute("SELECT COUNT(*) AS n FROM season_pass_level_claims WHERE season_id=%s",(season["id"],))
        locked=int(q.fetchone()["n"])>0
    return {"season":season,"levels":levels,"locked":locked}

@app.post("/api/admin/season/pass")
def configure_season_pass(body:dict,authorization: Optional[str]=Header(None)):
    u=current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    levels=body.get("levels") or []
    if not isinstance(levels,list) or not 1<=len(levels)<=200:
        raise HTTPException(400,"Укажи от 1 до 200 уровней пропуска")
    clean=[]
    for i,item in enumerate(levels,1):
        try: level=int(item.get("level",i))
        except Exception: raise HTTPException(400,"Некорректный номер уровня")
        title=str(item.get("title") or "").strip()
        kind=str(item.get("reward_type") or "ac")
        reward_name=str(item.get("reward_name") or "").strip()
        icon=str(item.get("reward_icon") or "🎁").strip()[:8]
        try: value=int(item.get("reward_value") or 0)
        except Exception: raise HTTPException(400,"Награда должна быть целым числом")
        if level!=i: raise HTTPException(400,"Уровни должны идти подряд, начиная с 1")
        if not title or len(title)>80: raise HTTPException(400,f"Укажи название для уровня {level}")
        if kind not in ("ac","exp","title","frame"): raise HTTPException(400,"Неизвестный тип награды")
        if kind in ("ac","exp") and not 0<=value<=100000: raise HTTPException(400,"Количество AC/EXP должно быть от 0 до 100000")
        if kind in ("title","frame") and (not reward_name or len(reward_name)>48): raise HTTPException(400,"Укажи название оформления")
        clean.append((level,title,kind,value,reward_name,icon))
    with db() as c,c.cursor() as q:
        q.execute("SELECT id FROM seasonal_events ORDER BY id DESC LIMIT 1")
        season=q.fetchone()
        if not season: raise HTTPException(400,"Сначала создай сезон")
        sid=season["id"]
        q.execute("SELECT COUNT(*) AS n FROM season_pass_claims WHERE season_id=%s",(sid,))
        if int(q.fetchone()["n"]):
            raise HTTPException(409,"Нельзя менять пропуск после получения игроками наград")
        q.execute("DELETE FROM season_pass_levels WHERE season_id=%s",(sid,))
        for level,title,kind,value,name,icon in clean:
            q.execute("""INSERT INTO season_pass_levels(season_id,level,title,reward_type,reward_value,reward_name,reward_icon)
                         VALUES(%s,%s,%s,%s,%s,%s,%s)""",(sid,level,title,kind,value,name,icon))
    return {"ok":True,"levels":len(clean)}


@app.post("/api/season/pass/claim")
def claim_season_pass(body:dict,authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    try: level=int(body.get("level") or body.get("milestone") or 0)
    except Exception: raise HTTPException(400,"Некорректный уровень")
    with db() as c,c.cursor() as q:
        q.execute("""SELECT id,starts_at,ends_at FROM seasonal_events WHERE active=TRUE
                     AND (starts_at IS NULL OR starts_at<=NOW()) AND (ends_at IS NULL OR ends_at>NOW())
                     ORDER BY id DESC LIMIT 1""")
        season=q.fetchone()
        if not season: raise HTTPException(404,"Сейчас нет активного сезона")
        q.execute("""SELECT COUNT(*) AS n FROM case_history WHERE tg_id=%s
                     AND created_at>=COALESCE(%s,'-infinity'::timestamptz)
                     AND (%s IS NULL OR created_at<=%s)""",(uid,season["starts_at"],season["ends_at"],season["ends_at"]))
        if int(q.fetchone()["n"])<level: raise HTTPException(400,"Сначала открой нужное количество кейсов для этого уровня")
        q.execute("""SELECT level,title,reward_type,reward_value,reward_name,reward_icon
                     FROM season_pass_levels WHERE season_id=%s AND level=%s""",(season["id"],level))
        reward=q.fetchone()
        if not reward: raise HTTPException(404,"Такого уровня в пропуске нет")
        q.execute("INSERT INTO season_pass_level_claims(tg_id,season_id,level) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING level",(uid,season["id"],level))
        if not q.fetchone(): raise HTTPException(409,"Эта награда уже получена")
        kind=reward["reward_type"]; value=int(reward["reward_value"] or 0)
        if kind=="ac":
            q.execute("UPDATE users SET balance=balance+%s WHERE tg_id=%s",(value,uid))
            if value: q.execute("INSERT INTO ledger(tg_id,amount,reason) VALUES(%s,%s,%s)",(uid,value,"Награда сезонного пропуска"))
        elif kind=="exp":
            q.execute("UPDATE users SET total_exp=total_exp+%s WHERE tg_id=%s",(value,uid))
        else:
            q.execute("""INSERT INTO cosmetic_items(kind,title,icon,description,unlock_level,active,price_ac)
                         VALUES(%s,%s,%s,%s,1,TRUE,100)
                         ON CONFLICT DO NOTHING""",(kind,reward["reward_name"],reward["reward_icon"],"Награда сезонного пропуска"))
            q.execute("SELECT id FROM cosmetic_items WHERE kind=%s AND title=%s AND active=TRUE ORDER BY id DESC LIMIT 1",(kind,reward["reward_name"]))
            item=q.fetchone()
            if item: q.execute("INSERT INTO user_cosmetics(tg_id,cosmetic_id) VALUES(%s,%s) ON CONFLICT DO NOTHING",(uid,item["id"]))
        add_app_notice(q,uid,"season_pass","Награда сезона получена",f'Уровень {level}: {reward["title"]}.')
    return {"ok":True,"level":level,"title":reward["title"],"reward_type":kind,"reward_value":value,"reward_name":reward["reward_name"]}


@app.get("/api/leagues")
def get_player_league(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        q.execute("SELECT (date_trunc('week',CURRENT_DATE)::date) AS week_start")
        week=q.fetchone()["week_start"]
        q.execute("""SELECT u.tg_id,u.username,u.first_name,u.alaska_id,u.total_exp,
                     COALESCE(SUM(-l.amount) FILTER (WHERE l.amount<0 AND l.created_at>=date_trunc('week',NOW())),0) AS weekly_exp,
                     (SELECT COUNT(*) FROM inventory i WHERE i.tg_id=u.tg_id AND i.status='active') AS gift_count
                     FROM users u LEFT JOIN ledger l ON l.tg_id=u.tg_id
                     WHERE u.is_blocked=FALSE GROUP BY u.tg_id
                     ORDER BY u.total_exp DESC LIMIT 500""")
        rows=q.fetchall()
    tiers=[("Бронза","🥉",1,4),("Серебро","🥈",5,9),("Золото","🥇",10,24),("Платина","🏆",25,49),("Алмаз","💎",50,999999)]
    for row in rows:
        row.update(level_from_exp(row["total_exp"]))
        row["weekly_exp"]=int(row["weekly_exp"] or 0)
        row["gift_count"]=int(row["gift_count"] or 0)
        tier=next(t for t in tiers if t[2]<=row["level"]<=t[3])
        row["league"]=tier[0]; row["league_icon"]=tier[1]
    me=next((x for x in rows if int(x["tg_id"])==uid),None)
    if not me:
        raise HTTPException(404,"Профиль не найден")
    board=sorted([x for x in rows if x["league"]==me["league"]],key=lambda x:(x["weekly_exp"],x["total_exp"]),reverse=True)
    for i,x in enumerate(board,1): x["rank"]=i
    return {"week_start":str(week),"league":me["league"],"league_icon":me["league_icon"],"level":me["level"],
            "weekly_exp":me["weekly_exp"],"rank":next((x["rank"] for x in board if int(x["tg_id"])==uid),None),
            "leaderboard":board[:50],"tiers":[{"name":t[0],"icon":t[1],"min_level":t[2],"max_level":t[3]} for t in tiers]}

@app.get("/api/tournaments")
def get_weekly_tournament(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        q.execute("""SELECT wp.tg_id,wp.cases_opened,u.username,u.first_name,u.alaska_id,u.total_exp
                     FROM weekly_progress wp JOIN users u ON u.tg_id=wp.tg_id
                     WHERE wp.week_start=date_trunc('week',CURRENT_DATE)::date
                     ORDER BY wp.cases_opened DESC,u.total_exp DESC LIMIT 50""")
        rows=q.fetchall()
        q.execute("SELECT (date_trunc('week',CURRENT_DATE)::date-7) AS week_start")
        prev=q.fetchone()["week_start"]
        q.execute("""SELECT wp.tg_id,wp.cases_opened,u.username,u.first_name,u.alaska_id
                     FROM weekly_progress wp JOIN users u ON u.tg_id=wp.tg_id
                     WHERE wp.week_start=%s ORDER BY wp.cases_opened DESC,u.total_exp DESC LIMIT 50""",(prev,))
        old=q.fetchall()
        q.execute("SELECT rank,exp_reward FROM tournament_claims WHERE tg_id=%s AND week_start=%s",(uid,prev)); claim=q.fetchone()
    for row in rows: row.update(level_from_exp(row["total_exp"]))
    for row in old: row["level"] = None
    rank=next((i+1 for i,x in enumerate(old) if int(x["tg_id"])==uid),None)
    reward=({1:500,2:300,3:150}.get(rank,50 if rank and rank<=10 else 0))
    return {"week_start":date.today().isoformat(),"leaderboard":rows,"previous":{"week_start":str(prev),"rank":rank,"reward":reward,"claimed":bool(claim),"cases_opened":next((int(x["cases_opened"]) for x in old if int(x["tg_id"])==uid),0)}}

@app.post("/api/tournaments/claim")
def claim_weekly_tournament(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        q.execute("SELECT (date_trunc('week',CURRENT_DATE)::date-7) AS week_start"); week=q.fetchone()["week_start"]
        q.execute("""SELECT wp.tg_id,wp.cases_opened FROM weekly_progress wp JOIN users u ON u.tg_id=wp.tg_id
                     WHERE wp.week_start=%s ORDER BY wp.cases_opened DESC,u.total_exp DESC LIMIT 50""",(week,)); rows=q.fetchall()
        rank=next((i+1 for i,x in enumerate(rows) if int(x["tg_id"])==uid),None)
        reward={1:500,2:300,3:150}.get(rank,50 if rank and rank<=10 else 0)
        if not reward: raise HTTPException(400,"В прошлой неделе ты не попал в топ-10")
        q.execute("INSERT INTO tournament_claims(tg_id,week_start,rank,exp_reward) VALUES(%s,%s,%s,%s) ON CONFLICT DO NOTHING RETURNING tg_id",(uid,week,rank,reward))
        if not q.fetchone(): raise HTTPException(409,"Награда за этот турнир уже получена")
        q.execute("UPDATE users SET total_exp=total_exp+%s WHERE tg_id=%s",(reward,uid))
        add_app_notice(q,uid,"tournament_reward","Награда недельного турнира",f"Место: {rank}. Начислено {reward} EXP.")
    return {"ok":True,"rank":rank,"exp_reward":reward}



@app.get("/api/season/collections")
def get_season_collections(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        q.execute("""SELECT id,title,starts_at,ends_at FROM seasonal_events
                     WHERE active=TRUE AND (starts_at IS NULL OR starts_at<=NOW())
                     AND (ends_at IS NULL OR ends_at>NOW()) ORDER BY id DESC LIMIT 1""")
        season=q.fetchone()
        if not season:
            return {"season":None,"collections":[]}
        q.execute("""SELECT sc.id,sc.title,sc.description,sc.reward_exp,sc.frame_title,sc.frame_icon,
                     COUNT(sci.gift_id) AS total,
                     COUNT(sci.gift_id) FILTER (WHERE EXISTS(
                       SELECT 1 FROM inventory i WHERE i.tg_id=%s AND i.gift_id=sci.gift_id AND i.status='active'
                     )) AS owned,
                     BOOL_OR(scc.collection_id IS NOT NULL) AS claimed
                     FROM season_collections sc
                     LEFT JOIN season_collection_items sci ON sci.collection_id=sc.id
                     LEFT JOIN season_collection_claims scc ON scc.collection_id=sc.id AND scc.tg_id=%s
                     WHERE sc.season_id=%s AND sc.active=TRUE
                     GROUP BY sc.id ORDER BY sc.id""",(uid,uid,season["id"]))
        collections=q.fetchall()
        for item in collections:
            item["total"]=int(item["total"] or 0); item["owned"]=int(item["owned"] or 0)
            item["claimed"]=bool(item["claimed"]); item["completed"]=item["total"]>0 and item["owned"]>=item["total"]
            q.execute("""SELECT g.id,g.name,g.emoji,g.rarity,
                         EXISTS(SELECT 1 FROM inventory i WHERE i.tg_id=%s AND i.gift_id=g.id AND i.status='active') AS owned
                         FROM season_collection_items sci JOIN gifts g ON g.id=sci.gift_id
                         WHERE sci.collection_id=%s ORDER BY g.name""",(uid,item["id"]))
            item["items"]=q.fetchall()
    return {"season":season,"collections":collections}


@app.post("/api/season/collections/{collection_id}/claim")
def claim_season_collection(collection_id:int,authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        q.execute("""SELECT sc.*,se.id AS active_season FROM season_collections sc
                     JOIN seasonal_events se ON se.id=sc.season_id
                     WHERE sc.id=%s AND sc.active=TRUE AND se.active=TRUE
                     AND (se.starts_at IS NULL OR se.starts_at<=NOW())
                     AND (se.ends_at IS NULL OR se.ends_at>NOW()) FOR UPDATE OF sc""",(collection_id,))
        col=q.fetchone()
        if not col: raise HTTPException(404,"Сезонная коллекция не найдена или сезон завершён")
        q.execute("""SELECT COUNT(*) AS total,COUNT(*) FILTER (WHERE EXISTS(
                     SELECT 1 FROM inventory i WHERE i.tg_id=%s AND i.gift_id=sci.gift_id AND i.status='active'
                     )) AS owned FROM season_collection_items sci WHERE sci.collection_id=%s""",(uid,collection_id))
        p=q.fetchone()
        if int(p["total"])==0 or int(p["owned"])<int(p["total"]):
            raise HTTPException(400,"Собери все подарки этой сезонной серии")
        q.execute("INSERT INTO season_collection_claims(tg_id,collection_id) VALUES(%s,%s) ON CONFLICT DO NOTHING RETURNING collection_id",(uid,collection_id))
        if not q.fetchone(): raise HTTPException(409,"Награда за эту коллекцию уже получена")
        reward=int(col["reward_exp"])
        if reward:
            q.execute("UPDATE users SET total_exp=total_exp+%s WHERE tg_id=%s",(reward,uid))
        frame_title=(col["frame_title"] or "").strip()
        if frame_title:
            q.execute("""INSERT INTO cosmetic_items(kind,title,icon,description,unlock_level,active,price_ac)
                         VALUES('frame',%s,%s,%s,1,TRUE,100)
                         ON CONFLICT DO NOTHING""",(frame_title,col["frame_icon"],"Награда сезонной коллекции"))
            q.execute("SELECT id FROM cosmetic_items WHERE kind='frame' AND title=%s AND active=TRUE ORDER BY id DESC LIMIT 1",(frame_title,))
            frame=q.fetchone()
            if frame:
                q.execute("INSERT INTO user_cosmetics(tg_id,cosmetic_id) VALUES(%s,%s) ON CONFLICT DO NOTHING",(uid,frame["id"]))
        add_app_notice(q,uid,"season_collection","Сезонная коллекция завершена",f"Получено: {reward} EXP"+(f" и рамка «{frame_title}»." if frame_title else "."))
    return {"ok":True,"reward_exp":reward,"frame_title":frame_title}


@app.post("/api/admin/season/collections")
def admin_create_season_collection(body:dict,authorization: Optional[str]=Header(None)):
    u=current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    title=str(body.get("title") or "").strip()
    description=str(body.get("description") or "").strip()
    gift_ids=body.get("gift_ids") or []
    frame_title=str(body.get("frame_title") or "").strip()
    frame_icon=str(body.get("frame_icon") or "❄").strip()[:8]
    reward_raw=body.get("reward_exp",500)
    reward_exp=int(500 if reward_raw is None or reward_raw=="" else reward_raw)
    if len(title)<2 or len(title)>80: raise HTTPException(400,"Название должно содержать от 2 до 80 символов")
    if not isinstance(gift_ids,list) or len(gift_ids)<2 or len(gift_ids)>30: raise HTTPException(400,"Добавь от 2 до 30 подарков")
    try: ids=list(dict.fromkeys(int(x) for x in gift_ids))
    except Exception: raise HTTPException(400,"Некорректный список подарков")
    if len(ids)!=len(gift_ids): raise HTTPException(400,"В наборе не должно быть повторов")
    if reward_exp<0 or reward_exp>10000: raise HTTPException(400,"Награда EXP должна быть от 0 до 10000")
    with db() as c,c.cursor() as q:
        q.execute("""SELECT id FROM seasonal_events WHERE active=TRUE
                     AND (starts_at IS NULL OR starts_at<=NOW()) AND (ends_at IS NULL OR ends_at>NOW())
                     ORDER BY id DESC LIMIT 1""")
        season=q.fetchone()
        if not season: raise HTTPException(400,"Сначала запусти активный сезон")
        q.execute("SELECT id FROM gifts WHERE id=ANY(%s) AND active=TRUE AND collectible=TRUE",(ids,))
        found={int(x["id"]) for x in q.fetchall()}
        if found!=set(ids): raise HTTPException(400,"Выбраны недоступные или неколлекционные подарки")
        q.execute("""INSERT INTO season_collections(season_id,title,description,reward_exp,frame_title,frame_icon)
                     VALUES(%s,%s,%s,%s,%s,%s) RETURNING id""",
                  (season["id"],title,description,reward_exp,frame_title,frame_icon))
        cid=q.fetchone()["id"]
        for gid in ids:
            q.execute("INSERT INTO season_collection_items(collection_id,gift_id) VALUES(%s,%s)",(cid,gid))
    return {"ok":True,"id":cid,"title":title,"items":len(ids)}

@app.post("/api/collection/sets/claim")
def claim_collection_set(body:dict,authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"]); rarity=str(body.get("rarity") or "")
    if rarity not in ("common","rare","epic"): raise HTTPException(400,"Неизвестная коллекция")
    with db() as c,c.cursor() as q:
        q.execute("""SELECT COUNT(DISTINCT g.id) AS total,
                     COUNT(DISTINCT g.id) FILTER (WHERE EXISTS(
                       SELECT 1 FROM inventory i WHERE i.tg_id=%s AND i.gift_id=g.id AND i.status='active'
                     )) AS owned
                     FROM gifts g WHERE g.active=TRUE AND g.collectible=TRUE AND g.rarity=%s
                       AND g.name NOT IN ('ALASKA PREMIUM · 3 месяца','ALASKA PREMIUM · 6 месяцев','ALASKA PREMIUM · 12 месяцев')""",(uid,rarity))
        progress=q.fetchone()
        if int(progress["total"])==0 or int(progress["owned"])<int(progress["total"]): raise HTTPException(400,"Сначала собери все предметы этой серии")
        q.execute("INSERT INTO collection_set_claims(tg_id,rarity) VALUES(%s,%s) ON CONFLICT DO NOTHING RETURNING rarity",(uid,rarity))
        if not q.fetchone(): raise HTTPException(409,"Награда за эту коллекцию уже получена")
        q.execute("UPDATE users SET total_exp=total_exp+500 WHERE tg_id=%s",(uid,))
        add_app_notice(q,uid,"collection_set","Коллекция завершена","За полный набор начислено 500 EXP.")
    return {"ok":True,"exp_reward":500}


@app.get("/api/admin/cosmetics")
def admin_list_cosmetics(authorization: Optional[str]=Header(None)):
    u=current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    with db() as c,c.cursor() as q:
        q.execute("SELECT id,kind,title,icon,description,unlock_level,active FROM cosmetic_items ORDER BY kind,unlock_level,id")
        items=q.fetchall()
    return {"items":items}

@app.post("/api/admin/cosmetics")
def admin_create_cosmetic(body:dict,authorization: Optional[str]=Header(None)):
    u=current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    kind=str(body.get("kind") or "")
    title=str(body.get("title") or "").strip()
    icon=str(body.get("icon") or "✦").strip()
    description=str(body.get("description") or "").strip()
    try: unlock_level=int(body.get("unlock_level") or 1)
    except (TypeError,ValueError): raise HTTPException(400,"Некорректный уровень")
    if kind not in ("title","frame") or not title or len(title)>48 or len(icon)>8 or unlock_level<1 or unlock_level>1000:
        raise HTTPException(400,"Проверь тип, название, значок и уровень открытия")
    with db() as c,c.cursor() as q:
        q.execute("INSERT INTO cosmetic_items(kind,title,icon,description,unlock_level) VALUES(%s,%s,%s,%s,%s) RETURNING id,kind,title,icon,description,unlock_level,active",(kind,title,icon,description,unlock_level))
        item=q.fetchone()
    return {"ok":True,"item":item}

@app.post("/api/admin/users/{user_id}/cosmetics/{cosmetic_id}")
def admin_grant_cosmetic(user_id:int,cosmetic_id:int,authorization: Optional[str]=Header(None)):
    u=current_user(authorization); admin=int(u["id"])
    if admin not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    with db() as c,c.cursor() as q:
        q.execute("SELECT id,title,kind FROM cosmetic_items WHERE id=%s AND active=TRUE",(cosmetic_id,)); item=q.fetchone()
        if not item: raise HTTPException(404,"Элемент оформления не найден")
        q.execute("SELECT tg_id FROM users WHERE tg_id=%s",(user_id,))
        if not q.fetchone(): raise HTTPException(404,"Пользователь не найден")
        q.execute("INSERT INTO user_cosmetics(tg_id,cosmetic_id) VALUES(%s,%s) ON CONFLICT DO NOTHING",(user_id,cosmetic_id))
        add_app_notice(q,user_id,"cosmetic_granted","Новое оформление профиля",f"Администратор выдал: {item['title']}.")
    return {"ok":True,"title":item["title"],"kind":item["kind"]}


@app.get("/api/admin/achievements")
def admin_list_achievements(authorization: Optional[str]=Header(None)):
    u=current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    with db() as c,c.cursor() as q:
        q.execute("SELECT id,achievement_key,title,description,reward_exp,active FROM custom_achievements ORDER BY id DESC")
        rows=q.fetchall()
    return {"achievements":rows}

@app.post("/api/admin/achievements")
def admin_create_achievement(body:dict,authorization: Optional[str]=Header(None)):
    u=current_user(authorization)
    if int(u["id"]) not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    title=str(body.get("title") or "").strip(); description=str(body.get("description") or "").strip()
    if len(title)<2 or len(title)>64 or len(description)>240: raise HTTPException(400,"Проверь название и описание достижения")
    key="custom_"+secrets.token_hex(5)
    with db() as c,c.cursor() as q:
        q.execute("INSERT INTO custom_achievements(achievement_key,title,description,reward_exp) VALUES(%s,%s,%s,500) RETURNING id,achievement_key,title,description,reward_exp,active",(key,title,description))
        item=q.fetchone()
    return {"ok":True,"achievement":item}

@app.post("/api/admin/users/{user_id}/achievements/{achievement_id}")
def admin_grant_achievement(user_id:int,achievement_id:int,authorization: Optional[str]=Header(None)):
    u=current_user(authorization); admin=int(u["id"])
    if admin not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
    with db() as c,c.cursor() as q:
        q.execute("SELECT achievement_key,title,reward_exp FROM custom_achievements WHERE id=%s AND active=TRUE",(achievement_id,)); item=q.fetchone()
        if not item: raise HTTPException(404,"Достижение не найдено")
        q.execute("SELECT tg_id FROM users WHERE tg_id=%s",(user_id,))
        if not q.fetchone(): raise HTTPException(404,"Пользователь не найден")
        q.execute("INSERT INTO user_achievements(tg_id,achievement_key,reward) VALUES(%s,%s,%s) ON CONFLICT DO NOTHING RETURNING achievement_key",(user_id,item["achievement_key"],item["reward_exp"]))
        if not q.fetchone(): raise HTTPException(409,"Это достижение уже есть у пользователя")
        q.execute("UPDATE users SET total_exp=total_exp+%s WHERE tg_id=%s",(item["reward_exp"],user_id))
        add_app_notice(q,user_id,"achievement","Новое достижение",f"Получено достижение «{item['title']}» · +{item['reward_exp']} EXP.")
    return {"ok":True,"title":item["title"],"reward_exp":item["reward_exp"]}


@app.get("/api/profile/history")
def profile_history(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        q.execute("""SELECT ch.id,ch.result,ch.created_at,cs.name AS case_name,g.name AS gift_name,g.emoji
                     FROM case_history ch LEFT JOIN cases cs ON cs.id=ch.case_id
                     LEFT JOIN gifts g ON g.id=ch.gift_id
                     WHERE ch.tg_id=%s ORDER BY ch.created_at DESC LIMIT 20""",(uid,))
        cases=q.fetchall()
        q.execute("""SELECT h.id,h.success,h.source_value,h.target_value,h.created_at,
                     src.name AS source_name,dst.name AS target_name
                     FROM gift_upgrade_history h
                     JOIN gifts src ON src.id=h.source_gift_id JOIN gifts dst ON dst.id=h.target_gift_id
                     WHERE h.tg_id=%s ORDER BY h.created_at DESC LIMIT 20""",(uid,))
        upgrades=q.fetchall()
        q.execute("""SELECT i.id, i.status, COALESCE(i.sold_at,i.acquired_at) AS event_at,
                            g.name AS gift_name,g.emoji
                     FROM inventory i JOIN gifts g ON g.id=i.gift_id
                     WHERE i.tg_id=%s AND i.status='sold'
                     ORDER BY COALESCE(i.sold_at,i.acquired_at) DESC LIMIT 50""",(uid,))
        sold_or_withdrawn=q.fetchall()
        q.execute("""SELECT w.id,w.inventory_id,w.status,w.requested_at,w.processed_at,
                            COALESCE(w.processed_at,w.requested_at) AS event_at,
                            g.name AS gift_name,g.emoji
                     FROM gift_withdrawals w JOIN gifts g ON g.id=w.gift_id
                     WHERE w.tg_id=%s
                     ORDER BY COALESCE(w.processed_at,w.requested_at) DESC LIMIT 50""",(uid,))
        withdrawals=q.fetchall()
    gift_events=[]
    for item in sold_or_withdrawn:
        gift_events.append({"id":"inventory-"+str(item["id"]),"gift_name":item["gift_name"],"emoji":item["emoji"],
                            "status":"sold" if item["status"]=="sold" else "completed","created_at":item["event_at"]})
    for item in withdrawals:
        gift_events.append({"id":"withdrawal-"+str(item["id"]),"gift_name":item["gift_name"],"emoji":item["emoji"],
                            "status":item["status"],"created_at":item["event_at"]})
    gift_events.sort(key=lambda x:x["created_at"],reverse=True)
    return {"cases":cases,"upgrades":upgrades,"gift_events":gift_events[:80]}


@app.on_event("startup")
def init_chat_db():
    if not DATABASE_URL: return
    with db() as c,c.cursor() as q:
        q.execute("""
        CREATE TABLE IF NOT EXISTS chat_privacy(tg_id BIGINT PRIMARY KEY REFERENCES users(tg_id) ON DELETE CASCADE,allow_requests TEXT NOT NULL DEFAULT 'all' CHECK(allow_requests IN ('all','friends','none')),updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
        CREATE TABLE IF NOT EXISTS chat_blocks(blocker_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,blocked_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),PRIMARY KEY(blocker_id,blocked_id),CHECK(blocker_id<>blocked_id));
        CREATE TABLE IF NOT EXISTS chat_requests(id BIGSERIAL PRIMARY KEY,sender_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,receiver_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','accepted','rejected','cancelled')),conversation_id BIGINT,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),UNIQUE(sender_id,receiver_id),CHECK(sender_id<>receiver_id));
        CREATE TABLE IF NOT EXISTS chat_conversations(id BIGSERIAL PRIMARY KEY,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),last_message_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
        CREATE TABLE IF NOT EXISTS chat_members(conversation_id BIGINT NOT NULL REFERENCES chat_conversations(id) ON DELETE CASCADE,tg_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,joined_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),PRIMARY KEY(conversation_id,tg_id));
        CREATE TABLE IF NOT EXISTS chat_messages(id BIGSERIAL PRIMARY KEY,conversation_id BIGINT NOT NULL REFERENCES chat_conversations(id) ON DELETE CASCADE,sender_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,body TEXT NOT NULL,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),edited_at TIMESTAMPTZ,deleted_at TIMESTAMPTZ);
        CREATE INDEX IF NOT EXISTS chat_messages_conversation_idx ON chat_messages(conversation_id,id DESC);
        CREATE TABLE IF NOT EXISTS chat_reports(id BIGSERIAL PRIMARY KEY,message_id BIGINT NOT NULL REFERENCES chat_messages(id) ON DELETE CASCADE,reporter_id BIGINT NOT NULL REFERENCES users(tg_id) ON DELETE CASCADE,reason TEXT NOT NULL,details TEXT NOT NULL DEFAULT '',status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','reviewed','dismissed')),reviewed_by BIGINT,reviewed_at TIMESTAMPTZ,created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),UNIQUE(message_id,reporter_id));
        CREATE TABLE IF NOT EXISTS chat_sanctions(tg_id BIGINT PRIMARY KEY REFERENCES users(tg_id) ON DELETE CASCADE,muted_until TIMESTAMPTZ,reason TEXT NOT NULL DEFAULT '',updated_by BIGINT,updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
        CREATE INDEX IF NOT EXISTS chat_reports_status_idx ON chat_reports(status,created_at DESC);
        """)

class ChatConnections:
    def __init__(self): self.active={}
    async def send_user(self,uid,payload):
        dead=[]
        for ws in list(self.active.get(uid,set())):
            try: await ws.send_json(payload)
            except Exception: dead.append(ws)
        for ws in dead: self.disconnect(uid,ws)
    def disconnect(self,uid,ws):
        self.active.get(uid,set()).discard(ws)
        if not self.active.get(uid): self.active.pop(uid,None)
chat_connections=ChatConnections()

def chat_user(authorization):
    user=current_user(authorization); ensure_user(user); return user
def chat_member(q,cid,uid):
    q.execute("SELECT 1 FROM chat_members WHERE conversation_id=%s AND tg_id=%s",(cid,uid)); return bool(q.fetchone())
def chat_friendship(q,a,b):
    low,high=sorted((int(a),int(b)))
    q.execute("SELECT 1 FROM friendships WHERE user_low=%s AND user_high=%s",(low,high)); return bool(q.fetchone())

@app.get("/api/chat/bootstrap")
def chat_bootstrap(authorization:Optional[str]=Header(None)):
    u=chat_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        q.execute("INSERT INTO chat_privacy(tg_id) VALUES(%s) ON CONFLICT DO NOTHING",(uid,))
        q.execute("SELECT allow_requests FROM chat_privacy WHERE tg_id=%s",(uid,)); privacy=q.fetchone()["allow_requests"]
        q.execute("SELECT r.id,r.created_at,u.tg_id AS user_id,u.alaska_id,u.first_name,u.username FROM chat_requests r JOIN users u ON u.tg_id=r.sender_id WHERE r.receiver_id=%s AND r.status='pending' ORDER BY r.created_at DESC LIMIT 100",(uid,)); incoming=q.fetchall()
        q.execute("SELECT r.id,r.created_at,u.tg_id AS user_id,u.alaska_id,u.first_name,u.username FROM chat_requests r JOIN users u ON u.tg_id=r.receiver_id WHERE r.sender_id=%s AND r.status='pending' ORDER BY r.created_at DESC LIMIT 100",(uid,)); outgoing=q.fetchall()
        q.execute("""SELECT c.id,c.last_message_at,u.tg_id AS other_id,u.alaska_id,u.first_name,u.username,
          (SELECT body FROM chat_messages m WHERE m.conversation_id=c.id AND m.deleted_at IS NULL ORDER BY m.id DESC LIMIT 1) AS last_message
          FROM chat_members mine JOIN chat_conversations c ON c.id=mine.conversation_id JOIN chat_members other ON other.conversation_id=c.id AND other.tg_id<>%s JOIN users u ON u.tg_id=other.tg_id
          WHERE mine.tg_id=%s ORDER BY c.last_message_at DESC""",(uid,uid)); conversations=q.fetchall()
        for row in conversations: row["display_name"]=row.get("first_name") or row.get("alaska_id") or "Игрок"
        q.execute("""SELECT u.tg_id,u.alaska_id,u.first_name,u.username,b.created_at
                     FROM chat_blocks b JOIN users u ON u.tg_id=b.blocked_id
                     WHERE b.blocker_id=%s ORDER BY b.created_at DESC""",(uid,))
        blocked_by_me=q.fetchall()
    return {"privacy":privacy,"incoming":incoming,"outgoing":outgoing,"conversations":conversations,"blocked_by_me":blocked_by_me}

@app.post("/api/chat/requests")
def chat_send_request(body:dict,authorization:Optional[str]=Header(None)):
    u=chat_user(authorization); uid=int(u["id"]); alaska_id=str(body.get("alaska_id") or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9_]{4,24}",alaska_id): raise HTTPException(400,"Укажи корректный ALASKA ID")
    with db() as c,c.cursor() as q:
        q.execute("SELECT tg_id FROM users WHERE LOWER(alaska_id)=%s",(alaska_id,)); target=q.fetchone()
        if not target: raise HTTPException(404,"Игрок не найден")
        other=int(target["tg_id"])
        if other==uid: raise HTTPException(400,"Нельзя написать самому себе")
        q.execute("SELECT 1 FROM chat_blocks WHERE (blocker_id=%s AND blocked_id=%s) OR (blocker_id=%s AND blocked_id=%s)",(uid,other,other,uid))
        if q.fetchone(): raise HTTPException(403,"Переписка недоступна")
        q.execute("SELECT 1 FROM chat_members a JOIN chat_members b ON b.conversation_id=a.conversation_id WHERE a.tg_id=%s AND b.tg_id=%s",(uid,other))
        if q.fetchone(): raise HTTPException(409,"У вас уже есть переписка")
        q.execute("SELECT allow_requests FROM chat_privacy WHERE tg_id=%s",(other,)); setting=q.fetchone(); allow=(setting or {}).get("allow_requests","all")
        if allow=="none" or (allow=="friends" and not chat_friendship(q,uid,other)): raise HTTPException(403,"Этот игрок не принимает запросы на переписку")
        q.execute("SELECT id FROM chat_requests WHERE sender_id=%s AND receiver_id=%s AND status='pending'",(other,uid))
        if q.fetchone(): raise HTTPException(409,"У этого игрока уже есть запрос — открой входящие")
        q.execute("INSERT INTO chat_requests(sender_id,receiver_id,status) VALUES(%s,%s,'pending') ON CONFLICT(sender_id,receiver_id) DO UPDATE SET status='pending',updated_at=NOW(),created_at=NOW() RETURNING id",(uid,other)); request_id=q.fetchone()["id"]
        add_app_notice(q,other,"chat_request","Новый запрос на переписку",f"{u.get('first_name') or 'Игрок'} хочет начать с вами переписку.")
    return {"ok":True,"request_id":request_id}

@app.post("/api/chat/requests/{request_id}/decision")
def chat_decide_request(request_id:int,body:dict,authorization:Optional[str]=Header(None)):
    u=chat_user(authorization); uid=int(u["id"]); decision=str(body.get("decision") or "")
    if decision not in ("accept","reject"): raise HTTPException(400,"Некорректное действие")
    with db() as c,c.cursor() as q:
        q.execute("SELECT * FROM chat_requests WHERE id=%s AND receiver_id=%s AND status='pending' FOR UPDATE",(request_id,uid)); req=q.fetchone()
        if not req: raise HTTPException(404,"Запрос не найден")
        if decision=="reject":
            q.execute("UPDATE chat_requests SET status='rejected',updated_at=NOW() WHERE id=%s",(request_id,)); return {"ok":True,"status":"rejected"}
        q.execute("SELECT 1 FROM chat_blocks WHERE (blocker_id=%s AND blocked_id=%s) OR (blocker_id=%s AND blocked_id=%s)",(uid,req["sender_id"],req["sender_id"],uid))
        if q.fetchone(): raise HTTPException(403,"Переписка недоступна")
        q.execute("INSERT INTO chat_conversations DEFAULT VALUES RETURNING id"); cid=q.fetchone()["id"]
        q.execute("INSERT INTO chat_members(conversation_id,tg_id) VALUES(%s,%s),(%s,%s)",(cid,uid,cid,req["sender_id"]))
        q.execute("UPDATE chat_requests SET status='accepted',conversation_id=%s,updated_at=NOW() WHERE id=%s",(cid,request_id))
        add_app_notice(q,req["sender_id"],"chat_accepted","Запрос принят","Ваш запрос на переписку принят.")
    return {"ok":True,"status":"accepted","conversation_id":cid}

@app.get("/api/chat/conversations/{conversation_id}/messages")
def chat_messages(conversation_id:int,authorization:Optional[str]=Header(None),before_id:Optional[int]=None):
    u=chat_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        if not chat_member(q,conversation_id,uid): raise HTTPException(404,"Переписка не найдена")
        q.execute("""SELECT m.id,m.sender_id,m.body,m.created_at,m.edited_at,m.deleted_at,u.alaska_id,u.first_name,u.username FROM chat_messages m JOIN users u ON u.tg_id=m.sender_id WHERE m.conversation_id=%s AND (%s IS NULL OR m.id<%s) ORDER BY m.id DESC LIMIT 60""",(conversation_id,before_id,before_id)); rows=q.fetchall()
    rows.reverse()
    for row in rows:
        if row.get("deleted_at"): row["body"]="Сообщение удалено"
    return {"messages":rows}

@app.post("/api/chat/conversations/{conversation_id}/messages")
async def chat_send_message(conversation_id:int,body:dict,authorization:Optional[str]=Header(None)):
    u=chat_user(authorization); uid=int(u["id"]); message=str(body.get("body") or "").strip()
    if not message or len(message)>2000: raise HTTPException(400,"Сообщение должно содержать от 1 до 2000 символов")
    with db() as c,c.cursor() as q:
        if not chat_member(q,conversation_id,uid): raise HTTPException(404,"Переписка не найдена")
        q.execute("SELECT tg_id FROM chat_members WHERE conversation_id=%s AND tg_id<>%s",(conversation_id,uid)); peer=q.fetchone()
        if not peer: raise HTTPException(404,"Собеседник не найден")
        other=int(peer["tg_id"])
        q.execute("SELECT 1 FROM chat_blocks WHERE (blocker_id=%s AND blocked_id=%s) OR (blocker_id=%s AND blocked_id=%s)",(uid,other,other,uid))
        if q.fetchone(): raise HTTPException(403,"Переписка недоступна")
        q.execute("SELECT reason FROM chat_sanctions WHERE tg_id=%s AND muted_until>NOW()",(uid,)); sanction=q.fetchone()
        if sanction: raise HTTPException(403,"Отправка сообщений ограничена: "+(sanction["reason"] or "временное ограничение"))
        q.execute("SELECT COUNT(*) AS n FROM chat_messages WHERE sender_id=%s AND created_at>NOW()-INTERVAL '1 minute'",(uid,))
        if q.fetchone()["n"]>=12: raise HTTPException(429,"Слишком часто. Подожди немного.")
        q.execute("INSERT INTO chat_messages(conversation_id,sender_id,body) VALUES(%s,%s,%s) RETURNING id,sender_id,body,created_at",(conversation_id,uid,message)); item=q.fetchone()
        q.execute("UPDATE chat_conversations SET last_message_at=NOW() WHERE id=%s",(conversation_id,))
        q.execute("SELECT alaska_id,first_name,username FROM users WHERE tg_id=%s",(uid,)); sender=q.fetchone()
        item.update(sender or {})
        if item.get("created_at"): item["created_at"]=item["created_at"].isoformat()
        add_app_notice(q,other,"chat_message","Новое сообщение","Вам пришло новое сообщение в ALASKA CHAT.")
    await chat_connections.send_user(other,{"type":"message","conversation_id":conversation_id,"message":dict(item)})
    await chat_connections.send_user(uid,{"type":"message","conversation_id":conversation_id,"message":dict(item)})
    return {"ok":True,"message":item}

@app.put("/api/chat/privacy")
def chat_set_privacy(body:dict,authorization:Optional[str]=Header(None)):
    u=chat_user(authorization); uid=int(u["id"]); value=str(body.get("allow_requests") or "")
    if value not in ("all","friends","none"): raise HTTPException(400,"Некорректная настройка приватности")
    with db() as c,c.cursor() as q:
        q.execute("INSERT INTO chat_privacy(tg_id,allow_requests) VALUES(%s,%s) ON CONFLICT(tg_id) DO UPDATE SET allow_requests=EXCLUDED.allow_requests,updated_at=NOW()",(uid,value))
    return {"ok":True,"allow_requests":value}

@app.post("/api/chat/conversations/{conversation_id}/block")
def chat_block_user(conversation_id:int,authorization:Optional[str]=Header(None)):
    u=chat_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        if not chat_member(q,conversation_id,uid): raise HTTPException(404,"Переписка не найдена")
        q.execute("SELECT tg_id FROM chat_members WHERE conversation_id=%s AND tg_id<>%s",(conversation_id,uid)); peer=q.fetchone()
        if not peer: raise HTTPException(404,"Собеседник не найден")
        q.execute("INSERT INTO chat_blocks(blocker_id,blocked_id) VALUES(%s,%s) ON CONFLICT DO NOTHING",(uid,peer["tg_id"]))
    return {"ok":True}

@app.delete("/api/chat/blocks/{blocked_id}")
def chat_unblock_user(blocked_id:int,authorization:Optional[str]=Header(None)):
    u=chat_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        q.execute("DELETE FROM chat_blocks WHERE blocker_id=%s AND blocked_id=%s RETURNING blocked_id",(uid,blocked_id))
        if not q.fetchone(): raise HTTPException(404,"Пользователь не найден в списке блокировок")
    return {"ok":True}

@app.delete("/api/chat/messages/{message_id}")
def chat_delete_message(message_id:int,authorization:Optional[str]=Header(None)):
    u=chat_user(authorization); uid=int(u["id"])
    with db() as c,c.cursor() as q:
        q.execute("UPDATE chat_messages SET deleted_at=NOW(),body='' WHERE id=%s AND sender_id=%s AND deleted_at IS NULL RETURNING id",(message_id,uid))
        if not q.fetchone(): raise HTTPException(404,"Сообщение не найдено")
    return {"ok":True}

@app.post("/api/chat/messages/{message_id}/report")
def chat_report_message(message_id:int,body:dict,authorization:Optional[str]=Header(None)):
    u=chat_user(authorization); uid=int(u["id"]); reason=str(body.get("reason") or "other").strip(); details=str(body.get("details") or "").strip()
    if reason not in ("spam","harassment","scam","inappropriate","other") or len(details)>500: raise HTTPException(400,"Проверь причину жалобы")
    with db() as c,c.cursor() as q:
        q.execute("SELECT m.id FROM chat_messages m JOIN chat_members cm ON cm.conversation_id=m.conversation_id WHERE m.id=%s AND cm.tg_id=%s AND m.sender_id<>%s AND m.deleted_at IS NULL",(message_id,uid,uid))
        if not q.fetchone(): raise HTTPException(404,"Сообщение недоступно для жалобы")
        q.execute("INSERT INTO chat_reports(message_id,reporter_id,reason,details) VALUES(%s,%s,%s,%s) ON CONFLICT(message_id,reporter_id) DO NOTHING RETURNING id",(message_id,uid,reason,details))
        if not q.fetchone(): raise HTTPException(409,"Вы уже пожаловались на это сообщение")
    return {"ok":True}

@app.get("/api/admin/chat/reports")
def admin_chat_reports(status:str="open",authorization:Optional[str]=Header(None)):
    u=chat_user(authorization)
    if not staff_has_permission(u,"chat_reports"): raise HTTPException(403,"Недостаточно прав")
    if status not in ("open","reviewed","dismissed","all"): raise HTTPException(400,"Некорректный статус")
    with db() as c,c.cursor() as q:
        q.execute("""SELECT r.id,r.reason,r.details,r.status,r.created_at,m.id AS message_id,m.body AS message_body,m.sender_id,su.alaska_id AS sender_alaska_id,su.first_name AS sender_name,ru.alaska_id AS reporter_alaska_id,ru.first_name AS reporter_name FROM chat_reports r JOIN chat_messages m ON m.id=r.message_id JOIN users su ON su.tg_id=m.sender_id JOIN users ru ON ru.tg_id=r.reporter_id WHERE (%s='all' OR r.status=%s) ORDER BY r.created_at DESC LIMIT 200""",(status,status)); rows=q.fetchall()
    return {"reports":rows}

@app.post("/api/admin/chat/reports/{report_id}/review")
def admin_review_chat_report(report_id:int,body:dict,authorization:Optional[str]=Header(None)):
    u=chat_user(authorization); admin=int(u["id"])
    if not staff_has_permission(u,"chat_reports"): raise HTTPException(403,"Недостаточно прав")
    action=str(body.get("action") or "")
    if action not in ("reviewed","dismissed","mute_1h","mute_24h","mute_7d"): raise HTTPException(400,"Некорректное действие")
    with db() as c,c.cursor() as q:
        q.execute("SELECT r.id,m.sender_id FROM chat_reports r JOIN chat_messages m ON m.id=r.message_id WHERE r.id=%s FOR UPDATE",(report_id,)); row=q.fetchone()
        if not row: raise HTTPException(404,"Жалоба не найдена")
        if action.startswith("mute_"):
            duration={"mute_1h":"1 hour","mute_24h":"24 hours","mute_7d":"7 days"}[action]
            q.execute("INSERT INTO chat_sanctions(tg_id,muted_until,reason,updated_by) VALUES(%s,NOW()+(%s)::interval,'Ограничение за нарушение правил ALASKA CHAT',%s) ON CONFLICT(tg_id) DO UPDATE SET muted_until=EXCLUDED.muted_until,reason=EXCLUDED.reason,updated_by=EXCLUDED.updated_by,updated_at=NOW()",(row["sender_id"],duration,admin))
            q.execute("UPDATE chat_reports SET status='reviewed',reviewed_by=%s,reviewed_at=NOW() WHERE id=%s",(admin,report_id))
        else:
            q.execute("UPDATE chat_reports SET status=%s,reviewed_by=%s,reviewed_at=NOW() WHERE id=%s",(action,admin,report_id))
    return {"ok":True,"status":"reviewed" if action.startswith("mute_") else action}

@app.websocket("/ws/chat")
async def chat_websocket(websocket:WebSocket):
    await websocket.accept(); uid=None
    try:
        auth=await websocket.receive_json(); raw=str(auth.get("init_data") or "")
        if not raw: await websocket.close(code=4401); return
        user=verify_init_data(raw); uid=int(user["id"]); ensure_user(user)
        await websocket.send_json({"type":"ready"}); chat_connections.active.setdefault(uid,set()).add(websocket)
        while True:
            payload=await websocket.receive_json()
            if payload.get("type")=="ping": await websocket.send_json({"type":"pong"})
    except WebSocketDisconnect: pass
    except Exception as exc: print("ALASKA CHAT websocket closed:",exc)
    finally:
        if uid is not None: chat_connections.disconnect(uid,websocket)
