import backtrader as bt
import pandas as pd

from logic import SolidAtrSwing

if __name__ == '__main__':   
    cerebro = bt.Cerebro(maxcpus=1)

    # 1. 💡 최적화 파라미터 설정
    cerebro.optstrategy(
        SolidAtrSwing,
        adx_threshold=(10, 15),        # ADX가 얼마나 강할 때 들어갈 것인가?
        atr_sl_mult=(2.0, 2.5, 3.0),       # 손절은 짧게 끊어볼까, 넉넉히 줄까?
        atr_trail_mult=(2.5, 3.0, 3.5) # 익절은 어디까지 끌고 갈까?
    )

    # ... (데이터 로드 등 기존 코드 유지) ...
    data_15m = pd.read_csv("binance_btc_15m_data.csv", index_col=0, parse_dates=True)
    data_15m = bt.feeds.PandasData(dataname=data_15m, name="data_15m")
    data_4h = pd.read_csv("binance_btc_4h_data.csv", index_col=0, parse_dates=True)
    data_4h = bt.feeds.PandasData(dataname=data_4h, name="data_4h")
    
    cerebro.adddata(data_15m)
    cerebro.adddata(data_4h)

    cerebro.addsizer(bt.sizers.PercentSizer, percents=95)

    cerebro.broker.setcash(10000.0)
    cerebro.broker.setcommission(commission=0.0004)

    print('🚀 파라미터 최적화를 시작합니다. (시간이 걸릴 수 있습니다...)')
    
    results = cerebro.run()

# with leverage
if __name__ == '__main__':
    

    # 🚀 2. Sizer 파라미터 최적화 (여기가 핵심입니다!)
    # Backtrader에서는 addsizer를 쓸 때 opt를 지원하지 않기 때문에,
    # Sizer의 파라미터를 바꿔가며 루프(for문)를 직접 돌리는 것이 가장 깔끔합니다.
    
    # 테스트할 리스크 비율: 1회 거래당 1%, 2%, 3%, 5%
    # risk_list = [0.01, 0.02, 0.03, 0.05]
    # 테스트할 최대 레버리지 한도: 2배, 3배, 5배, 7배
    leverage_list = [1.0, 3.0, 4.0, 10.0]

    results_list = []

    print("🚀 자금 관리(Sizing & Leverage) 최적화를 시작합니다...")
    print("-" * 70)

    data_15m_df = pd.read_csv("binance_btc_15m_data.csv", index_col=0, parse_dates=True)
    data_4h_df = pd.read_csv("binance_btc_4h_data.csv", index_col=0, parse_dates=True)

    # for r_pct in risk_list:
    for lev in leverage_list:
        # 매 테스트마다 뇌(Cerebro)를 새로 만듭니다.
        cerebro = bt.Cerebro(maxcpus=1)

        # 💡 1. 전략 파라미터는 "가장 튼튼한 엣지"로 완전 고정!
        # (optstrategy 대신 addstrategy를 써서 고정합니다)
        cerebro.addstrategy(
            SolidAtrSwing,
            adx_threshold=25,    # 최적화 1단계에서 찾은 베스트 값 고정
            atr_sl_mult=2.0,     # 최적화 1단계에서 찾은 베스트 값 고정
            atr_trail_mult=3.0   # 최적화 1단계에서 찾은 베스트 값 고정
        )

        # ... 데이터 로드 세팅 ...
        data_15m = bt.feeds.PandasData(dataname=data_15m_df, name="data_15m")
        data_4h = bt.feeds.PandasData(dataname=data_4h_df, name="data_4h")

        cerebro.adddata(data_15m)
        cerebro.adddata(data_4h)

        # 자본금 및 수수료 설정
        cerebro.broker.setcash(10000.0)
        # cerebro.broker.setcommission(commission=0.0004)
        cerebro.broker.setcommission(
          commission=0.0004,
          margin=None,
          mult=1.0,
          leverage=lev
          )
        
        # 💡 Sizer를 루프 변수에 맞게 장착!
        # cb.addsizer(AtrRiskSizer, risk_per_trade=r_pct, max_leverage=lev)
        cerebro.addsizer(bt.sizers.PercentSizer, percents=95 * lev)

        # MDD 분석기 추가
        cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name='trade_stats')
        cerebro.addanalyzer(bt.analyzers.DrawDown, _name='drawdown_stats')
        cerebro.addanalyzer(bt.analyzers.SharpeRatio, _name='sharpe_stats')

        # 실행
        result = cerebro.run()
        
        # 결과 추출
        strat = result[0]
        final_val = strat.broker.getvalue()
        net_profit = final_val - 10000.0
        
        trade_stats = strat.analyzers.trade_stats.get_analysis()
        dd_stats = strat.analyzers.drawdown_stats.get_analysis()        
        sharpe_stats = strat.analyzers.sharpe_stats.get_analysis()

        # 거래 횟수 및 승률 안전하게 계산
        total_trades = trade_stats.get('total', {}).get('closed', 0)
        total_won = trade_stats.get('won', {}).get('total', 0)
        
        win_rate = (total_won / total_trades * 100) if total_trades > 0 else 0.0
        max_profit = trade_stats.get('won', {}).get('pnl', {}).get('max', 0.0)
        max_loss = trade_stats.get('lost', {}).get('pnl', {}).get('max', 0.0)
        
        mdd_pct = dd_stats.get('max', {}).get('drawdown', 0.0)
        mdd_money = dd_stats.get('max', {}).get('moneydown', 0.0)
        
        sharpe_ratio = sharpe_stats.get('sharperatio', 0.0)
        if sharpe_ratio is None:
            sharpe_ratio = 0.0

        stat = {
            'lev': lev,
            'profit': net_profit,
            'total_trades': total_trades,
            'win_rate': win_rate,
            'max_profit': max_profit,
            'max_loss': max_loss,
            'mdd_pct': mdd_pct,
            'mdd_money': mdd_money,
            'sharpe_ratio': sharpe_ratio,
        }
        results_list.append(stat)
        
        # 실시간 로그 
        print(f"✔️ 레버리지 {lev}x ➡️ 순수익: ${net_profit:,.2f} | Win Rate: {win_rate:.1f}% / {total_trades} | MDD: {mdd_pct:.2f}% (${mdd_money:,.2f}) | Sharpe: {sharpe_ratio:.2f}")

        # 실시간 로그 / 리스크 {r_pct*100}% | 
        # print(f"✔️ 레버리지 {lev}x ➡️ 순수익: ${net_profit:,.2f} | Win Rate: {stat['win_rate']} | MDD: {stat['mdd_pct']:.2f}% ({stat['mdd_money']}) | Sharpe: {stat['sharpe_ratio']}")

    print("-" * 70)
    print("🏆 === Sizing 최적화 최종 결과 (Sharpe 순) === 🏆")
    
    # 수익금 내림차순 정렬
    results_list.sort(key=lambda x: x['sharpe_ratio'], reverse=True)
    
    for i, res in enumerate(results_list[:5]): # Top 5 출력
      print(f"Top {i+1}: [레버리지 {res['lev']}x] ➡️ 순수익: ${res['profit']:,.2f} | 승률: {res['win_rate']:.1f}% | MDD: {res['mdd_pct']:.2f}% | 횟수: {res['total_trades']}회")