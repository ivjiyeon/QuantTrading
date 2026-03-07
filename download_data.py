from datetime import datetime
import pandas as pd
import numpy as np
import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from typing import *
import time


class BinanceClient:
    def __init__(self, futures=False):
        self.exchange = "BINANCE"
        self.futures = futures

        if self.futures:
            self._base_url = "https://fapi.binance.com"
        else:
            self._base_url = "https://api.binance.com"
        # 초기화 속도 향상을 위해 필요할 때만 symbols를 가져오도록 주석 처리 또는 유지
        # self.symbols = self._get_symbols()

        # 💡 [추가] 인터넷이 튀었을 때 5번까지 자동 재시도하는 강력한 세션 생성
        self.session = requests.Session()
        retry_strategy = Retry(
            total=5,  # 최대 5번 재시도
            backoff_factor=1,  # 1초, 2초, 4초... 간격으로 쉬면서 재시도
            status_forcelist=[429, 500, 502, 503, 504], # 바이낸스 서버 에러 시에도 재시도
        )
        adapter = HTTPAdapter(max_retries=retry_strategy)
        self.session.mount("https://", adapter)
        self.session.mount("http://", adapter)

    def _make_request(self, endpoint: str, query_parameters: Dict):
        try:
            # response = requests.get(self._base_url + endpoint, params=query_parameters)
            response = self.session.get(self._base_url + endpoint, params=query_parameters, timeout=10)
            
        except Exception as e:
            print(f"Connection error while making request to {endpoint}: {e}")
            return None

        if response.status_code == 200:
            return response.json()
        else:
            print(f"Error while making request to {endpoint}: {response.json()} (status code = {response.status_code})")
            return None

    def get_historical_data(self, symbol: str, interval: str = "1m", start_time: Optional[int] = None, end_time: Optional[int] = None, limit: int = 1500):
        params = dict()
        params["symbol"] = symbol
        params["interval"] = interval
        params["limit"] = limit

        if start_time is not None:
            params["startTime"] = start_time
        if end_time is not None:
            params["endTime"] = end_time

        endpoint = "/fapi/v1/klines" if self.futures else "/api/v3/klines"
        raw_candles = self._make_request(endpoint, params)

        candles = []
        if raw_candles:
            for c in raw_candles:
                # 💡 바이낸스 데이터 구조: [Open_time, Open, High, Low, Close, Volume, Close_time, ...]
                candles.append((int(c[0]), float(c[1]), float(c[2]), float(c[3]), float(c[4]), float(c[5])))
            return candles
        return []

    # 💡 @staticmethod를 붙여야 self 없이 외부에서 부를 수 있습니다.
    @staticmethod
    def getDataFrame(data):
        # 💡 [수정] ta 지표 계산 호환성을 위해 컬럼명을 모두 "소문자"로 맞춥니다.
        df = pd.DataFrame(data, columns=['timestamp', "open", "high", "low", "close", "volume"])
        df["timestamp"] = pd.to_datetime(df["timestamp"], unit='ms')
        df = df.set_index('timestamp')
        return df

    def getHistoricalData(self, symbol, interval, start_time, end_time, limit=1500):
        collection = []
        
        while start_time < end_time:
            data = self.get_historical_data(symbol, interval=interval, start_time=start_time, end_time=end_time, limit=limit)
            
            # 💡 [방어 코드] 데이터가 더 이상 없으면 무한 루프 탈출
            if not data:
                break
                            
            collection += data
            
            # 💡 [핵심 수정] 마지막 캔들의 '오픈 시간'에 1밀리초를 더해서 다음 호출 시작점으로 만듭니다.
            # 86400000(하루)를 고정으로 더하면 간격이 꼬입니다.
            start_time = int(data[-1][0]) + 1
            
            # 이미 end_time에 도달했거나 마지막 요청이면 탈출
            if len(data) < limit:
                break
                
            time.sleep(0.5) # 바이낸스 API 제한 보호 (안전하게 0.5초)

        return collection