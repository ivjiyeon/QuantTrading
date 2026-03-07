import backtrader as bt
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.ticker import FuncFormatter

from logic import SolidAtrSwing


def printAnalysis(results):
    strategy_instance = results[0] # 단일 실행이므로 첫 번째 결과 가져오기

    # 💡 2. Analyzer 결과 데이터 추출
    trade_stats = strategy_instance.analyzers.trade_stats.get_analysis()
    dd_stats = strategy_instance.analyzers.drawdown_stats.get_analysis()
    sharpe_stats = strategy_instance.analyzers.sharpe_stats.get_analysis()

    # 💡 3. 승률 계산 및 예외 처리 (거래가 0번일 때 에러 방지)
    # 샤프 지수 값이 없을 경우(거래 수가 너무 적거나 수익률이 0인 경우) 예외 처리
    sharpe_ratio = sharpe_stats.get('sharperatio', 0.0)
    if sharpe_ratio is None: # Backtrader 특성상 계산 실패 시 None 반환
        sharpe_ratio = 0.0

    total_trades = trade_stats.total.closed if 'total' in trade_stats else 0

    if total_trades > 0:
        total_won = trade_stats.won.total
        total_win_rate = (total_won / total_trades) * 100

        long_total = trade_stats.long.total
        long_won = trade_stats.long.won
        long_win_rate = (long_won / long_total * 100) if long_total > 0 else 0.0

        short_total = trade_stats.short.total
        short_won = trade_stats.short.won
        short_win_rate = (short_won / short_total * 100) if short_total > 0 else 0.0

        # 단일 거래 최대 수익/손실 추출
        max_win = trade_stats.won.pnl.max
        max_loss = trade_stats.lost.pnl.max # 이 값은 음수로 나옵니다.
                
        # 전체 손익 추출
        total_net_profit = trade_stats.pnl.net.total

        # 최대 낙폭(MDD) 추출
        mdd_percent = dd_stats.max.drawdown
        mdd_money = dd_stats.max.moneydown

        print("\n" + "="*45)
        print("🎯 백테스트 핵심 성과 리포트")
        print("="*45)
        print(f"🔹 전체 거래: {total_trades}회 (승 {total_won}회)")
        print(f"🔹 전체 승률: {total_win_rate:.2f}%\n")
        
        print(f"📈 롱(Long) 거래: {long_total}회 (승 {long_won}회, 승률: {long_win_rate:.1f}%)")
        print(f"📉 숏(Short) 거래: {short_total}회 (승 {short_won}회, 승률: {short_win_rate:.1f}%)\n")
        
        print("-" * 45)
        print(f"💵 누적 순수익: ${total_net_profit:,.2f}")
        print(f"💵 최종 자본금: ${cerebro.broker.getvalue():,.2f}")
        print("-" * 45)
        print(f"🏆 단일 거래 최대 수익(Max Profit): +${max_win:,.2f}")
        print(f"💔 단일 거래 최대 손실(Max Loss): -${abs(max_loss):,.2f}")
        print("-" * 45)
        print(f"⚠️ 시스템 최대 낙폭(Max Drawdown): {mdd_percent:.2f}% (-${mdd_money:,.2f})")
        print(f"⭐ 샤프 지수(Sharpe Ratio): {sharpe_ratio:.2f}")
        print("="*45)
    else:
        print("\n⚠️ 조건에 맞는 거래가 한 번도 발생하지 않았습니다.")

def plot_graph(strategy):
    my_returns = strategy.analyzers.my_return.get_analysis()
    bench_returns = strategy.analyzers.bench_return.get_analysis()

    df = pd.DataFrame({
        'Strategy_Daily': pd.Series(my_returns, dtype='float64'),
        'BuyAndHold_Daily': pd.Series(bench_returns, dtype='float64')
    })

    # 날짜 인덱스 정렬 + 결측치 방어
    df = df.sort_index()
    df[['Strategy_Daily', 'BuyAndHold_Daily']] = df[['Strategy_Daily', 'BuyAndHold_Daily']].fillna(0.0)

    df['Strategy_Cum'] = (1 + df['Strategy_Daily']).cumprod() * 100
    df['BuyAndHold_Cum'] = (1 + df['BuyAndHold_Daily']).cumprod() * 100

    fig, ax = plt.subplots(figsize=(12, 6))
    plt.style.use('seaborn-v0_8-darkgrid')

    ax.plot(df.index, df['Strategy_Cum'], label='My Strategy (Algo)', color='blue', linewidth=2)
    ax.plot(df.index, df['BuyAndHold_Cum'], label='Buy & Hold (BTC)', color='orange', alpha=0.7, linestyle='--')
    ax.axhline(y=100, color='red', linestyle=':', alpha=0.5, label='Initial Capital (100%)')

    ax.set_title('Strategy vs Buy & Hold Performance', fontsize=16, fontweight='bold')
    ax.set_xlabel('Date', fontsize=12)
    ax.set_ylabel('Cumulative Return (%)', fontsize=12)

    ax.yaxis.set_major_formatter(FuncFormatter(lambda x, loc: f"{int(x):,}%"))
    ax.legend(loc='upper left', fontsize=12)
    ax.grid(True, which='both', linestyle='--', alpha=0.6)

    fig.tight_layout()

    # Colab에서 확실히 보이게: fig를 반환(또는 저장)
    return fig

if __name__ == '__main__':
    # df_15m, df_4h = fetch_data()
    data_15m = pd.read_csv("binance_btc_15m_data.csv", index_col=0, parse_dates=True)
    data_15m = bt.feeds.PandasData(dataname=data_15m, name="data_15m")
    data_4h = pd.read_csv("binance_btc_4h_data.csv", index_col=0, parse_dates=True)
    data_4h = bt.feeds.PandasData(dataname=data_4h, name="data_4h")
    
    cerebro = bt.Cerebro()
    cerebro.addstrategy(TwinEngine_AtrSwing, print_log=True) #SolidAtrSwing
    cerebro.adddata(data_15m)
    # cerebro.resampledata(data_15m, timeframe=bt.TimeFrame.Minutes, compression=240)
    cerebro.adddata(data_4h)
    
    # Futures Leverage Simulation (Setting 10x leverage effect via cash)
    cerebro.broker.setcash(10000.0) # $10,000 USDT
    cerebro.broker.setcommission(
        commission=0.0004,
        margin=None,
        mult=1.0,
        leverage=10
        ) # Binance VIP0 Taker Fee 0.04%
    
    # 🚀 핵심: 자금 관리 및 복리 적용 (Position Sizing)
    # 켈리 지수 등을 고려하여 자본의 일정 퍼센트를 매매에 투입합니다.
    # 만약 선물 3배 레버리지를 쓰고 싶다면 percents=300 으로 설정합니다. (1만 달러로 3만 달러어치 매매)
    cerebro.addsizer(bt.sizers.PercentSizer, percents=950) # 예: 1.5배 레버리지 사용
    # cerebro.addsizer(AtrRiskSizer, risk_per_trade=0.05)

    cerebro.addanalyzer(bt.analyzers.TradeAnalyzer, _name='trade_stats')
    cerebro.addanalyzer(bt.analyzers.DrawDown, _name='drawdown_stats')
    cerebro.addanalyzer(bt.analyzers.SharpeRatio, _name='sharpe_stats')

    # print(f'Start Value: {cerebro.broker.getvalue():.2f}')
    # results = cerebro.run()
    # print(f'Final Value: {cerebro.broker.getvalue():.2f}')

    # ==========================================
    # 💡 2. 수익률 추적 분석기 (Analyzers) 추가
    # ==========================================
    # [1] 내 전략의 매일매일의 계좌 수익률 추적
    cerebro.addanalyzer(bt.analyzers.TimeReturn, _name='my_return', timeframe=bt.TimeFrame.Days)
    
    # [2] 벤치마크 (Buy and Hold) 수익률 추적: data 자체의 수익률을 계산합니다.
    cerebro.addanalyzer(bt.analyzers.TimeReturn, data=data_15m, _name='bench_return', timeframe=bt.TimeFrame.Days)

    print("🚀 백테스트 실행 중...")
    results = cerebro.run()
    strategy = results[0]


    printAnalysis(results)

    # # 1) backtrader plot: Colab에서는 저장 후 표시가 가장 확실
    # bt_fig = cerebro.plot(iplot=False)[0][0]
    # bt_path = "backtrader_plot.png"
    # bt_fig.savefig(bt_path, dpi=150, bbox_inches='tight')
    # plt.close(bt_fig)
    # display(Image(filename=bt_path))

    # 2) 비교 그래프 plot
    fig = plot_graph(strategy)
    path = "strategy_vs_hold_test.png"
    fig.savefig(path, dpi=150, bbox_inches='tight')
    plt.close(fig)
    display(Image(filename=path))
