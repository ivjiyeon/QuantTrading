import os
import time
import pandas_ta as ta
import pandas as pd
import asyncio
import threading
from datetime import datetime, timezone, timedelta
from bot import send_telegram_message, start_telegram_bot_thread
from download_data import BinanceClient
from utils import load_config
from wallet import My_Wallet
from typing import Dict, Any, List
from notion import log_to_database
from types import SimpleNamespace
from hyperliquid.info import Info
from hyperliquid.utils import constants
from dotenv import load_dotenv

load_dotenv("/secrets/.env")

POLL_INTERVAL = 30

class StrategyTrading():
	params = (
		('print_log', False),

		# [5번 로직] 매크로 필터 (ADX 가속도)
		('ema_period_4h_base', 200),
		('ema_period_4h_signal', 20),
		('adx_threshold_long', 30),

		# [3번 로직] 피바다 딥 디핑 (Buy the Blood)
		('bb_period', 20),
		('bb_dev', 2.0),
		('rsi_long_entry', 25),       # 30보다 더 보수적인 극단적 공포 수치 25 적용
		('rsi_period', 14),

		# [8번 로직] TTM 스퀴즈 (볼린저 밴드 & 켈트너 채널)
		('kc_period', 20),
		('kc_mult', 1.5),        # 켈트너 채널 승수
		('sqz_duration', 7),     # 최근 10캔들 중 최소 7캔들 이상 스퀴즈 상태였어야 함

		# [9번 로직] 거래량 클라이맥스 (세력 개입)
		('vol_period', 20),
		('vol_mult', 1.5),       # 평균 거래량 대비 2.5배 이상 폭발해야 인정

		# 공통 및 트레일링 스탑 (비대칭)
		('atr_period', 14),
		('atr_sl_long', 2.5),
		('atr_sl_short', 2.0),
		('atr_trail_long', 5.5), # 롱은 추세를 끝까지 발라먹기 위해 매우 넓게 설정
		('atr_trail_short', 3.0),

		# 숏 진입용 기존 로직 유지
		('rsi_short_entry', 65),
		('adx_threshold_short', 25),

		# # 파라미터
		# sl_mult = 2.0
		# trail_mult = 3.0
		# adx_threshold = 25
	)
	def __init__(self, my_wallet: My_Wallet):
		self.params = SimpleNamespace(**dict(self.__class__.params))
		self.my_wallet = my_wallet
		self.running = True
		# self.name = name
		
		notion = config.get("notion")
		self.db_id = os.getenv(notion['db_id'])

		self.info = Info(constants.MAINNET_API_URL, skip_ws=False)
		

	def start_thread_run(self):
		asyncio.run(self.worker())

	def start(self):		
		thread = threading.Thread(target=self.start_thread_run, daemon=True)
		thread.start()
		return thread

	def stop(self):
		self.running = False
			
	async def worker(self):
		print(f"Strategy thread STARTED")		
		
		last_timestamp = int(time.time()*1000)

		meta = self.info.meta()		
		# create a szDecimals map
		sz_decimals = {}
		for asset_info in meta["universe"]:
			sz_decimals[asset_info["name"]] = asset_info["szDecimals"]
				
		coin = 'BTC' 
		in_position = False
		position_side = None
		position_size = 0.0
		asset_percentage = 0.95
		entry_price = 0.0
		trail_stop = 0.0
		highest_high = 0.0
		lowest_low = 0.0
		leverage = 10
		
		client = BinanceClient(futures=True)
		df_4h = self.fetch_indicators(client, coin, '4h', 1000)
		last_15m_update_time = None
		last_4h_update_time = None

		self.my_wallet.update_leverage(coin, leverage)
		
		while self.running:
			try:
				now = datetime.now(timezone(timedelta(hours=8)))
				current_minute = now.minute
				current_hour = now.hour

				current_time_str_15m = now.strftime('%Y-%m-%d %H:%M') 
				current_time_str_4h = now.strftime('%Y-%m-%d %H')
				
				# 💡 [정시 동기화] 0분, 15분, 30분, 45분 정각일 때 동작
				if current_minute % 15 == 0 and last_15m_update_time != current_time_str_15m:
					last_15m_update_time = current_time_str_15m

					if current_hour % 4 == 0 and last_4h_update_time != current_time_str_4h:
						print(f"[{now.strftime('%Y-%m-%d %H:%M:%S')}] 🔄 4시간 대추세 데이터 갱신 중...")
						df_4h = self.fetch_indicators(client, coin, '4h', 1000)
						last_4h_update_time = current_time_str_4h
						await asyncio.sleep(2)

					print(f"[{now.strftime('%Y-%m-%d %H:%M:%S')}] 15분봉 완성! 데이터 수집 시작...")
					
					# 1. 데이터 업데이트
					df_15m = self.fetch_indicators(client, coin, '15m', 200)
					
					print('15분봉 데이터 다운로드 성공')

					# 2. 신호 확정 (직전 캔들)
					curr_15m = df_15m.iloc[-1]
					prev_15m = df_15m.iloc[-2]
					prev_prev_15m = df_15m.iloc[-3]
					
					prev_4h = df_4h.iloc[-1]
					prev_prev_4h = df_4h.iloc[-2]
					
					curr_price = curr_15m['close']
					print(f"current price: {curr_price}")
					

					if not in_position:
						self.my_wallet.update_user_state()
						print(f"adx_4h: {prev_4h['adx_14']}")
						print(f"close_4h: {prev_4h['close']}")
						print(f"ema_4h: {prev_4h['ema_200']}")
						print(f"rsi_15m: {prev_15m['rsi_14']}")
						print(f"macd_signal_15m: {prev_15m['macd_signal']}")
						print(f"macd_15m: {prev_15m['macd']}")

						# 🟢 롱 진입
						macro_uptrend = (prev_4h['adx_14'] > self.params.adx_threshold_long) and \
										(prev_4h['adx_14'] > prev_prev_4h['adx_14']) and \
										(prev_4h['ema_20'] > prev_4h['ema_200'])
										
						vol_climax = (prev_15m['volume'] > prev_prev_15m['vol_sma'] * self.params.vol_mult) or \
									 (prev_prev_15m['volume'] > df_15m['vol_sma'].iloc[-4] * self.params.vol_mult)

						# A엔진: 딥 디핑
						trigger_A_dip = (prev_15m['close'] < prev_15m['bb_bot']) and \
										(prev_15m['rsi_14'] < self.params.rsi_long_entry) and \
										(prev_4h['macd'] > 0)

						# B엔진: 스퀴즈 폭발						
						sqz_count = 0
						# 최근 10개 캔들(-11 부터 -2 까지) 스퀴즈 판별
						for i in range(-11, -1):
							if df_15m['bb_top'].iloc[i] < df_15m['kc_top'].iloc[i] and df_15m['bb_bot'].iloc[i] > df_15m['kc_bot'].iloc[i]:
								sqz_count += 1
						
						was_squeezing = sqz_count >= self.params.sqz_duration
						is_breakout = prev_15m['close'] > prev_15m['bb_top']
						
						trigger_B_sqz = was_squeezing and is_breakout

						# 🟢 롱 진입
						if macro_uptrend and vol_climax and (trigger_A_dip or trigger_B_sqz):							
							# 💡 Hyperliquid Native 매수 주문 (단위: 코인 갯수, is_buy=True)

							in_position = True
							position_side = 'LONG'
							entry_price = curr_price
							highest_high = entry_price
							trail_stop = entry_price - (curr_15m['atr_14'] * self.params.atr_sl_long)
							position_size = round(asset_percentage * float(self.my_wallet.asset), sz_decimals[coin])
							leverage_value = self.my_wallet.leverage

							order_result = self.my_wallet.send_market_order(coin, True, position_size)
							
							msg = f"🟢 <b>LONG 진입</b>\n가격: {entry_price}\n손절선: {trail_stop:.2f}"
							print(msg)
							await self.send_message(order_result, coin, position_side, position_size, entry_price, leverage_value, trail_stop)

							order_result = self.my_wallet.send_stop_loss_order(coin, False, position_size, trail_stop)


						# 🔴 숏 진입
						elif prev_4h['adx_14'] > self.params.adx_threshold_short and prev_4h['close'] < prev_4h['ema_200'] and \
						prev_15m['rsi_14'] > self.params.rsi_short_entry and prev_15m['macd'] < prev_15m['macd_signal']:
							in_position = True
							position_side = 'SHORT'
							entry_price = curr_price
							lowest_low = entry_price
							trail_stop = entry_price + (curr_15m['atr_14'] * self.params.atr_sl_short)							
							position_size = round(asset_percentage * float(self.my_wallet.asset), sz_decimals[coin])
							leverage_value = self.my_wallet.leverage

							order_result = self.my_wallet.send_market_order(coin, False, position_size)
							
							msg = f"🔴 <b>SHORT 진입</b>\n가격: {entry_price}\n손절선: {trail_stop:.2f}"
							print(msg)
							await self.send_message(order_result, coin, position_side, position_size, entry_price, leverage_value, trail_stop)

							order_result = self.my_wallet.send_stop_loss_order(coin, True, position_size, trail_stop)
							await self.send_message(order_result, coin, position_side, position_size, entry_price, leverage, trail_stop)

						else:
							print("Condition not matched, waiting for next 15m..")
					
					else:
						# 💥 청산 로직
						if position_side == 'LONG':
							if curr_price > highest_high:
								highest_high = curr_price
							
							new_trail = highest_high - (curr_15m['atr_14'] * self.params.atr_trail_long)
							if new_trail > trail_stop:
								trail_stop = new_trail
								order_result = self.my_wallet.modify_stop_loss_order(coin, False, position_size, trail_stop)
								await self.send_message(order_result, coin, position_side, position_size, entry_price, leverage, trail_stop)

							# # 손익절 터짐!
							# if curr_price < trail_stop:
							# 	# 💡 Hyperliquid Native 매도 주문 (is_buy=False)
							# 	order_result = self.my_wallet.send_market_order(coin, False, position_size)
								
							# 	pnl = curr_price - entry_price
								
							# 	msg = f"💥 <b>LONG 청산</b>\n청산가: {curr_price}\n수익: ${pnl:.2f}"
							# 	send_telegram(msg)
							# 	log_to_notion("BTC", "LONG", entry_price, curr_price, pnl)
								
							# 	in_position = False
								
						elif position_side == 'SHORT':
							if curr_price < lowest_low:
								lowest_low = curr_price
							
							# 숏은 가격이 내려갈수록 트레일링 스탑도 따라 내려가야 함
							new_trail = lowest_low + (curr_15m['atr'] * self.params.atr_trail_short)
							if new_trail < trail_stop:
								trail_stop = new_trail
								order_result = self.my_wallet.modify_stop_loss_order(coin, True, position_size, trail_stop)
								await self.send_message(order_result, coin, position_side, position_size, entry_price, leverage, trail_stop)

					
					# 중복 실행 방지를 위해 60초 대기
					await asyncio.sleep(60)
				
				else:
					new_fills: List[Dict] = self.my_wallet.get_filled_history(last_timestamp)
					if not new_fills:
						await asyncio.sleep(POLL_INTERVAL)
						continue
					
					print(f"my fills: \n{new_fills}")
					if new_fills == []:
						print("WHY")
						continue
					for fill in new_fills:
						print(f"fill: \n{fill}")
						coin = fill['coin']
						dir = 'Long' if fill['side'] == 'B' else 'Short'
						price = float(fill['px'])
						size = float(fill['sz'])
						pnl = float(fill['closedPnl'])
						if "Open" not in fill['dir']:
							# fee calculation excluded
							percentage_pnl =  pnl / (self.my_wallet.asset - pnl) * 100 * self.my_wallet.leverage[fill['coin']]
						else:
							percentage_pnl = 0
						fee = float(fill['fee'])
						timestamp = int(fill['time'])
						await log_to_database(self.db_id, coin, fill['dir'], dir, price, size, pnl, percentage_pnl, fee, timestamp)
						print(f"logged to notion at {timestamp}")

						last_timestamp = max(f['time'] for f in new_fills) + 1
						print(f"after update my timestamp: {last_timestamp}")

			except Exception as e:
				print(f"Error in poll: {e}")
				send_telegram_message("Error found. Terminating the program")
				break
		print(f"Strategy thread STOPPED")
		
	# def fetch_indicators(self, client, coin='BTCUSDT', interval='15m', limit=250):
	# 	"""
	# 	Hyperliquid SDK의 candles_snapshot을 사용하여 OHLCV를 가져오고 지표를 계산합니다.
	# 	"""
	# 	# 1. 시간 계산 (현재 시간부터 limit 갯수만큼 과거의 시작 시간 구하기)
	# 	interval_ms_map = {'15m': 15 * 60 * 1000, '4h': 4 * 60 * 60 * 1000}
	# 	ms_per_candle = interval_ms_map.get(interval, 15 * 60 * 1000)
		
	# 	end_time = int(time.time() * 1000)
	# 	start_time = end_time - (int(limit) * int(ms_per_candle))

	# 	# # 2. API 호출
	# 	# # 리턴 포맷: [{'t': 시간, 'o': 시가, 'c': 종가, 'h': 고가, 'l': 저가, 'v': 거래량}, ...]
	# 	# candles = self.info.candles_snapshot(name=coin, interval=interval, startTime=start_time, endTime=end_time)

	# 	# # 3. Pandas DataFrame으로 예쁘게 변환
	# 	# df = pd.DataFrame(candles)
	# 	# # Hyperliquid는 문자열 숫자로 리턴하므로 float으로 변환
	# 	# df = df.astype({'o': float, 'h': float, 'l': float, 'c': float, 'v': float, 't': int})
	# 	# df.rename(columns={'t': 'timestamp', 'o': 'open', 'h': 'high', 'l': 'low', 'c': 'close', 'v': 'volume'}, inplace=True)
	# 	# df['timestamp'] = pd.to_datetime(df['timestamp'], unit='ms')
	# 	data = client.getHistoricalData(client, coin, interval, int(start_time), int(end_time))
	# 	df = client.getDataFrame(data)

	# 	# 4. TA 라이브러리로 지표 계산 (💡 pandas_ta 문법으로 전면 수정됨)
	# 	if interval == '15m':
	# 		df['rsi_14'] = ta.rsi(df['close'], length=14)
	# 		df['atr_14'] = ta.atr(df['high'], df['low'], df['close'], length=14)
			
	# 		# MACD는 계산 시 3개의 컬럼(macd, histogram, signal)을 가진 DataFrame을 반환합니다.
	# 		# (기본값: fast=12, slow=26, signal=9)
	# 		macd_df = ta.macd(df['close'])
	# 		# 반환된 컬럼명 규칙: MACD_12_26_9, MACDh_12_26_9, MACDs_12_26_9
	# 		# 기존 코드와의 호환성을 위해 이름만 바꿔서 본래 df에 병합
	# 		df['macd'] = macd_df.iloc[:, 0]        # MACD 라인 (1번째 열)
	# 		df['macd_signal'] = macd_df.iloc[:, 2] # Signal 라인 (3번째 열)
						
	# 	elif interval == '4h':
	# 		df['ema_200'] = ta.ema(df['close'], length=200)
			
	# 		# ADX는 계산 시 3개의 컬럼(ADX, DMP(DI+), DMN(DI-))을 가진 DataFrame을 반환합니다.
	# 		adx_df = ta.adx(df['high'], df['low'], df['close'], length=14)
	# 		df['adx_14'] = adx_df.iloc[:, 0]       # ADX 라인 (1번째 열)
		
	# 	# print(df.tail())
	# 	return df

	def fetch_indicators(self, client: BinanceClient, coin='BTCUSDT', interval='15m', limit=250):
		coin=coin+'USDT'
		# 1. 시간 계산
		interval_ms_map = {'15m': 15 * 60 * 1000, '4h': 4 * 60 * 60 * 1000}
		ms_per_candle = interval_ms_map.get(interval, 15 * 60 * 1000)
		
		end_time = int(time.time() * 1000)
		start_time = end_time - (int(limit) * int(ms_per_candle))

		# 2. 바이낸스 데이터 수집 (client.getHistoricalData 호출)
		data = client.getHistoricalData(coin, interval, int(start_time), int(end_time))
		
		# 3. 데이터프레임 변환
		df = client.getDataFrame(data)

		# 4. TA 라이브러리로 지표 계산 (소문자 컬럼명이므로 그대로 잘 작동합니다)
		if interval == '15m':
			df['rsi_14'] = ta.rsi(df['close'], length=self.params.rsi_period)
			df['atr_14'] = ta.atr(df['high'], df['low'], df['close'], length=self.params.atr_period)
			
			macd_df = ta.macd(df['close'])
			df['macd'] = macd_df.iloc[:, 0]        
			df['macd_signal'] = macd_df.iloc[:, 2] 

			# df['ema_20'] = df['close'].ewm(span=20, adjust=False).mean()
			# df['ema_50'] = df['close'].ewm(span=50, adjust=False).mean()
			df['vol_sma'] = df['volume'].rolling(window=self.params.vol_period).mean()			

			# 볼린저 밴드
			df['bb_mid'] = df['close'].rolling(window=self.params.bb_period).mean()
			df['bb_std'] = df['close'].rolling(window=self.params.bb_period).std()
			df['bb_top'] = df['bb_mid'] + self.params.bb_dev * df['bb_std']
			df['bb_bot'] = df['bb_mid'] - self.params.bb_dev * df['bb_std']			

			# 켈트너 채널

			df['kc_mid'] = df['close'].ewm(span=self.params.kc_period, adjust=False).mean()
			df['kc_top'] = df['kc_mid'] + (self.params.kc_mult * df['atr_14'])
			df['kc_bot'] = df['kc_mid'] - (self.params.kc_mult * df['atr_14'])
						
		elif interval == '4h':
			adx_df = ta.adx(df['high'], df['low'], df['close'], length=14)
			df['adx_14'] = adx_df.iloc[:, 0]

			df['ema_200'] = ta.ema(df['close'], length=self.params.ema_period_4h_base)
			df['ema_20'] = ta.ema(df['close'], length=self.params.ema_period_4h_signal)
			df['macd']=ta.macd(df['close']).iloc[:, 0]
			
		
		return df


	async def send_message(self, order_result, coin, direction, size, price, leverage_value=0, stop_price=0):
		message = f"## Strategy Wallet Order Information ##\n"
		if order_result['status'] == 'ok':
			message += f"Market Order: {coin}\n"
			message += f"Direction: {direction}\n"
			if leverage_value != 0:
				message += f"Leverage: {leverage_value}X\n"
			message += f"Size: {size}\n"
			message += f"Price: {price}\n"
			if stop_price != 0:
				message += f"💥 Stop Price: {stop_price}\n"
			message += str(order_result['response'])
		else:
			message += f"Market order failed to {direction} {coin} position with size {size} on price {price}"
		send_telegram_message(message)
		print(message)

async def strategy_trade():	
	global config
	config = load_config()
	wallet = config.get("wallet")
	address = os.getenv(wallet['address'])
	private_key = os.getenv(wallet['private_key'])
	my_wallet = My_Wallet(address, private_key)

	strategy_dict: Dict[StrategyTrading] = {}
	strategy_dict[wallet['name']] = StrategyTrading(my_wallet)

	start_telegram_bot_thread(my_wallet)
	
	threads=[]
	for pair in strategy_dict.values():
		thread = pair.start()
		threads.append(thread)
	print("copy pairs created")
		
	for thread in threads:
		thread.join()
	
if __name__ == '__main__':
	try:
		asyncio.run(strategy_trade())
	except KeyboardInterrupt:
		print(f"Shutting down...")