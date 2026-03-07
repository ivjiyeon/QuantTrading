import backtrader as bt

class SolidAtrSwing(bt.Strategy):
    params = (
        ('print_log', True),
        
        # [5번 로직] 매크로 필터 (ADX 가속도)
        ('ema_period_4h_base', 200),
        ('ema_period_4h_signal', 20),
        ('adx_threshold_long', 50),
        ('adx_threshold_short', 25),
        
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
        ('vol_mult', 2.5),       # 평균 거래량 대비 2.5배 이상 폭발해야 인정
        
        # 공통 및 트레일링 스탑 (비대칭)
        ('atr_period', 14),
        ('atr_sl_mult', 2.0),
        ('atr_trail_long', 5.5), # 롱은 추세를 끝까지 발라먹기 위해 매우 넓게 설정
        ('atr_trail_short', 2.5),
        
        # 숏 진입용 기존 로직 유지
        ('rsi_short_entry', 65),
        ('adx_threshold_short', 25),
    )

    def __init__(self):
        self.data_15m = self.datas[0]
        self.data_4h = self.datas[1]

        # -------------------------
        # [1] 4시간봉 지표 (5번 로직용)
        # -------------------------
        self.adx_4h = bt.indicators.ADX(self.data_4h, period=14)
        self.ema_4h_base = bt.indicators.EMA(self.data_4h.close, period=self.p.ema_period_4h)
        self.ema_4h_signal = bt.indicators.EMA(self.data_4h.close, period=20)

        # -------------------------
        # [2] 15분봉 지표 구성
        # -------------------------
        self.rsi_15m = bt.indicators.RSI_SMA(self.data_15m.close, period=self.p.rsi_period)
        self.macd_15m = bt.indicators.MACD(self.data_15m.close)
        self.macd_cross_down = bt.indicators.CrossDown(self.macd_15m.macd, self.macd_15m.signal)
        self.atr_15m = bt.indicators.ATR(self.data_15m, period=self.p.atr_period)
        
        # [3번 로직용] 볼린저 밴드
        self.bb = bt.indicators.BollingerBands(self.data_15m.close, period=self.p.bb_period, devfactor=self.p.bb_dev)
        
        # [8번 로직용] 켈트너 채널 (Keltner Channel 수동 구현)
        self.ema_kc = bt.indicators.EMA(self.data_15m.close, period=self.p.kc_period)
        self.atr_kc = bt.indicators.ATR(self.data_15m, period=self.p.kc_period)
        self.kc_top = self.ema_kc + (self.p.kc_mult * self.atr_kc)
        self.kc_bot = self.ema_kc - (self.p.kc_mult * self.atr_kc)

        # [9번 로직용] 거래량 SMA
        self.vol_sma = bt.indicators.SMA(self.data_15m.volume, period=self.p.vol_period)
        
        # 상태 관리
        self.order = None 
        self.trail_stop_price = None
        self.highest_price = None
        self.lowest_price = None
        
    def next(self):
        # 💡 이미 처리 중인 주문이 있다면 아무것도 하지 않음 (중복 진입 차단)
        if self.order:
            return

        current_price = self.data_15m.close[0]
        current_vol = self.data_15m.volume[0]

        # -------------------------
        # [1] 포지션이 없을 때: 진입 (Entry)
        # -------------------------
        if not self.position:
            # 💡 내 돈(가용 자본)으로 살 수 있는 최대 수량 계산
            # buy_size = (self.broker.getcash() * self.p.risk_percent) / current_price

            # 🟢 롱 진입
            # 💡 [5번 로직] 매크로 상승장 + ADX 가속도 필터
            # 단순 수치가 아니라 현재 ADX가 이전 캔들(-1)의 ADX보다 높아야(가속 중이어야) 인정
            macro_uptrend = (self.adx_4h[0] > self.p.adx_threshold_long) and \
                            (self.adx_4h[0] > self.adx_4h[-1]) and \
                            (self.ema_4h_signal[0] > self.ema_4h_base[0])
            
            # 💡 [9번 로직] 세력 개입 (거래량 클라이맥스) 필터
            # 현재 캔들 또는 직전 캔들의 거래량이 평균 대비 2.5배 터졌는가?
            vol_climax = (current_vol > self.vol_sma[-1] * self.p.vol_mult) or \
                         (self.data_15m.volume[-1] > self.vol_sma[-2] * self.p.vol_mult)

            # 🚀 [3번 로직] 타점 A: 피바다 딥 디핑 (Deep Dip)
            # 종가가 볼린저 하단을 찢고, RSI가 극단적 공포(25) 영역에 진입한 상태
            trigger_A_dip = (current_price < self.bb.bot[0]) and (self.rsi_15m[0] < self.p.rsi_long_entry)

            # 🚀 [8번 로직] 타점 B: TTM 스퀴즈 폭발 (Squeeze Breakout)
            # 1. 최근 10캔들 동안 스퀴즈(BB가 KC 안으로 들어옴)가 몇 번 있었는지 계산
            sqz_count = 0
            for i in range(-10, 0):
                if (self.bb.top[i] < self.kc_top[i]) and (self.bb.bot[i] > self.kc_bot[i]):
                    sqz_count += 1
            
            was_squeezing = sqz_count >= self.p.sqz_duration
            # 2. 횡보 후 위로 솟구침 (종가가 볼린저 밴드 상단 돌파)
            is_breakout = current_price > self.bb.top[0]
            trigger_B_sqz = was_squeezing and is_breakout

            # 🟢 최종 롱 진입: 상승장(5번) + 세력거래량(9번) + [딥디핑(3번) OR 스퀴즈폭발(8번)]
            if macro_uptrend and vol_climax and (trigger_A_dip or trigger_B_sqz):
                
                self.order = self.buy()
                self.highest_price = current_price
                self.trail_stop_price = current_price - (self.atr_15m[0] * self.p.atr_sl_mult)
                
                # 로그 출력 시 어떤 엔진으로 진입했는지 표시
                if self.p.print_log:
                    reason = "피바다 디핑" if trigger_A_dip else "스퀴즈 폭발"
                    self.log(f'🚀 [롱 진입 준비] 엔진: {reason} | 거래량 폭발 확인')

            # 🔴 숏 진입
            if self.adx_4h[0] > self.p.adx_threshold_short and self.data_4h.close[0] < self.ema_4h_base[0] and self.rsi_15m[0] > self.p.rsi_short_entry and self.macd_cross_down[0] == 1:
                self.order = self.sell()
                
                self.lowest_price = current_price
                self.trail_stop_price = current_price + (self.atr_15m[0] * self.p.atr_sl_mult)

        # -------------------------
        # [2] 포지션이 있을 때: 동적 청산 (ATR Trailing)
        # -------------------------
        else:
            if self.position.size > 0: # 🟢 롱 포지션
                if current_price > self.highest_price:
                    self.highest_price = current_price
                
                new_trail_stop = self.highest_price - (self.atr_15m[0] * self.p.atr_trail_mult)
                
                if new_trail_stop > self.trail_stop_price:
                    self.trail_stop_price = new_trail_stop

                if current_price < self.trail_stop_price:
                    self.order = self.close() # 포지션 전량 청산 주문

            elif self.position.size < 0: # 🔴 숏 포지션
                if current_price < self.lowest_price:
                    self.lowest_price = current_price
                
                new_trail_stop = self.lowest_price + (self.atr_15m[0] * self.p.atr_trail_mult)
                
                if new_trail_stop < self.trail_stop_price:
                    self.trail_stop_price = new_trail_stop

                if current_price > self.trail_stop_price:
                    self.order = self.close() # 포지션 전량 청산 주문

    # -------------------------
    # [3] 주문 상태 모니터링 (가짜 로그 방지)
    # -------------------------
    def notify_order(self, order):
        if order.status in [order.Submitted, order.Accepted]:
            return # 브로커가 주문을 접수하는 중이면 무시

        if order.status in [order.Completed] and self.p.print_log:
            op = '🟢 LONG 진입' if order.isbuy() and self.position.size > 0 else \
                 '🔴 SHORT 진입' if order.issell() and self.position.size < 0 else \
                 '💥 포지션 청산'
                 
            self.log(f'{op} 체결 | 가격: {order.executed.price:.2f} | 수량: {abs(order.executed.size):.4f}')
        
        elif order.status in [order.Canceled, order.Margin, order.Rejected]:
            self.log(f'⚠️ 주문 실패 (돈 부족 또는 취소) - 상태: {order.getstatusname()}')

        # 주문 처리가 끝났으므로 다시 주문을 받을 수 있게 None으로 초기화
        self.order = None

    def notify_trade(self, trade):
        if trade.isclosed and self.p.print_log:
            self.log(f'🏁 거래 종료 | 순수익: ${trade.pnlcomm:.2f}\n' + '-'*40)

    def log(self, txt):
        dt = self.data_15m.datetime.datetime(0)
        print(f'[{dt}] {txt}')

    def stop(self):
        # 최적화 모드일 때만 결과를 쉽게 볼 수 있게 출력
        p_sl = self.params.atr_sl_mult
        p_trail = self.params.atr_trail_mult
        p_adx = self.params.adx_threshold
        
        # 현재 전략 인스턴스의 최종 자본금 확인
        final_value = self.broker.getvalue()
        profit = final_value - 10000.0 # 초기 자본금 10,000 기준
        
        # 백테스트 하나가 끝날 때마다 콘솔에 출력 (이게 가장 에러 없고 확실합니다)
        print(f"[최적화 완료] 손절 ATR: {p_sl} | 트레일링 ATR: {p_trail} | ADX: {p_adx} ➡️ 최종 자산: ${final_value:,.2f} (수익: ${profit:,.2f})")
