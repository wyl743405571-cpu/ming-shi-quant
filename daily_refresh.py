#!/usr/bin/env python3
'''Daily price refresh for quant platform (run at 15:30 after market close)'''
import urllib.request, re, sqlite3, os, sys, datetime
os.chdir('/var/www/quant_platform')

def _is_trading_day():
    today = datetime.date.today()
    ds = today.strftime('%Y-%m-%d')
    if today.weekday() >= 5:
        return False
    try:
        import json
        u = 'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sz000001,day,,,5,qfq'
        r = urllib.request.urlopen(urllib.request.Request(u, headers={'User-Agent':'Mozilla/5.0'}), timeout=10)
        d = json.loads(r.read())['data']['sz000001']['qfqday']
        return d[-1][0] == ds
    except:
        return True

if not _is_trading_day():
    print(f'{datetime.date.today()} 非交易日，跳过')
    sys.exit(0)

DB = 'quant.db'

def get_price(code):
    prefix = 'sh' if code.startswith('6') else 'sz'
    url = f'https://qt.gtimg.cn/q={prefix}{code}'
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    resp = urllib.request.urlopen(req, timeout=10).read().decode('gbk')
    parts = resp.split('~')
    if len(parts) > 3:
        p = parts[3].strip()
        if p and all(c in '0123456789.' for c in p):
            return round(float(p), 2)
    return None

c = sqlite3.connect(DB)
codes = set()
for r in c.execute('SELECT stock_code FROM strategy_positions'): codes.add(r[0])
for r in c.execute('SELECT stock_code FROM user_holdings'): codes.add(r[0])

updated = 0
for code in sorted(codes):
    price = get_price(code)
    if price:
        c.execute('UPDATE strategy_positions SET current_price=? WHERE stock_code=?', (price, code))
        c.execute('UPDATE user_holdings SET current_price=? WHERE stock_code=?', (price, code))
        updated += 1
c.commit()
c.close()
print(f'{updated} prices updated at {__import__("datetime").datetime.now()}')
