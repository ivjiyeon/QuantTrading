import os
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from dotenv import load_dotenv

load_dotenv("/secrets/.env", override=False)

config = None
_wallet = None

def get_wallet():
    global _wallet, config
    if _wallet is None:
        from wallet import My_Wallet
        from bot import set_wallet

        wallet_cfg = config.get("wallet")
        address = os.getenv(wallet_cfg["address"])
        private_key = os.getenv(wallet_cfg["private_key"])
        if not address or not private_key:
            raise RuntimeError(
                f"Wallet env vars missing: "
                f"address={'OK' if address else 'MISSING'}, "
                f"key={'OK' if private_key else 'MISSING'}"
            )
        _wallet = My_Wallet(address, private_key)
        set_wallet(_wallet)
    return _wallet


@asynccontextmanager
async def lifespan(app: FastAPI):
    global config
    try:
        from utils import load_config
        from bot import setup_bot
        config = load_config()
        get_wallet()
        await setup_bot()
        print("✅ Server started.")
    except Exception as e:
        print(f"❌ Startup error: {e}")
        import traceback
        traceback.print_exc()
        raise
    yield  # ← yield는 딱 1개
    try:
        from bot import application
        if application:
            await application.stop()
            await application.shutdown()
    except Exception:
        pass


app = FastAPI(lifespan=lifespan)


@app.post("/webhook")
async def webhook(request: Request):
    from bot import handle_webhook_update
    data = await request.json()
    wallet = get_wallet()
    await handle_webhook_update(data)
    return {"ok": True}


@app.post("/trade")
async def trade():
    from trade import run_trading_cycle
    wallet = get_wallet()
    await run_trading_cycle(wallet, config)
    return {"ok": True}


@app.post("/check-fills")
async def fills():
    from trade import check_fills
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
