import os, json, hmac, hashlib, urllib.parse
from dotenv import load_dotenv
load_dotenv()
from datetime import datetime, timezone, date
from typing import Optional
import psycopg2
from psycopg2.extras import RealDictCursor
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
DATABASE_URL = os.getenv("DATABASE_URL", "")
ADMIN_IDS = {int(x.strip()) for x in os.getenv("ADMIN_IDS", "").split(",") if x.strip().isdigit()}
TELEGRAM_CHANNEL = os.getenv("TELEGRAM_CHANNEL", "")
ORIGINS = [x.strip() for x in os.getenv("FRONTEND_ORIGIN", "*").split(",") if x.strip()]
app = FastAPI(title="ALASKA GIFTS API", version="1.0.0")
app.add_middleware(CORSMiddleware, allow_origins=ORIGINS or ["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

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
          cases_opened BIGINT NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS ledger(
          id BIGSERIAL PRIMARY KEY, tg_id BIGINT NOT NULL REFERENCES users(tg_id),
          amount BIGINT NOT NULL, reason TEXT NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS gifts(
          id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL, emoji TEXT NOT NULL DEFAULT '🎁',
          rarity TEXT NOT NULL DEFAULT 'common', virtual_value BIGINT NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS cases(
          id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
          price BIGINT NOT NULL CHECK(price >= 0), emoji TEXT NOT NULL DEFAULT '🎁', active BOOLEAN NOT NULL DEFAULT TRUE
        );
        CREATE TABLE IF NOT EXISTS case_rewards(
          case_id BIGINT REFERENCES cases(id) ON DELETE CASCADE,
          gift_id BIGINT REFERENCES gifts(id) ON DELETE CASCADE,
          weight INTEGER NOT NULL CHECK(weight > 0), PRIMARY KEY(case_id,gift_id)
        );
        CREATE TABLE IF NOT EXISTS inventory(
          id BIGSERIAL PRIMARY KEY, tg_id BIGINT REFERENCES users(tg_id),
          gift_id BIGINT REFERENCES gifts(id), acquired_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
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
        """)
        q.execute("SELECT COUNT(*) AS n FROM gifts")
        if q.fetchone()["n"] == 0:
            q.executemany("INSERT INTO gifts(name,emoji,rarity,virtual_value) VALUES(%s,%s,%s,%s)", [
              ("Мишка","🧸","common",100),("Сердце","❤️","common",120),("Роза","🌹","rare",250),
              ("Алмаз","💎","epic",600),("Корона","👑","legendary",1200)])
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
    return verify_init_data(authorization[4:])

def ensure_user(u):
    uid=int(u["id"])
    with db() as c, c.cursor() as q:
        q.execute("""INSERT INTO users(tg_id,username,first_name) VALUES(%s,%s,%s)
          ON CONFLICT(tg_id) DO UPDATE SET username=EXCLUDED.username,first_name=EXCLUDED.first_name""",
          (uid,u.get("username"),u.get("first_name","")))
        q.execute("SELECT * FROM users WHERE tg_id=%s",(uid,))
        return q.fetchone()

@app.get("/health")
def health():
    return {"ok":True,"service":"ALASKA GIFTS"}

@app.get("/api/bootstrap")
def bootstrap(authorization: Optional[str]=Header(None)):
    u=current_user(authorization); me=ensure_user(u); uid=int(u["id"])
    with db() as c, c.cursor() as q:
        q.execute("SELECT id,name,description,price,emoji FROM cases WHERE active=TRUE ORDER BY price")
        cases=q.fetchall()
        q.execute("""SELECT t.*, (tc.tg_id IS NOT NULL OR dc.tg_id IS NOT NULL) AS claimed FROM tasks t
          LEFT JOIN task_claims tc ON tc.task_id=t.id AND tc.tg_id=%s AND t.kind<>'daily'
          LEFT JOIN daily_task_claims dc ON dc.task_id=t.id AND dc.tg_id=%s AND dc.claim_date=CURRENT_DATE AND t.kind='daily'
          WHERE t.active=TRUE ORDER BY t.id""",(uid,uid))
        tasks=q.fetchall()
        q.execute("""SELECT i.id,g.name,g.emoji,g.rarity,g.virtual_value,i.acquired_at
          FROM inventory i JOIN gifts g ON g.id=i.gift_id WHERE i.tg_id=%s ORDER BY i.acquired_at DESC LIMIT 100""",(uid,))
        inventory=q.fetchall()
        q.execute("SELECT COUNT(*) AS n FROM inventory WHERE tg_id=%s",(uid,)); gift_count=q.fetchone()["n"]
        q.execute("SELECT COUNT(*) AS n FROM case_history WHERE tg_id=%s",(uid,)); opens=q.fetchone()["n"]
        q.execute("SELECT tg_id,username,first_name,balance,cases_opened FROM users ORDER BY balance DESC LIMIT 10")
        top=q.fetchall()
    return {"user":{"id":uid,"name":me["first_name"],"username":me["username"],"balance":me["balance"],
      "best_gift_value":me["best_gift_value"],"cases_opened":opens,"gift_count":gift_count,"is_admin":uid in ADMIN_IDS},
      "cases":cases,"tasks":tasks,"inventory":inventory,"rating":top}

@app.post("/api/cases/{case_id}/open")
def open_case(case_id:int, authorization: Optional[str]=Header(None)):
    u=current_user(authorization); me=ensure_user(u); uid=int(u["id"])
    with db() as c, c.cursor() as q:
        q.execute("SELECT * FROM cases WHERE id=%s AND active=TRUE FOR UPDATE",(case_id,)); case=q.fetchone()
        if not case: raise HTTPException(404,"Кейс не найден")
        q.execute("SELECT balance FROM users WHERE tg_id=%s FOR UPDATE",(uid,)); balance=q.fetchone()["balance"]
        if balance < case["price"]: raise HTTPException(400,"Недостаточно AC")
        q.execute("""SELECT g.id,g.name,g.emoji,g.rarity,g.virtual_value,cr.weight
          FROM case_rewards cr JOIN gifts g ON g.id=cr.gift_id WHERE cr.case_id=%s""",(case_id,))
        rewards=q.fetchall()
        if not rewards: raise HTTPException(409,"В кейсе пока нет подарков")
        import random
        gift=random.choices(rewards,weights=[x["weight"] for x in rewards],k=1)[0]
        q.execute("UPDATE users SET balance=balance-%s,cases_opened=cases_opened+1,best_gift_value=GREATEST(best_gift_value,%s) WHERE tg_id=%s",
                  (case["price"],gift["virtual_value"],uid))
        q.execute("INSERT INTO ledger(tg_id,amount,reason) VALUES(%s,%s,%s)",(uid,-case["price"],"Открытие кейса"))
        q.execute("INSERT INTO inventory(tg_id,gift_id) VALUES(%s,%s)",(uid,gift["id"]))
        q.execute("INSERT INTO case_history(tg_id,case_id,gift_id,result) VALUES(%s,%s,%s,'gift')",(uid,case_id,gift["id"]))
    return {"ok":True,"gift":{k:gift[k] for k in ("id","name","emoji","rarity","virtual_value")},"balance":balance-case["price"]}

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

class BalanceChange(BaseModel):
    user_id:int
    amount:int=Field(ne=0,ge=-1000000,le=1000000)
    reason:str=Field(default="Начисление администратора",max_length=120)

@app.post("/api/admin/balance")
def admin_balance(body:BalanceChange, authorization:Optional[str]=Header(None)):
    u=current_user(authorization); admin=int(u["id"])
    if admin not in ADMIN_IDS: raise HTTPException(403,"Доступ запрещён")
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
        q.execute("SELECT tg_id,username,first_name,balance,cases_opened,created_at FROM users ORDER BY created_at DESC LIMIT 200")
        return {"users":q.fetchall()}
