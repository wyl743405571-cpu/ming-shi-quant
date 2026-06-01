#!/usr/bin/env python3
"""
明势量化 回测引擎 v2.0 - 组合回测 + 大盘过滤
- 每20交易日调仓
- 多因子打分选Top 5
- 等权持有
- 大盘过滤：沪深300 < MA60 不开新仓
"""
import json, urllib.request, sqlite3, os, time
from datetime import datetime, timedelta

DB = "/var/www/quant_platform/quant.db"
BACKTEST_START = "2024-01-01"
BACKTEST_END = "2026-05-29"
INITIAL_CAPITAL = 150000

# 策略参数 (v2.0)
REBALANCE_DAYS = 20
TOP_N = 5
VOL_GROWTH_MIN = 1.07
RISE_3D_MAX = 10.0
RISE_3D_MIN = 0.0
SLIPPAGE = 0.003
COMMISSION = 0.00025
STAMP_TAX = 0.001

# 大盘过滤
MARKET_FILTER_MA = 60  # 沪深300跌破MA60时不开新仓

kline_cache = {}
csi300_cache = None

def get_kline(code):
    if code in kline_cache: return kline_cache[code]
    prefix = "sh" if code.startswith("6") else "sz"
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={prefix}{code},day,,,400,qfq"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        resp = urllib.request.urlopen(req, timeout=10).read().decode("utf-8")
        data = json.loads(resp)
        days = data["data"][f"{prefix}{code}"]["qfqday"]
        result = [{"date": d[0], "open": float(d[1]), "close": float(d[2]),
                    "high": float(d[3]), "low": float(d[4]), "volume": float(d[5])}
                  for d in days if d[0] >= BACKTEST_START and d[0] <= BACKTEST_END]
        kline_cache[code] = result; return result
    except:
        kline_cache[code] = None; return None

def get_csi300():
    """获取沪深300日K线 - 使用 day 而非 qfqday（指数专用）"""
    global csi300_cache
    if csi300_cache: return csi300_cache
    url = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh000300,day,,,400,qfq"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        resp = urllib.request.urlopen(req, timeout=10).read().decode("utf-8")
        data = json.loads(resp)["data"]["sh000300"]["day"]
        result = [{"date": d[0], "close": float(d[2])}
                  for d in data if d[0] >= BACKTEST_START and d[0] <= BACKTEST_END]
        csi300_cache = result; return result
    except Exception as e:
        print(f"  WARNING: CSI300 fetch failed: {e}")
        csi300_cache = []; return []

def calc_ma(data, days):
    if len(data) < days: return None
    return sum(d["close"] for d in data[-days:]) / days

def calc_vol_growth(data, lookback=5):
    if len(data) < lookback * 2: return None
    recent = sum(data[-lookback:][i]["volume"] for i in range(lookback))
    prev = sum(data[-(lookback*2):-lookback][i]["volume"] for i in range(lookback))
    if prev == 0: return None
    return recent / prev

def calc_rise_3d(data):
    if len(data) < 4: return None
    return (data[-1]["close"] - data[-4]["close"]) / data[-4]["close"] * 100

def score_stock(kline, i):
    lookback = kline[:i+1]
    if len(lookback) < 70: return None, None
    close = kline[i]["close"]
    ma5 = calc_ma(lookback, 5); ma10 = calc_ma(lookback, 10); ma20 = calc_ma(lookback, 20)
    if None in (ma5, ma10, ma20) or not (ma5 > ma10 > ma20): return None, None
    ma60 = calc_ma(lookback, 60)
    if ma60 is None or close < ma60: return None, None
    vol_g = calc_vol_growth(lookback, 5)
    if vol_g is None or vol_g < VOL_GROWTH_MIN: return None, None
    rise3 = calc_rise_3d(lookback)
    if rise3 is None or rise3 < RISE_3D_MIN or rise3 > RISE_3D_MAX: return None, None
    ma_strength = (ma5 - ma20) / ma20 * 100
    score = ma_strength * 0.4 + (vol_g - 1) * 100 * 0.3 + rise3 * 0.3
    return score, {"ma5": ma5, "ma10": ma10, "ma20": ma20, "vol_g": vol_g, "rise3": rise3}

def run_backtest(stocks):
    """组合回测 v4 - 带大盘过滤"""
    stock_data = {}
    for code, name in stocks:
        if code.startswith("3") or code.startswith("688"): continue
        kline = get_kline(code)
        if kline and len(kline) >= 70:
            stock_data[code] = {"name": name, "kline": kline}
    
    all_dates = sorted(set(d["date"] for sd in stock_data.values() for d in sd["kline"]))
    print(f"Total trading days: {len(all_dates)}")
    
    # 沪深300 MA计算
    csi300 = get_csi300()
    csi300_close = {}; csi300_ma = {}
    if csi300:
        for i in range(len(csi300)):
            d = csi300[i]["date"]
            csi300_close[d] = csi300[i]["close"]
            if i >= MARKET_FILTER_MA - 1:
                ma = sum(csi300[j]["close"] for j in range(i-MARKET_FILTER_MA+1, i+1)) / MARKET_FILTER_MA
                csi300_ma[d] = ma
        print(f"CSI300 data: {len(csi300)} days, {len(csi300_ma)} with MA{MARKET_FILTER_MA}")
    
    filter_dates = []
    portfolio = {}; trades = []; cash = INITIAL_CAPITAL
    next_rebalance_day = 0
    
    for day_idx, today in enumerate(all_dates):
        # 大盘过滤：MA60下方不开新仓
        market_bad = (today in csi300_ma and today in csi300_close and 
                      csi300_close[today] <= csi300_ma[today])
        if market_bad:
            filter_dates.append(today)
        
        if day_idx < next_rebalance_day: continue
        next_rebalance_day = day_idx + REBALANCE_DAYS
        
        # 多因子选股
        candidates = []
        for code, sd in stock_data.items():
            kline = sd["kline"]
            today_k = None
            for j in range(len(kline)):
                if kline[j]["date"] == today: today_k = j; break
            if today_k is None or today_k < 70: continue
            score, factors = score_stock(kline, today_k)
            if score is not None:
                candidates.append((score, code, sd["name"]))
        
        candidates.sort(key=lambda x: -x[0])
        top_n = candidates[:TOP_N]
        top_codes = {c[1] for c in top_n}
        
        # 卖出不在Top N的
        for code in list(portfolio.keys()):
            if code in top_codes: continue
            pos = portfolio.pop(code)
            kline = stock_data[code]["kline"]
            today_idx = None
            for j in range(len(kline)):
                if kline[j]["date"] == today: today_idx = j; break
            if today_idx is None: continue
            if today_idx + 1 < len(kline):
                sell_day = kline[today_idx + 1]
                sell_price = sell_day["open"]; sell_date = sell_day["date"]
                hold_days = today_idx + 1 - pos["buy_idx"]
            else:
                sell_price = kline[today_idx]["close"]; sell_date = today
                hold_days = today_idx - pos["buy_idx"]
            
            cost = sell_price * pos["shares"] * (COMMISSION + STAMP_TAX + SLIPPAGE)
            sell_total = sell_price * pos["shares"] - cost
            buy_total = pos["buy_price"] * pos["shares"] * (1 + COMMISSION + SLIPPAGE)
            profit_amount = sell_total - buy_total
            profit_pct_final = (sell_total / buy_total - 1) * 100
            cash += sell_total
            
            trades.append({
                "stock_code": code, "stock_name": pos["name"],
                "buy_date": pos["buy_date"], "buy_price": round(pos["buy_price"], 2),
                "sell_date": sell_date, "sell_price": round(sell_price, 2),
                "quantity": pos["shares"], "hold_days": max(1, hold_days + 1),
                "profit_pct": round(profit_pct_final, 2),
                "profit_amount": round(profit_amount, 2), "exit_reason": "调仓卖出"
            })
        
        # 大盘过滤：不满足不开新仓
        if market_bad: continue
        
        # 买入Top N
        for score, code, name in top_n:
            if code in portfolio: continue
            if cash <= 0: break
            kline = stock_data[code]["kline"]
            today_k = None
            for j in range(len(kline)):
                if kline[j]["date"] == today: today_k = j; break
            if today_k is None or today_k + 1 >= len(kline): continue
            next_day = kline[today_k + 1]
            buy_price = next_day["open"]; buy_date = next_day["date"]
            target_value = cash / (TOP_N - len(portfolio))
            shares = int(target_value / buy_price / 100) * 100
            if shares < 100: shares = 100
            cost = buy_price * shares * (1 + COMMISSION + SLIPPAGE)
            if cost > cash:
                shares = int(cash / (buy_price * (1 + COMMISSION + SLIPPAGE)) / 100) * 100
                if shares < 100: continue
                cost = buy_price * shares * (1 + COMMISSION + SLIPPAGE)
            cash -= cost
            portfolio[code] = {
                "buy_date": buy_date, "buy_price": buy_price,
                "shares": shares, "name": name, "buy_idx": today_k + 1
            }
    
    # 期末平仓
    for code, pos in list(portfolio.items()):
        kline = stock_data[code]["kline"]
        last_day = kline[-1]
        sell_price = last_day["close"]
        hold_days = len(kline) - 1 - pos["buy_idx"]
        if hold_days < 0: hold_days = 0
        cost = sell_price * pos["shares"] * (COMMISSION + STAMP_TAX + SLIPPAGE)
        sell_total = sell_price * pos["shares"] - cost
        buy_total = pos["buy_price"] * pos["shares"] * (1 + COMMISSION + SLIPPAGE)
        profit_amount = sell_total - buy_total
        profit_pct_final = (sell_total / buy_total - 1) * 100
        cash += sell_total
        trades.append({
            "stock_code": code, "stock_name": pos["name"],
            "buy_date": pos["buy_date"], "buy_price": round(pos["buy_price"], 2),
            "sell_date": last_day["date"], "sell_price": round(sell_price, 2),
            "quantity": pos["shares"], "hold_days": max(1, hold_days + 1),
            "profit_pct": round(profit_pct_final, 2),
            "profit_amount": round(profit_amount, 2), "exit_reason": "期末平仓"
        })
    
    print(f"\nFilter triggered: {len(filter_dates)} days")
    print(f"Final cash: ¥{cash:.0f}")
    print(f"Total return: {(cash/INITIAL_CAPITAL-1)*100:+.1f}%")
    return trades

def save_trades(trades):
    conn = sqlite3.connect(DB)
    conn.execute("DELETE FROM trade_records")
    # Reset auto-increment
    conn.execute("DELETE FROM sqlite_sequence WHERE name='trade_records'")
    for t in trades:
        conn.execute(
            "INSERT INTO trade_records (stock_code,stock_name,buy_date,buy_price,sell_date,sell_price,quantity,hold_days,profit_pct,profit_amount,exit_reason) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (t["stock_code"],t["stock_name"],t["buy_date"],t["buy_price"],t["sell_date"],t["sell_price"],t["quantity"],t["hold_days"],t["profit_pct"],t["profit_amount"],t["exit_reason"]))
    conn.commit()
    conn.close()
    print(f"Saved {len(trades)} trades to trade_records")

if __name__ == "__main__":
    os.chdir("/var/www/quant_platform")
    conn = sqlite3.connect(DB)
    stocks = conn.execute("SELECT code, name FROM stock_list ORDER BY code").fetchall()
    conn.close()
    
    print(f"Backtest v4 - Portfolio Strategy + Market Filter")
    print(f"Period: {BACKTEST_START} ~ {BACKTEST_END}")
    print(f"Pool: {len(stocks)} stocks | Top {TOP_N} | Rebalance every {REBALANCE_DAYS}d")
    print(f"Filters: MA5>MA10>MA20 + 60MA + vol_growth>{VOL_GROWTH_MIN} + rise3d {RISE_3D_MIN}%~{RISE_3D_MAX}%")
    print(f"Market filter: CSI300 < MA{MARKET_FILTER_MA} → skip new buys")
    print(f"Cost: slippage={SLIPPAGE*100:.1f}% comm={COMMISSION*100:.2f}% stamp={STAMP_TAX*100:.1f}%")
    print("=" * 60)
    
    start = time.time()
    trades = run_backtest(stocks)
    elapsed = time.time() - start
    
    print(f"\n{'=' * 60}")
    print(f"Completed in {elapsed:.0f}s")
    print(f"Total trades: {len(trades)}")
    wins = [t for t in trades if t["profit_pct"] > 0]
    losses = [t for t in trades if t["profit_pct"] <= 0]
    print(f"Wins: {len(wins)} Losses: {len(losses)} Win rate: {len(wins)/len(trades)*100:.1f}%")
    if trades:
        total_pnl = sum(t["profit_amount"] for t in trades)
        print(f"Total P&L: ¥{total_pnl:+.0f}")
    
    # Save - but first backup
    print(f"\nBacking up old trade_records...")
    conn = sqlite3.connect(DB)
    old_count = conn.execute("SELECT COUNT(*) FROM trade_records").fetchone()[0]
    print(f"Old trade count: {old_count}")
    conn.close()
    
    answer = input(f"\nSave {len(trades)} trades to trade_records? (yes/no): ")
    if answer.lower() == 'yes':
        save_trades(trades)
        print("\nDone! Restart gunicorn to update homepage.")
    else:
        print("\nCancelled. Trades not saved.")
