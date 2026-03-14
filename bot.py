import os
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand
from telegram.ext import (
    Application, CallbackContext, ContextTypes,
    CommandHandler, MessageHandler, CallbackQueryHandler, filters
)
from dotenv import load_dotenv

load_dotenv("/secrets/.env", override=False)

HELP_MESSAGE = """Commands:
⚪ /get_my_balance – Show my balance
⚪ /get_my_positions – Show my positions
⚪ /switch_on – Start copy trading
⚪ /switch_off – End copy trading
⚪ /set_leverage – Set Leverage
⚪ /help – Show help
"""

application: Application = None
channel_id: str = None

# ── wallet은 main.py에서 주입 ─────────────────────────────────────────
_wallet = None

def set_wallet(wallet):
    """main.py에서 wallet 초기화 후 주입 (circular import 방지)"""
    global _wallet
    _wallet = wallet

def get_wallet():
    if _wallet is None:
        raise ValueError("Wallet is not initialized yet!")
    return _wallet


# ── 채널 메시지 전송 ──────────────────────────────────────────────────
async def send_telegram_message(message: str):
    await application.bot.send_message(chat_id=channel_id, text=message)


# ── 핸들러 ───────────────────────────────────────────────────────────
async def start_handle(update: Update, context: CallbackContext):
    reply_text = "Welcome to Strategy Trading\n\n"
    reply_text += HELP_MESSAGE
    reply_text += "\nHappy Trading!"
    await update.message.reply_text(reply_text)

async def help_handle(update: Update, context: CallbackContext):
    keyboard = [
        [
            InlineKeyboardButton("SwitchOn", callback_data="switch_on"),
            InlineKeyboardButton("SwitchOff", callback_data="switch_off"),
        ],
        [
            InlineKeyboardButton("GetMyPositions", callback_data="get_my_positions"),
            InlineKeyboardButton("GetMyBalance", callback_data="get_my_balance"),
        ],
        [InlineKeyboardButton("SetLeverage", callback_data="set_leverage")],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    msg = update.callback_query.message if update.callback_query else update.message
    await msg.reply_text(HELP_MESSAGE, reply_markup=reply_markup)

async def get_my_balance_handle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    wallet = get_wallet()   # ← main에서 import 없이 bot 내부 함수 사용
    wallet.update_user_state()
    msg = update.callback_query.message if update.callback_query else update.message
    await msg.reply_text(str(wallet.asset))

async def get_my_positions_handle(update: Update, context: ContextTypes.DEFAULT_TYPE):
    wallet = get_wallet()
    wallet.update_user_state()
    msg = update.callback_query.message if update.callback_query else update.message
    await msg.reply_text(str(wallet.positions))

async def switch_on_handle(update: Update, context: ContextTypes.DEFAULT_TYPE, value=True):
    await set_trade_mode(update, value)

async def switch_off_handle(update: Update, context: ContextTypes.DEFAULT_TYPE, value=False):
    await set_trade_mode(update, value)

async def set_trade_mode(update, value):
    mod = "ON" if value else "OFF"
    try:
        wallet = get_wallet()   # ← 전역 wallet 변수 대신 함수로 가져옴
        wallet.set_mode(value)
        from state import save_state
        await save_state({"trading_enabled": value})
        message = f"Wallet trade mode is {mod}"
        msg = update.callback_query.message if update.callback_query else update.message
        await msg.reply_text(message)
    except Exception as e:
        msg = update.callback_query.message if update.callback_query else update.message
        await msg.reply_text(f"Failed to switch {mod}: {e}")

async def set_leverage_handle(update: Update, context: CallbackContext, value=None):
    if value is None:
        msg = update.callback_query.message if update.callback_query else update.message
        await msg.reply_text("Please reply with the target leverage")
        context.user_data["awaiting"] = "set_leverage"
        return
    try:
        wallet = get_wallet()
        wallet.update_leverage("BTC", int(value))
        from state import save_state
        await save_state({"leverage_value": value})
        msg = update.callback_query.message if update.callback_query else update.message
        await msg.reply_text(f"Wallet leverage set to {value}")
    except (ValueError, Exception) as e:
        msg = update.callback_query.message if update.callback_query else update.message
        await msg.reply_text(f"Invalid value: {e}")

async def callback_query_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    data = query.data
    command_map = {
        "help": help_handle,
        "get_my_balance": get_my_balance_handle,
        "get_my_positions": get_my_positions_handle,
        "switch_on": switch_on_handle,
        "switch_off": switch_off_handle,
        "set_leverage": set_leverage_handle,
    }
    if "command" in context.user_data:
        command = context.user_data.pop("command")
        handler_func = command_map.get(command)
        if handler_func:
            await handler_func(update, context)
    elif data in command_map:
        await command_map[data](update, context)

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if "awaiting" in context.user_data:
        command = context.user_data.pop("awaiting")
        command_map = {"set_leverage": set_leverage_handle}
        if command in command_map:
            await command_map[command](update, context, value=update.message.text)

def add_all_handlers():
    application.add_handler(CommandHandler("start", start_handle))
    application.add_handler(CommandHandler("help", help_handle))
    application.add_handler(CommandHandler("get_my_balance", get_my_balance_handle))
    application.add_handler(CommandHandler("get_my_positions", get_my_positions_handle))
    application.add_handler(CommandHandler("switch_on", switch_on_handle))
    application.add_handler(CommandHandler("switch_off", switch_off_handle))
    application.add_handler(CommandHandler("set_leverage", set_leverage_handle))
    application.add_handler(CallbackQueryHandler(callback_query_handler))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))


# ── 초기화 ───────────────────────────────────────────────────────────
async def setup_bot() -> Application:
    global application, channel_id
    from utils import load_config
    config = load_config()
    telegram_info = config.get("telegram")

    token = os.getenv(telegram_info["token"])
    channel_id = os.getenv(telegram_info["id"])

    if not token:
        raise RuntimeError("❌ TELEGRAM_TOKEN is missing!")

    application = Application.builder().token(token).build()
    add_all_handlers()
    await application.initialize()
    await application.start()
    await application.bot.set_my_commands([
        BotCommand("/get_my_balance", "Show my balance"),
        BotCommand("/get_my_positions", "Show my positions"),
        BotCommand("/set_leverage", "Set leverage"),
        BotCommand("/switch_on", "Start copy trading"),
        BotCommand("/switch_off", "End copy trading"),
        BotCommand("/help", "Show help message"),
    ])
    return application


async def handle_webhook_update(data: dict):
    update = Update.de_json(data, application.bot)
    await application.process_update(update)
