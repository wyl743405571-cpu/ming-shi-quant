#!/usr/bin/env python3
"""
rebalance_20d.py - 20天调仓脚本
每20个交易日，从 signal_pool 取 Top 5 换入股
清空旧持仓，写入新持仓
"""
import json, urllib.request, sqlite3, os, sys, datetime

os.chdir('/var/www/quant_platform')
DB = 'quant.db'
INITIAL_CAPITAL = 150000
TOP_N = 5

COMMISSION = 0.00025
STAMP_TAX = 0.001
SLIPPAGE = 0.003

def is_rebalance_day():
    """检查今天是否为调仓日（每20个交易日）"""
    today = datetime.date.today()
    if today.weekday() >= 5:
        return False
    try:
        url = 'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sz000001,day,,,30,qfq'
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        resp = urllib.request.urlopen(req, timeout=10).read().decode('utf-8')
        data = json.loads(resp)
        days = [d[0] for d in data['data']['sz000001']['qfqday']]
        days_sorted = sorted(set(days))
        
        # 检查上一次调仓日期
        conn = sqlite3.connect(DB)
        last_trade = conn.execute(
            "SELECT MAX(buy_date) FROM strategy_positions"
        ).fetchone()[0]
        conn.close()
        
        if last_trade:
            try:
                last_dt = datetime.datetime.strptime(last_trade, '%Y-%m-%d')
                # 看看从上次调仓到现在过了多少个交易日
                trade_days_since = sum(1 for d in days_sorted if d > last_trade)
                if trade_days_since < 20:
                    print(f"距上次调仓仅 {trade_days_since} 个交易日，未到20天")
                    return False
            except:
                pass
        
        return True
    except:
        return True  # API失败时默认允许

def rebalance():
    today = datetime.date.today()
    today_str = today.strftime('%Y-%m-%d')
    
    if today.weekday() >= 5:
        print("非交易日，跳过")
        return
    
    if not is_rebalance_day():
        print("未到调仓日，跳过")
        return
    
    conn = sqlite3.connect(DB)
    
    # 从信号池取最近一天的 Top 5
    latest_date = conn.execute(
        "SELECT MAX(date) FROM signal_pool"
    ).fetchone()[0]
    
    if not latest_date:
        print("信号池为空，无法调仓")
        conn.close()
        return
    
    top_stocks = conn.execute(
        "SELECT * FROM signal_pool WHERE date=? ORDER BY score DESC LIMIT ?",
        (latest_date, TOP_N)
    ).fetchall()
    
    if not top_stocks:
        print(f"{latest_date} 信号池无数据，无法调仓")
        conn.close()
        return
    
    print(f"=== 明势量化调仓 === {today_str}")
    print(f"基于 {latest_date} 信号池，选入 Top {len(top_stocks)}")
    
    # 清空旧持仓（已卖出的保留，未卖出的强制卖出）
    old_positions = conn.execute(
        "SELECT * FROM strategy_positions WHERE sell_date IS NULL"
    ).fetchall()
    
    for old in old_positions:
        cur_price = old['current_price'] or old['buy_price']
        qty = old['quantity'] or 100
        cost = cur_price * qty * (COMMISSION + STAMP_TAX + SLIPPAGE)
        sell_total = cur_price * qty - cost
        buy_total = old['buy_price'] * qty * (1 + COMMISSION + SLIPPAGE)
        profit_amount = sell_total - buy_total
        profit_pct = (sell_total / buy_total - 1) * 100
        
        try:
            hold_days = (datetime.datetime.strptime(today_str, '%Y-%m-%d') - 
                        datetime.datetime.strptime(old['buy_date'], '%Y-%m-%d')).days
        except:
            hold_days = 0
        
        conn.execute(
            "UPDATE strategy_positions SET sell_date=?, sell_price=?, current_price=? WHERE id=?",
            (today_str, cur_price, cur_price, old['id'])
        )
        conn.execute(
            "INSERT INTO trade_records (stock_code, stock_name, buy_date, buy_price, "
            "sell_date, sell_price, quantity, hold_days, profit_pct, profit_amount, exit_reason) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (old['stock_code'], old['stock_name'], old['buy_date'], old['buy_price'],
             today_str, cur_price, qty, hold_days,
             round(profit_pct, 2), round(profit_amount, 2), "调仓替换")
        )
        print(f"  卖出 {old['stock_code']} {old['stock_name']} 收益{profit_pct:+.1f}%")
    
    # 写入新持仓
    per_value = INITIAL_CAPITAL * 0.9 / TOP_N
    for i, s in enumerate(top_stocks):
        shares = max(100, int(per_value / s['price'] / 100) * 100)
        conn.execute(
            "INSERT INTO strategy_positions (stock_code, stock_name, buy_date, buy_price, quantity, current_price, note) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (s['stock_code'], s['stock_name'], today_str, s['price'], shares, s['price'], f"评分{s['score']}")
        )
        print(f"  买入 {s['stock_code']} {s['stock_name']} ¥{s['price']} {shares}股 评分{s['score']}")
    
    conn.commit()
    conn.close()
    print(f"调仓完成，共 {len(top_stocks)} 只")

if __name__ == '__main__':
    rebalance()
