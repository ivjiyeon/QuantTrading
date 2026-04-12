import os
import time
import pandas_ta as ta
import pandas as pd
import asyncio
from datetime import datetime, timezone, timedelta
from typing import Dict, Any, List
from types import SimpleNamespace

from bot import send_telegram_message
from download_data import BinanceClient
from utils import load_config
from wallet import My_Wallet
from notion import log_to_database
from hyperliquid.info import Info
from hyperliquid.utils import constants
from state import load_state, save_state, DEFAULT_STATE
from dotenv import load_dotenv

load_dotenv()

# ── 파라미터 (원본과 동일) ────────────────────────────────────────────
PARAMS = SimpleNamespace(
    print_log=False,
    ema_period_4h_base=200,
    ema_period_4h_signal=20,
    adx_threshold_long=30,
    bb_period=20,
    bb_dev=2.0,
    rsi_long_entry=25,
    rsi_period=14,
    kc_period=20,
    kc_mult=1.5,
    sqz_duration=7,
    vol_period=20,
    vol_mult=1.5,
    atr_period=14,
    atr_sl_long=2.5,
    atr_sl_short=2.0,
    atr_trail_long=5.5,
    atr_trail_short=3.0,
    rsi_short_entry=65,
    adx_threshold_short=25,
)


def fetch_indicators(client: BinanceClient, coin="BTCUSDT", interval="15m", limit=250):
    """원본 fetch_indicators와 동일한 로직"""
    interval_ms_map = {"15m": 15 * 60 * 1000, "4h": 4 * 60 * 60 * 1000}
    ms_per_candle = interval_ms_map.get(interval, 15 * 60 * 1000)
    end_time = int(time.time() * 1000)
    start_time = end_time - (int(limit) * int(ms_per_candle))

    data = client.getHistoricalData(coin, interval, int(start_time), int(end_time))
    df = client.getDataFrame(data)

    if interval == "15m":
        df["rsi_14"] = ta.rsi(df["close"], length=PARAMS.rsi_period)
        df["atr_14"] = ta.atr(df["high"], df["low"], df["close"], length=PARAMS.atr_period)
        macd_df = ta.macd(df["close"])
        df["macd"] = macd_df.iloc[:, 0]
        df["macd_signal"] = macd_df.iloc[:, 2]
        df["vol_sma"] = df["volume"].rolling(window=PARAMS.vol_period).mean()
        df["bb_mid"] = df["close"].rolling(window=PARAMS.bb_period).mean()
        df["bb_std"] = df["close"].rolling(window=PARAMS.bb_period).std(ddof=0)
        df["bb_top"] = df["bb_mid"] + PARAMS.bb_dev * df["bb_std"]
        df["bb_bot"] = df["bb_mid"] - PARAMS.bb_dev * df["bb_std"]
        df["kc_mid"] = df["close"].ewm(span=PARAMS.kc_period, adjust=False).mean()
        df["kc_top"] = df["kc_mid"] + (PARAMS.kc_mult * df["atr_14"])
        df["kc_bot"] = df["kc_mid"] - (PARAMS.kc_mult * df["atr_14"])

    elif interval == "4h":
        adx_df = ta.adx(df["high"], df["low"], df["close"], length=14)
        df["adx_14"] = adx_df.iloc[:, 0]
        df["ema_200"] = ta.ema(df["close"], length=PARAMS.ema_period_4h_base)
        df["ema_20"] = ta.ema(df["close"], length=PARAMS.ema_period_4h_signal)
        df["macd"] = ta.macd(df["close"]).iloc[:, 0]

    return df


async def send_order_message(order_result, coin, direction, size, price, leverage_value=0, stop_price=0):
    message = "## Strategy Wallet Order Information ##\n"
    if order_result["status"] == "ok":
        message += f"Market Order: {coin}\n"
        message += f"Direction: {direction}\n"
        if leverage_value:
            message += f"Leverage: {leverage_value}X\n"
        message += f"Size: {size}\nPrice: {price}\n"
        if stop_price:
            message += f"💥 Stop Price: {stop_price}\n"
        message += str(order_result["response"])
    else:
        message += f"Market order failed to {direction} {coin} position with size {size} on price {price}"
    await send_telegram_message(message)
    print(message)


# ── 1분마다 호출: /check-fills 엔드포인트 ────────────────────────────
async def check_fills(my_wallet: My_Wallet, config: dict):
    """
    Cloud Scheduler가 1분마다 호출.
    체결 내역 확인 후 Notion에 기록.
    """
    state = await load_state()
    last_timestamp = state.get("last_timestamp", int(time.time() * 1000))
    
    if last_timestamp is None:
        last_timestamp = int(time.time() * 1000)
        
    notion = config.get("notion")
    db_id = os.getenv(notion["db_id"])

    try:
        new_fills: List[Dict] = my_wallet.get_filled_history(last_timestamp)
        if not new_fills:
            print("no new fills")
            return

        for fill in new_fills:
            coin = fill["coin"]
            direction = "Long" if fill["side"] == "B" else "Short"
            price = float(fill["px"])
            size = float(fill["sz"])
            pnl = float(fill["closedPnl"])
            percentage_pnl = (
                pnl / (my_wallet.asset - pnl) * 100 # * my_wallet.leverage.get(fill['coin'], 10)
                if "Open" not in fill["dir"] else 0
            )
            fee = float(fill["fee"])
            timestamp = int(fill["time"])
            print(coin)
            await log_to_database(db_id, coin, fill["dir"], direction, price, size, pnl, percentage_pnl, fee, timestamp)

            # 포지션이 청산됐으면 상태 초기화
            if "Close" in fill["dir"]:
                await save_state({
                    "in_position": False,
                    "position_side": None,
                    "position_size": 0.0,
                    "entry_price": 0.0,
                    "trail_stop": 0.0,
                    "highest_high": 0.0,
                    "lowest_low": 0.0,
                })
                # await send_telegram_message(
                #     f"💥 포지션 청산\n{coin} {direction}\n체결가: {price}\nPnL: ${pnl:.2f}"
                # )

        last_timestamp = max(f["time"] for f in new_fills) + 1
        await save_state({"last_timestamp": last_timestamp})

    except Exception as e:
        print(f"Error in check_fills: {e}")


# ── 15분마다 호출: /trade 엔드포인트 ─────────────────────────────────
async def run_trading_cycle(my_wallet: My_Wallet, config: dict):
    """
    Cloud Scheduler가 15분마다 호출.
    Firestore에서 상태 로드 → 트레이딩 로직 실행 → 상태 저장.
    """
    await check_fills(my_wallet, config)

    state = await load_state()

    # if not state.get("trading_enabled", True):
    #     print("Trading disabled, skipping cycle")
    #     return

    coin = "BTC"
    asset_percentage = 0.95
    leverage = 10

    # Firestore에서 포지션 상태 복원
    in_position = state["in_position"]
    position_side = state["position_side"]
    position_size = state["position_size"]
    entry_price = state["entry_price"]
    trail_stop = state["trail_stop"]
    highest_high = state["highest_high"]
    leverage_value = state["leverage_value"]
    lowest_low = state["lowest_low"]
    sl_oid = state["sl_oid"]
    my_wallet.current_sl_oid = sl_oid

    try:
        info = Info(constants.MAINNET_API_URL, skip_ws=True)
        meta = info.meta()
        sz_decimals = {a["name"]: a["szDecimals"] for a in meta["universe"]}

        time.sleep(15)

        client = BinanceClient(futures=True)
        df_15m = None
        while df_15m is None or df_15m.iloc[-1].name + timedelta(minutes=15) < datetime.now():
            df_15m = fetch_indicators(client, coin + "USDT", "15m", 200)
        df_4h = None
        while df_4h is None or df_4h.iloc[-1].name + timedelta(hours=4) < datetime.now():
            df_4h = fetch_indicators(client, coin + "USDT", "4h", 1000)

        curr_15m = df_15m.iloc[-1]
        prev_15m = df_15m.iloc[-2]
        prev_prev_15m = df_15m.iloc[-3]
        prev_4h = df_4h.iloc[-2]
        prev_prev_4h = df_4h.iloc[-3]
        curr_price = curr_15m["close"]

        print(f"[STATUS]\n curr_price={curr_price}\n adx_4h: {prev_4h['adx_14']}\n close_4h: {prev_4h['close']}\n ema_4h: {prev_4h['ema_200']}\n rsi_15m: {prev_15m['rsi_14']}\n macd_signal_15m: {prev_15m['macd_signal']}\n macd_15m: {prev_15m['macd']}")

        if not in_position:
            my_wallet.update_user_state()

            macro_uptrend = (
                (prev_4h["adx_14"] > PARAMS.adx_threshold_long)
                and (prev_4h["adx_14"] > prev_prev_4h["adx_14"])
                and (prev_4h["ema_20"] > prev_4h["ema_200"])
            )
            if macro_uptrend:
                print("---macro_uptrend---")
                print(f"adx_14: {prev_4h["adx_14"]} > prev adx_14: {prev_prev_4h["adx_14"]}")
                print(f"uptrend ema20: {prev_4h["ema_20"]} > {prev_4h["ema_200"]}")
            
            vol_climax = (
                (prev_15m["volume"] > prev_prev_15m["vol_sma"] * PARAMS.vol_mult)
                or (prev_prev_15m["volume"] > df_15m["vol_sma"].iloc[-4] * PARAMS.vol_mult)
            )
            if vol_climax:
                print("---vol_climax---")
                print(f"vol: {prev_15m["volume"]} > prev vol: {prev_prev_15m["vol_sma"] * PARAMS.vol_mult}")

            # A엔진: 딥 디핑
            trigger_A_dip = (
                (prev_15m["close"] < prev_15m["bb_bot"])
                and (prev_15m["rsi_14"] < PARAMS.rsi_long_entry)
                and (prev_4h["macd"] > 0)
            )
            if trigger_A_dip:
                print("---trigger_A_dip---")
                print(f"close price: {prev_15m["close"]} < bb_bot: {prev_15m["bb_bot"]}")
                print(f"rsi_15m: {prev_15m["rsi_14"]} < {PARAMS.rsi_long_entry}")
                print(f"4h macd: {prev_4h["macd"]} > 0")

            # B엔진: 스퀴즈 폭발
            sqz_count = sum(
                1 for i in range(-11, -1)
                if df_15m["bb_top"].iloc[i] < df_15m["kc_top"].iloc[i]
                and df_15m["bb_bot"].iloc[i] > df_15m["kc_bot"].iloc[i]
            )
            trigger_B_sqz = (
                (sqz_count >= PARAMS.sqz_duration)
                and (prev_15m["close"] > prev_15m["bb_top"])
            )
            if trigger_B_sqz:
                print("---trigger_B_sqz---")
                print(f"sqz_count: {sqz_count}")
                print(f"close price: {prev_15m["close"]} > {prev_15m["bb_top"]}")

            # 🟢 롱 진입
            if macro_uptrend and vol_climax and (trigger_A_dip or trigger_B_sqz):
                in_position = True
                position_side = "LONG"
                entry_price = curr_price
                highest_high = entry_price
                trail_stop = round(entry_price - (curr_15m["atr_14"] * PARAMS.atr_sl_long), 5 - sz_decimals[coin])
                position_size = round(
                    leverage_value * asset_percentage * float(my_wallet.asset) / curr_price, sz_decimals[coin]
                )

                order_result = my_wallet.send_market_order(coin, True, position_size)
                await send_order_message(order_result, coin, "LONG", position_size, entry_price, leverage_value, trail_stop)
                order_result = my_wallet.send_stop_loss_order(coin, False, position_size, trail_stop)
                await send_order_message(order_result, coin, "LONG", position_size, entry_price, leverage_value, trail_stop)
                sl_oid = my_wallet.current_sl_oid

            # 🔴 숏 진입
            elif (
                prev_4h["adx_14"] > PARAMS.adx_threshold_short
                and prev_4h["close"] < prev_4h["ema_200"]
                and prev_15m["rsi_14"] > PARAMS.rsi_short_entry
                and prev_prev_15m["macd"] > prev_prev_15m["macd_signal"]
                and prev_15m["macd"] < prev_15m["macd_signal"]
            ):
                in_position = True
                position_side = "SHORT"
                entry_price = curr_price
                lowest_low = entry_price
                trail_stop = round(entry_price + (curr_15m["atr_14"] * PARAMS.atr_sl_short), 5 - sz_decimals[coin])
                position_size = round(
                    leverage_value * asset_percentage * float(my_wallet.asset) / curr_price, sz_decimals[coin]
                )

                order_result = my_wallet.send_market_order(coin, False, position_size)
                await send_order_message(order_result, coin, "SHORT", position_size, entry_price, leverage_value, trail_stop)
                order_result = my_wallet.send_stop_loss_order(coin, True, position_size, trail_stop)
                await send_order_message(order_result, coin, "SHORT", position_size, entry_price, leverage_value, trail_stop)
                sl_oid = my_wallet.current_sl_oid

            # else:
            #     print("Condition not matched, waiting for next 15m..")

        else:
            # 💥 포지션 중: 트레일링 스탑 업데이트
            if position_side == "LONG":
                if curr_price > highest_high:
                    highest_high = curr_price
                    new_trail = round(highest_high - (curr_15m["atr_14"] * PARAMS.atr_trail_long), 5 - sz_decimals[coin])
                    if new_trail > trail_stop:
                        trail_stop = new_trail
                        order_result = my_wallet.modify_stop_loss_order(coin, False, position_size, trail_stop)
                        sl_oid = my_wallet.current_sl_oid
                        await send_order_message(order_result, coin, position_side, position_size, entry_price, leverage, trail_stop)

            elif position_side == "SHORT":
                if curr_price < lowest_low:
                    lowest_low = curr_price
                    new_trail = round(lowest_low + (curr_15m["atr_14"] * PARAMS.atr_trail_short), 5 - sz_decimals[coin])
                    if new_trail < trail_stop:
                        trail_stop = new_trail
                        order_result = my_wallet.modify_stop_loss_order(coin, True, position_size, trail_stop)
                        sl_oid = my_wallet.current_sl_oid
                        await send_order_message(order_result, coin, position_side, position_size, entry_price, leverage, trail_stop)

    except Exception as e:
        print(f"Error in run_trading_cycle: {e}")
        await send_telegram_message(f"⚠️ Trading error: {e}")

    finally:
        my_wallet.update_user_state()
        if coin not in my_wallet.positions:
            in_position = False
            position_side = None
            position_size = 0.0
            entry_price = 0.0
            trail_stop = 0.0
            highest_high = 0.0
            lowest_low = 0.0
            sl_oid = 0

        # 항상 최신 상태를 Firestore에 저장
        await save_state({
            "in_position": in_position,
            "position_side": position_side,
            "position_size": position_size,
            "entry_price": entry_price,
            "trail_stop": trail_stop,
            "highest_high": highest_high,
            "lowest_low": lowest_low,
            "sl_oid": sl_oid,
        })

