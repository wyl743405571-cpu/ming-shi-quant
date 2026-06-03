#!/usr/bin/env python3
"""
daily_monitor.py - 收盘后盯盘+复盘脚本
交易日 15:35 运行
1. 检查策略持仓，触发止盈/止损/超时平仓
2. 生成每日复盘报告并推送

止盈条件：盈利 >= 20%
止损条件：收盘价 < MA20
超时条件：持仓 > 30 个交易日
"""
import json, urllib.request, sqlite3, os, sys, datetime

os.chdir('/var/www/quant_platform')
DB = 'quant.db'

COMMISSION = 0.00025
STAMP_TAX = 0.001
SLIPPAGE = 0.003
PUSH_WH = ""  # 运行时从 DB 加载

def get_push_webhooks():
    """获取所有用户的推送配置"""
    import sqlite3
    conn = sqlite3.connect(DB)
    cur = conn.execute(
        "SELECT feishu_webhook, wecom_webhook, push_method FROM user_push_settings "
        "WHERE push_signal=1"
    )
    hooks = []
    for r in cur.fetchall():
        wh = r[1] or r[0] or ""
        method = "wecom" if r[1] else "feishu"
        if wh: hooks.append((wh, method))
    conn.close()
    return hooks

def push_alert(msg, title="⚠️ 明势量化盯盘"):
    """推送盯盘提醒"""
    sys.path.insert(0, "/var/www/quant_platform")
    from push import send_text
    for wh, method in get_push_webhooks():
        send_text(msg, wh, title=title, method=method)

def get_kline_price_ma(code):
    """获取最新收盘价和MA20"""
    prefix = 'sh' if code.startswith('6') else 'sz'
    url = f'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={prefix}{code},day,,,30,qfq'
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        resp = urllib.request.urlopen(req, timeout=10).read().decode('utf-8')
        data = json.loads(resp)
        days = data['data'][f'{prefix}{code}']['qfqday']
        closes = [float(d[2]) for d in days[-30:]]
        current_price = closes[-1]
        ma20 = sum(closes[-20:]) / 20 if len(closes) >= 20 else sum(closes) / len(closes)
        return current_price, ma20
    except Exception as e:
        print(f"  Error fetching {code}: {e}")
        return None, None

def monitor():
    today = datetime.date.today()
    today_str = today.strftime('%Y-%m-%d')
    
    # 非交易日跳过
    if today.weekday() >= 5:
        print("非交易日，跳过")
        return
    
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    positions = conn.execute(
        "SELECT * FROM strategy_positions WHERE sell_date IS NULL"
    ).fetchall()
    
    if not positions:
        print(f"{today_str} - 无持仓，无需盯盘")
        conn.close()
        return
    
    print(f"=== 明势量化盯盘 === {today_str}")
    print(f"检查 {len(positions)} 只持仓")
    
    for pos in positions:
        code = pos['stock_code']
        name = pos['stock_name'] or code
        buy_price = pos['buy_price'] or 0
        buy_date = pos['buy_date']
        quantity = pos['quantity'] or 100
        
        if buy_price <= 0:
            continue
        
        # 计算持有天数
        try:
            hold_days = (datetime.datetime.strptime(today_str, '%Y-%m-%d') - 
                        datetime.datetime.strptime(buy_date, '%Y-%m-%d')).days
        except:
            hold_days = 0
        
        # 获取当前价和MA20
        current_price, ma20 = get_kline_price_ma(code)
        if not current_price:
            print(f"  {code} {name}: 获取行情失败，跳过")
            continue
        
        current_pnl = (current_price - buy_price) / buy_price * 100
        
        print(f"  {code} {name}: 当前¥{current_price:.2f} 成本¥{buy_price:.2f} "
              f"收益{current_pnl:+.2f}% 持有{hold_days}天", end="")
        
        # === 止盈检查 ===
        if current_pnl >= 20:
            cost = current_price * quantity * (COMMISSION + STAMP_TAX + SLIPPAGE)
            sell_total = current_price * quantity - cost
            buy_total = buy_price * quantity * (1 + COMMISSION + SLIPPAGE)
            profit_amount = sell_total - buy_total
            profit_pct = (sell_total / buy_total - 1) * 100
            
            conn.execute(
                "UPDATE strategy_positions SET sell_date=?, sell_price=?, current_price=? WHERE id=?",
                (today_str, current_price, current_price, pos['id'])
            )
            conn.execute(
                "INSERT INTO trade_records (stock_code, stock_name, buy_date, buy_price, "
                "sell_date, sell_price, quantity, hold_days, profit_pct, profit_amount, exit_reason) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (code, name, buy_date, buy_price, today_str, current_price,
                 quantity, hold_days, round(profit_pct, 2), round(profit_amount, 2), "止盈≥20%")
            )
            print(f" → 🚩 止盈！收益{current_pnl:.1f}%")
            continue
        
        # === 止损检查（破MA20）===
        if ma20 and current_price < ma20:
            cost = current_price * quantity * (COMMISSION + STAMP_TAX + SLIPPAGE)
            sell_total = current_price * quantity - cost
            buy_total = buy_price * quantity * (1 + COMMISSION + SLIPPAGE)
            profit_amount = sell_total - buy_total
            profit_pct = (sell_total / buy_total - 1) * 100
            
            conn.execute(
                "UPDATE strategy_positions SET sell_date=?, sell_price=?, current_price=? WHERE id=?",
                (today_str, current_price, current_price, pos['id'])
            )
            conn.execute(
                "INSERT INTO trade_records (stock_code, stock_name, buy_date, buy_price, "
                "sell_date, sell_price, quantity, hold_days, profit_pct, profit_amount, exit_reason) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (code, name, buy_date, buy_price, today_str, current_price,
                 quantity, hold_days, round(profit_pct, 2), round(profit_amount, 2), "破MA20止损")
            )
            print(f" → 🛑 止损！收盘¥{current_price:.2f} < MA20¥{ma20:.2f}")
            continue
        
        # === 超时平仓检查 ===
        if hold_days > 30:
            cost = current_price * quantity * (COMMISSION + STAMP_TAX + SLIPPAGE)
            sell_total = current_price * quantity - cost
            buy_total = buy_price * quantity * (1 + COMMISSION + SLIPPAGE)
            profit_amount = sell_total - buy_total
            profit_pct = (sell_total / buy_total - 1) * 100
            
            conn.execute(
                "UPDATE strategy_positions SET sell_date=?, sell_price=?, current_price=? WHERE id=?",
                (today_str, current_price, current_price, pos['id'])
            )
            conn.execute(
                "INSERT INTO trade_records (stock_code, stock_name, buy_date, buy_price, "
                "sell_date, sell_price, quantity, hold_days, profit_pct, profit_amount, exit_reason) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (code, name, buy_date, buy_price, today_str, current_price,
                 quantity, hold_days, round(profit_pct, 2), round(profit_amount, 2), "超时平仓>30天")
            )
            print(f" → ⏰ 超时平仓！已持有{hold_days}天")
            continue
        
        # === 正常持有 ===
        conn.execute(
            "UPDATE strategy_positions SET current_price=? WHERE id=?",
            (current_price, pos['id'])
        )
        print(f" → 正常 ✓")
    
    conn.commit()
    conn.close()
    print("盯盘完成")
    
    # 生成每日复盘
    daily_recap()

def daily_recap():
    """生成每日复盘报告并推送"""
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    
    today = datetime.date.today().strftime('%Y-%m-%d')
    
    # 今日操作（从 trade_records 取今日卖出的）
    today_trades = conn.execute(
        "SELECT * FROM trade_records WHERE sell_date=? ORDER BY profit_pct DESC",
        (today,)
    ).fetchall()
    
    # 策略持仓详细
    strategy = conn.execute(
        "SELECT * FROM strategy_positions WHERE sell_date IS NULL"
    ).fetchall()
    s_count = len(strategy)
    s_profit = 0
    s_alert = 0
    s_detail_lines = []
    for s in strategy:
        bp = s['buy_price'] or 0
        cp = s['current_price'] or bp
        if bp > 0:
            pnl = (cp - bp) / bp * 100
            s_profit += (cp - bp) * (s['quantity'] or 100)
            if pnl >= 20 or pnl <= -8:
                s_alert += 1
                s_detail_lines.append(f"⚠️ {s['stock_name']} 浮盈{pnl:+.1f}% · 需关注")
    
    # 用户持仓统计
    manual = conn.execute(
        "SELECT * FROM user_holdings WHERE sell_date IS NULL"
    ).fetchall()
    m_count = len(manual)
    m_profit = 0
    for m in manual:
        bp = m['buy_price'] or 0
        cp = m['current_price'] or bp
        if bp > 0:
            m_profit += (cp - bp) * (m['quantity'] or 100)
    
    # 信号池统计
    pool_info = {"count": 0, "fire": 0, "quant": 0}
    try:
        latest = conn.execute("SELECT MAX(date) FROM signal_pool").fetchone()[0]
        if latest:
            pool_info['count'] = conn.execute("SELECT COUNT(*) FROM signal_pool WHERE date=?", (latest,)).fetchone()[0]
            pool_info['fire'] = conn.execute("SELECT COUNT(*) FROM signal_pool WHERE date=? AND news_tag='🔥'", (latest,)).fetchone()[0]
            pool_info['quant'] = pool_info['count'] - pool_info['fire']
    except:
        pass
    
    # 事件关注池
    watch_count = 0
    try:
        wd = conn.execute("SELECT MAX(date) FROM watch_pool").fetchone()[0]
        if wd:
            watch_count = conn.execute("SELECT COUNT(*) FROM watch_pool WHERE date=?", (wd,)).fetchone()[0]
    except:
        pass
    
    # 大盘状态
    market_status = ""
    try:
        import urllib.request, json
        url = 'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh000300,day,,,30,qfq'
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        resp = urllib.request.urlopen(req, timeout=5).read().decode('utf-8')
        data = json.loads(resp)
        days = data['data']['sh000300']['qfqday']
        closes = [float(d[2]) for d in days[-30:]]
        hs300_price = closes[-1]
        hs300_ma20 = sum(closes[-20:]) / 20 if len(closes) >= 20 else sum(closes) / len(closes)
        if hs300_price >= hs300_ma20:
            market_status = f"沪深300 {hs300_price:.0f} · MA20上方 ✅ 策略正常"
        else:
            market_status = f"沪深300 {hs300_price:.0f} · MA20下方 ⚠️ 大盘过滤"
    except:
        market_status = "大盘状态获取失败"
    
    conn.close()
    
    # 构建复盘消息
    msg = f"**📊 明势量化 · 每日复盘**\n📅 {today}\n\n"
    
    # 操作记录
    if today_trades:
        msg += "**【今日操作】**\n"
        for t in today_trades:
            emoji = '✅' if (t['profit_pct'] or 0) > 0 else '🔴'
            msg += f"{emoji} {t['stock_name']} "
            msg += f"{t['exit_reason']} · 盈亏{(t['profit_pct'] or 0):+.2f}%\n"
        msg += "\n"
    
    # 策略持仓
    if s_count > 0:
        msg += f"**💰 策略持仓** {s_count}只 | 浮动 ¥{s_profit:+,.0f}"
        if s_alert > 0: msg += f" | ⚠️ {s_alert}只需关注"
        msg += "\n"
        for line in s_detail_lines[:3]:
            msg += f"{line}\n"
    else:
        msg += "**💰 策略持仓**：空仓\n"
    msg += "\n"
    
    # 信号池
    msg += f"**📡 今日信号池**：{pool_info['count']}只"
    if pool_info['fire'] > 0:
        msg += f"（🔥双重确认{pool_info['fire']}只 · 📊纯量化{pool_info['quant']}只）"
    msg += "\n"
    if watch_count > 0:
        msg += f"**📡 事件关注**：{watch_count}只（有利好未达标）\n"
    
    # 用户持仓
    msg += f"**📝 用户持仓**：{m_count}只"
    if m_count > 0:
        msg += f" | 浮动 ¥{m_profit:+,.0f}"
    msg += "\n\n"
    
    msg += f"**🌐 {market_status}**\n\n"
    msg += "⚠️ 以上为模拟盘数据，仅供参考。"
    
    # 推送
    sys.path.insert(0, '/var/www/quant_platform')
    from push import send_text
    hooks_conn = sqlite3.connect(DB)
    cur = hooks_conn.execute(
        "SELECT feishu_webhook, wecom_webhook FROM user_push_settings WHERE push_signal=1"
    )
    pushed = 0
    for r in cur.fetchall():
        wh = r[1] or r[0] or ''
        method = 'wecom' if r[1] else 'feishu'
        if wh:
            send_text(msg, wh, title='📊 明势量化·每日复盘', method=method)
            pushed += 1
    hooks_conn.close()
    print(f"复盘报告已推送给 {pushed} 个用户")
    
    # 写策略日志
    try:
        conn2 = sqlite3.connect(DB)
        conn2.execute("INSERT INTO strategy_log (date, log_type, content) VALUES (?, 'recap', ?)",
                     (today, f"复盘推送: {s_count}持仓, {pool_info['count']}信号, {m_count}用户"))
        conn2.commit()
        conn2.close()
    except:
        pass

if __name__ == '__main__':
    monitor()
