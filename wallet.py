import time
import threading
from typing import Dict
from hyperliquid.info import Info
from hyperliquid.exchange import Exchange
from hyperliquid.utils import constants
from eth_account import Account
from eth_account.signers.local import LocalAccount

IS_CROSS=True

info = Info(constants.MAINNET_API_URL, skip_ws=False)

class Wallet:
	def __init__(self, address):
		self.address = address
		self.positions: Dict[str, float] = {}
		self.leverage: Dict[str, int] = {}
		self._lock = threading.Lock()

		self.update_user_state()

	def set_address(self, address):
		with self._lock:
			self.address = address
		self.update_user_state()

	def update_user_state(self):
		with self._lock:
			self.user_state = info.user_state(self.address)
			self.asset = float(self.user_state['marginSummary']['accountValue'])
			self.asset_positions = self.user_state['assetPositions']
			self.positions.clear()
			for pos in self.user_state.get('assetPositions', []):
				coin = pos['position']['coin']
				self.positions[coin] = float(pos['position']['szi'])
				self.leverage[coin] = int(pos['position']['leverage']['value'])
		
	def get_filled_history(self, start_time):
		with self._lock:
			return info.user_fills_by_time(self.address, start_time, int(time.time()*1000), True) #sorted(info.user_fills_by_time(self.address, start_time, int(time.time()*1000), True), key=lambda x: x['time'])
	
	def get_historical_orders(self, start_time):
		with self._lock:
			return [data['order'] for data in info.historical_orders(self.address) if data['order']['timestamp'] > start_time]

	def get_position_info(self, coin):
		with self._lock:
			position_info = [data['position'] for data in self.asset_positions if data['position']['coin'] == coin]
			percentage_asset = float(position_info[0]['marginUsed']) / self.asset
			leverage_value = int(position_info[0]['leverage']['value'])
			entry_price = float(position_info[0]['entryPx'])
			return percentage_asset, leverage_value, entry_price
	
	
class My_Wallet(Wallet):
	def __init__(self, address, private_key):
		super().__init__(address)
		account: LocalAccount = Account.from_key(private_key)
		self.exchange = Exchange(account, constants.MAINNET_API_URL)
		self.mode = True
		self.current_sl_oid = None
	
	def update_leverage(self, coin, leverage_value):
		self.exchange.update_leverage(leverage_value, coin, is_cross=IS_CROSS)
		print(f"{leverage_value}X leverage set")

	def send_market_order(self, coin, dir, size):
		if self.mode:
			order_result = self.exchange.market_open(coin, dir, size, None, 0.01)
		else:
			order_result = self.exchange.market_open(coin, dir, 0, None, 0.01)
		print("Market order sent")
		return order_result
	
	# ---------------------------------------------------------
	# 1. 초기 Stop Loss 설정
	# ---------------------------------------------------------
	def send_stop_loss_order(self, coin, is_buy: bool, size: float, stop_price: float):
		if not self.mode:
			return {"status": "ok", "response": "paper_trading_mode"}

		try:
			order_type = {"trigger": {"triggerPx": stop_price, "isMarket": True, "tpsl": "sl"}}
			order_result = self.exchange.order(
				coin, is_buy, size, stop_price, 
				order_type, reduce_only=True
			)
			
			# 💡 [중요] 주문 성공 시 리턴값에서 oid를 추출하여 저장해 둡니다.
			if order_result.get('status') == 'ok':
				try:
					statuses = order_result['response']['data']['statuses']
					if 'resting' in statuses[0]:
						self.current_sl_oid = statuses[0]['resting']['oid']
						print(f"✅ SL 설정 완료! (OID: {self.current_sl_oid}, 가격: {stop_price})")
				except KeyError:
					pass
			
			return order_result
		except Exception as e:
			print(f"❌ Stop Loss 설정 실패: {e}")
			return {"status": "error", "response": str(e)}

	# ---------------------------------------------------------
	# 2. 트레일링 스탑을 위한 Stop Loss 가격 업데이트 (Modify)
	# ---------------------------------------------------------
	def modify_stop_loss_order(self, coin: str, is_buy: bool, size: float, new_stop_price: float):
		"""
		기존 SL 주문의 OID를 찾아 가격만 새로운 트레일링 스탑 가격으로 수정합니다.
		"""
		if not self.mode:
			return {"status": "ok"}
			
		if self.current_sl_oid is None:
			print("⚠️ 수정할 SL OID가 없습니다. 새로 주문을 넣습니다.")
			return self.send_stop_loss_order(coin, is_buy, size, new_stop_price)

		try:
			order_type = {"trigger": {"triggerPx": new_stop_price, "isMarket": True, "tpsl": "sl"}}
			
			# 💡 modify_order(oid_or_cloid, coin, is_buy, sz, px, order_type, reduce_only) 사용
			modify_result = self.exchange.modify_order(
				self.current_sl_oid,
				coin,
				is_buy,
				size,
				new_stop_price,
				order_type,
				reduce_only=True
			)
			
			if modify_result.get('status') == 'ok':
				try:
					statuses = modify_result['response']['data']['statuses']
					if 'resting' in statuses[0]:
						self.current_sl_oid = statuses[0]['resting']['oid']
						print(f"✅ SL 설정 완료! (OID: {self.current_sl_oid}, 가격: {new_stop_price})")
				except KeyError:
					pass

			print(f"🔄 SL 가격 업데이트 완료: {new_stop_price}")
			return modify_result
			
		except Exception as e:
			print(f"❌ SL 업데이트 실패 (기존 주문 취소 후 재시도 권장): {e}")
			cancel_result = self.cancel_stop_loss_order(coin)
			print(f"Cancel result: {cancel_result}")
			return self.send_stop_loss_order(coin, is_buy, size, new_stop_price)
			return {"status": "error", "response": str(e)}

	# ---------------------------------------------------------
	# 3. 포지션 수동 청산 시 잔여 Stop Loss 취소
	# ---------------------------------------------------------
	def cancel_stop_loss_order(self, coin: str):
		"""
		포지션이 익절/손절로 종료되었을 때, 붕 떠있는 SL 주문을 취소합니다.
		"""
		if not self.mode or self.current_sl_oid is None:
			return {"status": "ok"}

		try:
			# 💡 exchange.cancel(coin, oid) 사용
			cancel_result = self.exchange.cancel(coin, self.current_sl_oid)
			print(f"🗑️ 기존 SL 주문 취소 완료 (OID: {self.current_sl_oid})")
			self.current_sl_oid = None # 초기화
			return cancel_result
		except Exception as e:
			print(f"❌ SL 취소 실패: {e}")
			return {"status": "error"}
		
	def set_mode(self, mode):
		with self._lock:
			self.mode = mode
		

