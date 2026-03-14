import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from dotenv import load_dotenv

load_dotenv(".env")

# from bot import setup_bot, handle_webhook_update
# from trade import run_trading_cycle, check_fills
# from wallet import My_Wallet
# from utils import load_config

config = None
_wallet = None
# TOKEN = os.getenv("TELEGRAM_TOKEN")


def get_wallet() -> My_Wallet:
    """서버 시작 시가 아닌 실제 호출 시점에 초기화 (lazy init)"""
    global _wallet, config
    if _wallet is None:
        wallet_cfg = config.get("wallet")
        address = os.getenv(wallet_cfg["address"])
        private_key = os.getenv(wallet_cfg["private_key"])

        # 환경변수 누락 체크
        if not address or not private_key:
            raise RuntimeError(
                f"Wallet env vars missing: "
                f"address={'OK' if address else 'MISSING'}, "
                f"key={'OK' if private_key else 'MISSING'}"
            )

        _wallet = My_Wallet(address, private_key)
    return _wallet


@asynccontextmanager
async def lifespan(app: FastAPI):
    """서버 시작 시 wallet은 초기화하지 않음. Bot만 준비."""
    global config
    try:
        from utils import load_config
        from bot import setup_bot
        config = load_config()
        await setup_bot()
        print("✅ Server started.")
    except Exception as e:
        print(f"❌ Startup error: {e}")
        raise   # 에러를 다시 던져서 로그에 실제 원인 표시
    yield
    
    try:
        from bot import application
        if application:
            await application.stop()
            await application.shutdown()
    except Exception:
        pass

    # Bot만 초기화 (Hyperliquid API 호출 없음)
    await setup_bot()
    print("✅ Server started. Wallet will init on first request.")
    yield

    from bot import application
    if application:
        await application.stop()
        await application.shutdown()


app = FastAPI(lifespan=lifespan)


@app.post(f"/webhook")
async def webhook(request: Request):
    data = await request.json()
    await handle_webhook_update(data)
    return {"ok": True}


@app.post("/trade")
async def trade():
    wallet = get_wallet()   # ← 여기서 처음 초기화
    await run_trading_cycle(wallet, config)
    return {"ok": True}


@app.post("/check-fills")
async def fills():
    wallet = get_wallet()
    await check_fills(wallet, config)
    return {"ok": True}


@app.get("/health")
async def health():
    return {

        "status": "ok",

        "TELEGRAM_TOKEN": "SET" if os.getenv("TELEGRAM_TOKEN") else "MISSING",

        "TELEGRAM_CHANNEL_ID": "SET" if os.getenv("TELEGRAM_CHANNEL_ID") else "MISSING",

    }
