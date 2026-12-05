# ALASKA GIFTS

Telegram Mini App for collecting virtual gifts with free virtual currency (AC).

## Stack
- Frontend: React + TypeScript + Vite
- Backend: FastAPI + PostgreSQL
- Telegram bot: aiogram 3
- Hosting: Railway

## Local development
1. Copy `.env.example` to `.env` and fill in the values.
2. Install backend dependencies: `pip install -r requirements.txt`
3. Run API: `uvicorn backend.app:app --reload`
4. In another terminal, run the bot: `python -m backend.bot`
5. Frontend: `cd frontend && npm install && npm run dev`

## Railway
Deploy the repository as a Python API service with start command:
`uvicorn backend.app:app --host 0.0.0.0 --port $PORT`

Create a second Railway service from the same repository for the bot:
`python -m backend.bot`

Set `DATABASE_URL`, `BOT_TOKEN`, `ADMIN_IDS`, and `WEBAPP_URL` on both services. Build the frontend separately with `VITE_API_URL` pointing to the API public URL.

## Security
The API verifies Telegram Web App initData. Never expose `BOT_TOKEN` or database credentials in frontend variables. AC are non-transferable virtual points and have no cash value. Real-world gifts are handled separately through a transparent process, never as random case outcomes.
