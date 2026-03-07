import os
from google.cloud import firestore

db = firestore.AsyncClient()
TRADING_DOC = "state/trading"

DEFAULT_STATE = {
    "in_position": False,
    "position_side": None,
    "position_size": 0.0,
    "entry_price": 0.0,
    "trail_stop": 0.0,
    "highest_high": 0.0,
    "lowest_low": 0.0,
    "last_timestamp": 0,
    "trading_enabled": True,
}

async def load_state() -> dict:
    doc = await db.document(TRADING_DOC).get()
    if doc.exists:
        return {**DEFAULT_STATE, **doc.to_dict()}
    return DEFAULT_STATE.copy()

async def save_state(state: dict):
    await db.document(TRADING_DOC).set(state, merge=True)
