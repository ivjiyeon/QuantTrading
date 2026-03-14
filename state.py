import os
import time
from google.cloud import firestore

_db = None

def get_db():
    global _db
    if _db is None:
        _db = firestore.AsyncClient(project=os.environ["GOOGLE_CLOUD_PROJECT"])
    return _db

TRADING_DOC = "state/trading"

DEFAULT_STATE = {
    "in_position": False,
    "position_side": None,
    "position_size": 0.0,
    "entry_price": 0.0,
    "trail_stop": 0.0,
    "highest_high": 0.0,
    "lowest_low": 0.0,
    "last_timestamp": int(time.time()*1000),
    "leverage_value": 10,
    "trading_enabled": True,
}

async def load_state() -> dict:
    db = get_db()  
    doc = await db.document(TRADING_DOC).get()
    if doc.exists:
        return {**DEFAULT_STATE, **doc.to_dict()}
    return DEFAULT_STATE.copy()

async def save_state(state: dict):
    db = get_db()
    await db.document(TRADING_DOC).set(state, merge=True)
