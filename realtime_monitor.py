#!/usr/bin/env python3
"""
realtime_monitor.py - 盘中实时盯盘
交易时段每分钟运行一次（cron * 9-15）
每次获取所有持仓实时价，更新 current_price
接近止盈(≥18%)或止损(≤-8%)时推送预警
只预警不下单，收盘后由 daily_monitor 统一执行

注意：腾讯 qt.gtimg.cn 为公开免费接口，5只持仓×240次/天≈1200次请求
无速率限制问题，每分钟运行完全可行。
"""
import json, urllib.request, sqlite3, os, sys, datetime

os.chdir('/var/www/quant_platform')
DB = 'quant.db'

def get_realtime_price(code):
    """获取实时行情（腾讯API，盘中实时）"""
    prefix = 'sh' if code.startswith('6') else 'sz'
    url = f'https://qt.gtimg.cn/q={prefix}{code}'
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        resp = urllib.request.urlopen(req, timeout=5).read().decode('gbk')
        parts = resp.split('~')
        if len(parts) > 3:
            price_str = parts[3].strip()
            if price_str and price_str.replace('.','').isdigit():
                return float(price_str)
    except:
        pass
    return None

def is_trading_hours():
    """判断是否在交易时段"""
    now = datetime.datetime.now()
    if now.weekday() >= 5:
        return False
    h, m = now.hour, now.minute
    t = h * 100 + m
    return (930 <= t <= 1130) or (1300 <= t <= 1500)

def monitor():
    if not is_trading_hours():
        return
    
    today = datetime.date.today().strftime('%Y-%m-%d')
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    
    # 读取所有持仓（策略+用户的）
    positions = conn.execute(
        "SELECT * FROM strategy_positions WHERE sell_date IS NULL"
    ).fetchall()
    
    alerts = []
    for pos in positions:
        code = pos['stock_code']
        name = pos['stock_name'] or code
        buy_price = pos['buy_price'] or 0
        if buy_price <= 0:
            continue
        
        price = get_realtime_price(code)
        if not price:
            continue
        
        # 更新当前价
        conn.execute("UPDATE strategy_positions SET current_price=? WHERE id=?", (price, pos['id']))
        
        pnl = (price - buy_price) / buy_price * 100
        
        # 预警条件（盘中不执行，只提醒）
        if pnl >= 18:  # 接近止盈线20%
            alerts.append(f"⚠️ {name}（{code}）盘中收益 {pnl:.1f}%，接近止盈线20%")
        elif pnl <= -8:  # 接近止损线
            alerts.append(f"⚠️ {name}（{code}）盘中亏损 {pnl:.1f}%，请注意风险")
    
    # 同样检查用户手动持仓
    manual = conn.execute(
        "SELECT * FROM user_holdings WHERE sell_date IS NULL"
    ).fetchall()
    
    for m in manual:
        code = m['stock_code']
        name = m['stock_name'] or code
        buy_price = m['buy_price'] or 0
        if buy_price <= 0:
            continue
        price = get_realtime_price(code)
        if price:
            conn.execute("UPDATE user_holdings SET current_price=? WHERE id=?", (price, m['id']))
    
    conn.commit()
    conn.close()
    
    # 有预警时推送
    if alerts:
        sys.path.insert(0, '/var/www/quant_platform')
        from push import send_text
        hooks_conn = sqlite3.connect(DB)
        cur = hooks_conn.execute(
            "SELECT feishu_webhook, wecom_webhook FROM user_push_settings WHERE push_alert=1"
        )
        for r in cur.fetchall():
            wh = r[1] or r[0] or ''
            method = 'wecom' if r[1] else 'feishu'
            if wh:
                send_text('\n'.join(alerts), wh, title='📡 明势量化·盘中预警', method=method)
        hooks_conn.close()

if __name__ == '__main__':
    monitor()
