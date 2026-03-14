import os
import asyncio
import threading
from telegram import (
	Update,
	User,
	InlineKeyboardButton,
	InlineKeyboardMarkup,
	BotCommand,
	MenuButtonCommands
)
from telegram.ext import (
	Application,
	ApplicationBuilder,
	CallbackContext,
	ContextTypes,
	CommandHandler,
	MessageHandler,
	CallbackQueryHandler,
	AIORateLimiter,
	filters
)
from telegram.error import NetworkError, TimedOut
# from telegram.constants import ParseMode, ChatAction
from wallet import My_Wallet
from dotenv import load_dotenv

load_dotenv("/secrets/.env")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHANNEL_ID = os.getenv("TELEGRAM_CHANNEL_ID")
HELP_MESSAGE = """Commands:
⚪ /get_my_balance – Show my balance
⚪ /get_my_positions – Show my positions
⚪ /switch_on – Start copy trading
⚪ /switch_off – End copy trading
⚪ /set_leverage – Set Leverage
⚪ /help – Show help
"""


async def post_init():
	await application.bot.set_my_commands([
		BotCommand("/get_my_balance", "Show my balance"),
		BotCommand("/get_my_positions", "Show my positions"),
		BotCommand("/set_leverage", "Set leverage"),
		BotCommand("/switch_on", "Start copy trading"),
		BotCommand("/switch_off", "End copy trading"),
		BotCommand("/help", "Show help message"),
		# BotCommand("/send_msg", "Send Telegram Message")
	])

def send_telegram_message(message):
	try:
		asyncio.run_coroutine_threadsafe(
			application.bot.send_message(chat_id=TELEGRAM_CHANNEL_ID, text=message),
			bot_event_loop
		)
	except Exception as e:
		print(f"Error sending Telegram message: {e}")

async def start_handle(update: Update, context: CallbackContext):
	# await register_user_if_not_exists(update, context, update.message.from_user)
	# user_id = update.message.from_user.id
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
		[
			InlineKeyboardButton("SetLeverage", callback_data="set_leverage"),
		],
	]
	reply_markup = InlineKeyboardMarkup(keyboard)
	msg = update.callback_query.message if update.callback_query else update.message
	await msg.reply_text(HELP_MESSAGE, reply_markup=reply_markup)

async def get_my_balance_handle(update: Update, context: ContextTypes.DEFAULT_TYPE):
	wallet.update_user_state()
	msg = update.callback_query.message if update.callback_query else update.message
	await msg.reply_text(wallet.asset)

async def get_my_positions_handle(update: Update, context: ContextTypes.DEFAULT_TYPE):
	wallet.update_user_state()
	msg = update.callback_query.message if update.callback_query else update.message
	await msg.reply_text(wallet.positions)

async def switch_on_handle(update: Update, context: ContextTypes.DEFAULT_TYPE, value=True):
	await set_trade_mode(update, value)

async def switch_off_handle(update: Update, context: ContextTypes.DEFAULT_TYPE, value=False):
	await set_trade_mode(update, value)

async def set_trade_mode(update, value):
	mod = "ON" if value else "OFF"
	try:
		wallet.set_mode(value)
		message = f"Wallet trade mode is {mod}"
		msg = update.callback_query.message if update.callback_query else update.message
		await msg.reply_text(message)
	except ValueError:
		msg = update.callback_query.message if update.callback_query else update.message
		await msg.reply_text(f"Failed to switch {mod} Walllet trade mode")

async def set_leverage_handle(update: Update, context: CallbackContext, value=None):
	if value is None:        
		msg = update.callback_query.message if update.callback_query else update.message
		await msg.reply_text("Please reply with the target leverage")
		context.user_data['awaiting'] = 'set_leverage'
		return
	try:
		print(f"new leverage: {value}")
		wallet.update_leverage('BTC', int(value))
		message = f"Wallet leverage set to {value}"
		msg = update.callback_query.message if update.callback_query else update.message
		await msg.reply_text(message)
	except ValueError:
		msg = update.callback_query.message if update.callback_query else update.message
		await msg.reply_text("Invalid value. Usage: Reply with a number (e.g., 0.6)")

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
		command = context.user_data.pop('command')
		handler_func = command_map.get(command)
		if handler_func:
			await handler_func(update, context)
	elif data in command_map:
		await command_map[data](update, context)

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
	if 'awaiting' in context.user_data:
		command = context.user_data.pop('awaiting')
		command_map = {
			"set_leverage": set_leverage_handle,
		}
		if command in command_map:
			await command_map[command](update, context, value=update.message.text)

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    """Log errors and auto-restart polling on network issues"""
    error = context.error
    
    if isinstance(error, (NetworkError, TimedOut)):
        print(f"Network error (will auto-recover): {error}")
        # Wait a bit then let PTB retry automatically
        await asyncio.sleep(5)
        return
    
    # For all other errors
    print(f"Unhandled error: {error}")
    if update:
        try:
            await update.effective_message.reply_text("Bot error — restarting...")
        except:
            pass

def add_all_handlers():
	application.add_handler(CommandHandler("start", start_handle))
	application.add_handler(CommandHandler("help", help_handle))
	application.add_handler(CommandHandler("get_my_balance", get_my_balance_handle))
	application.add_handler(CommandHandler("get_my_positions", get_my_positions_handle))
	application.add_handler(CommandHandler("switch_on", switch_on_handle))
	application.add_handler(CommandHandler("switch_off", switch_off_handle))  
	application.add_handler(CommandHandler("set_leverage", set_leverage_handle)) 
	# application.add_handler(CommandHandler("send_msg", send_msg_handle)) 
	application.add_handler(CallbackQueryHandler(callback_query_handler))
	application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
	application.add_error_handler(error_handler)
	
async def keep_alive_silent():
	while True:
		await asyncio.sleep(600)  # 15 minutes
		try:
			await application.bot.get_me()  # Silent API call to keep connection alive
		except Exception as e:
			print(f"Silent keep-alive error: {e}")

async def start_bot():
	global application, bot_event_loop
	application = Application.builder().token(TELEGRAM_TOKEN).build()
	# application.run_polling(drop_pending_updates=True, close_loop=False) 
	add_all_handlers()
	
	print("Starting Telegram bot polling...")
	await application.initialize()
	await application.start()
	await post_init()
	
	while True:
		# Start Telegram Bot
		try:
			await application.updater.start_polling(
				timeout=30,
				drop_pending_updates=True,
				poll_interval=1.0,
				bootstrap_retries=-1,
			)
			# Save the real running loop
			bot_event_loop = asyncio.get_running_loop()

			# Keep the async function alive forever
			await asyncio.Event().wait()
			# Start keep-alive task
			asyncio.create_task(keep_alive_silent())
			print("application started")
			break  # Exit retry loop if polling starts successfully
		except Exception as e:
			message = f"Polling error: {e}. Retrying in 5 seconds..."
			send_telegram_message(message)
			print(message)
			await asyncio.sleep(5)


def start_telegram_bot_thread(my_wallet: My_Wallet):
	global wallet
	wallet = my_wallet

	def start_thread_bot():
		asyncio.run(start_bot())
	thread = threading.Thread(target=start_thread_bot, daemon=True)
	thread.start()
	print("Telegram bot thread launched")
	return thread
