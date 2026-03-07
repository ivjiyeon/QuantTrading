import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from dotenv import load_dotenv

load_dotenv()

from bot import setup_bot, handle_webhook_update
from trade import run_trading_cycle, check_fills
from wallet import My_Wallet
from utils import load_config

config = None
my_wallet = None
TOKEN = os.getenv("TELEGRAM_TOKEN")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """서버 시작 시 wallet/bot 초기화, 종료 시 cleanup"""
    global config, my_wallet
    config = load_config()
    wallet_cfg = config.get("wallet")
    my_wallet = My_Wallet(
        os.getenv(wallet_cfg["address"]),
        os.getenv(wallet_cfg["private_key"])
    )
    from bot import setup_bot
    await setup_bot(my_wallet)
    yield
    from bot import application
    if application:
        await application.stop()
        await application.shutdown()


app = FastAPI(lifespan=lifespan)


# ── Telegram Webhook 수신 ─────────────────────────────────────────────
@app.post(f"/webhook/{TOKEN}")
async def webhook(request: Request):
    data = await request.json()
    await handle_webhook_update(data)
    return {"ok": True}


# ── 트레이딩 로직 (Cloud Scheduler: */15 * * * *) ─────────────────────
@app.post("/trade")
async def trade():
    await run_trading_cycle(my_wallet, config)
    return {"ok": True}


# ── 체결 확인 & Notion 기록 (Cloud Scheduler: * * * * *) ─────────────
@app.post("/check-fills")
async def fills():
    await check_fills(my_wallet, config)
    return {"ok": True}


# ── 헬스체크 ─────────────────────────────────────────────────────────
@app.get("/health")
async def health():
    return {"status": "ok"}
