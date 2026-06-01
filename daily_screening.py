#!/usr/bin/env python3
"""
daily_screening.py
盘后筛选脚本：交易日15:35运行
1. 拉取全市场股票日K线数据
2. 按策略因子评分，选出Top 5
3. 写入 strategy_positions 表
4. 为次日09:15早盘推送做准备

策略参数（v2.0）：
  - 股票池：沪市主板(6xxxxx) + 深市主板(00xxxx)
  - 买入条件：MA5>MA10>MA20 + 收盘价>MA60 + 量增>7% + 涨幅0~10%
  - 评分：MA强度x0.4 + 量增长x0.3 + 涨幅x0.3
  - Top 5，等权
"""

import json, urllib.request, sqlite3, os, sys, datetime

os.chdir('/var/www/quant_platform')
DB = 'quant.db'

# ============ 配置 ============
INITIAL_CAPITAL = 150000
MIN_KLINE_DAYS = 70
TOP_N = 5
VOL_GROWTH_MIN = 1.07
RISE_3D_MAX = 10.0

# 权重
W_MA = 0.4
W_VOL = 0.3
W_RISE = 0.3

# ============ 交易日判断 ============
def is_trading_day():
    """检查今天是否为交易日"""
    today = datetime.date.today()
    ds = today.strftime('%Y-%m-%d')
    if today.weekday() >= 5:
        return False
    try:
        url = 'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sz000001,day,,,5,qfq'
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        resp = urllib.request.urlopen(req, timeout=10).read().decode('utf-8')
        data = json.loads(resp)
        return data['data']['sz000001']['qfqday'][-1][0] == ds
    except:
        return True  # API失败默认允许

# ============ 数据获取 ============
kline_cache = {}

def get_kline(code):
    """获取股票日K线数据（前复权）"""
    if code in kline_cache:
        return kline_cache[code]
    
    prefix = 'sh' if code.startswith('6') else 'sz'
    url = f'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={prefix}{code},day,,,400,qfq'
    
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        resp = urllib.request.urlopen(req, timeout=10).read().decode('utf-8')
        data = json.loads(resp)
        days = data['data'][f'{prefix}{code}']['qfqday']
        result = []
        for d in days:
            result.append({
                'date': d[0],
                'open': float(d[1]),
                'close': float(d[2]),
                'high': float(d[3]),
                'low': float(d[4]),
                'volume': float(d[5])
            })
        kline_cache[code] = result
        return result
    except Exception as e:
        kline_cache[code] = None
        return None

# ============ 策略筛选 ============
def calc_ma(data, n):
    """计算移动平均线"""
    if len(data) < n:
        return None
    return sum(d['close'] for d in data[-n:]) / n

def screen_stocks():
    """筛选股票，返回评分最高的 Top N"""
    conn = sqlite3.connect(DB)
    stocks = conn.execute('SELECT code, name FROM stock_list ORDER BY code').fetchall()
    conn.close()
    
    candidates = []
    errors = []
    
    for code, name in stocks:
        # 只做沪市主板和深市主板
        if code.startswith('3') or code.startswith('688'):
            continue
        
        kline = get_kline(code)
        if kline is None or len(kline) < MIN_KLINE_DAYS:
            continue
        
        today_idx = len(kline) - 1
        today = kline[today_idx]
        lookback = kline[:today_idx + 1]
        
        # 计算均线
        ma5 = calc_ma(lookback, 5)
        ma10 = calc_ma(lookback, 10)
        ma20 = calc_ma(lookback, 20)
        ma60 = calc_ma(lookback, 60)
        
        if None in (ma5, ma10, ma20, ma60):
            continue
        
        # 条件1：均线多头排列
        if not (ma5 > ma10 > ma20):
            continue
        
        # 条件2：收盘价在MA60上方
        if today['close'] < ma60:
            continue
        
        # 条件3：成交量增长 > 7%
        if len(lookback) < 10:
            continue
        recent_vol = sum(lookback[-5:][i]['volume'] for i in range(5))
        prev_vol = sum(lookback[-10:-5][i]['volume'] for i in range(5))
        if prev_vol == 0:
            continue
        vol_growth = recent_vol / prev_vol
        if vol_growth < VOL_GROWTH_MIN:
            continue
        
        # 条件4：近3日涨幅 0%~10%
        if len(lookback) < 4:
            continue
        rise_3d = (today['close'] - lookback[-4]['close']) / lookback[-4]['close'] * 100
        if rise_3d < 0 or rise_3d > RISE_3D_MAX:
            continue
        
        # 综合评分
        ma_strength = (ma5 - ma20) / ma20 * 100
        score = ma_strength * W_MA + (vol_growth - 1) * 100 * W_VOL + rise_3d * W_RISE
        
        candidates.append({
            'code': code,
            'name': name,
            'score': round(score, 2),
            'price': today['close'],
            'ma5': round(ma5, 2),
            'ma10': round(ma10, 2),
            'ma20': round(ma20, 2),
            'vol_growth': round(vol_growth, 2),
            'rise_3d': round(rise_3d, 2),
        })
    
    # 按评分排序取 Top N
    candidates.sort(key=lambda x: -x['score'])
    top = candidates[:TOP_N]
    
    return top, len(candidates), len(errors)

# ============ 更新数据库 ============
def update_strategy_positions(top_stocks, today_str):
    """将筛选结果写入 strategy_positions 表"""
    conn = sqlite3.connect(DB)
    
    # 清空旧的策略持仓
    conn.execute('DELETE FROM strategy_positions')
    
    # 插入新的Top N
    # 每只持仓价值 = 初始资金 * 90% / 持股数
    # 用当前价格反算股数（整百为单位）
    per_value = INITIAL_CAPITAL * 0.9 / TOP_N
    shares_per_stock = int(per_value / s['price'] / 100) * 100
    shares_per_stock = max(100, shares_per_stock)
    
    for i, s in enumerate(top_stocks):
        conn.execute(
            'INSERT INTO strategy_positions (stock_code, stock_name, buy_date, buy_price, quantity, current_price) VALUES (?, ?, ?, ?, ?, ?)',
            (s['code'], s['name'], today_str, s['price'], shares_per_stock, s['price'])
        )
    
    conn.commit()
    conn.close()
    return shares_per_stock

# ============ 推送消息生成 ============
def build_push_message(top_stocks, total_screened, today_str, next_trade_date):
    """生成推送消息体"""
    lines = []
    lines.append(f'📊 明势量化 · {today_str} 盘后筛选完成')
    lines.append(f'')
    lines.append(f'今日扫描 {total_screened} 支股票')
    lines.append(f'满足全部条件：{len(top_stocks)} 支')
    lines.append(f'')
    
    if top_stocks:
        lines.append(f'🏆 策略推荐 Top {len(top_stocks)}：')
        for i, s in enumerate(top_stocks, 1):
            lines.append(f'  {i}. {s["name"]}（{s["code"]}）')
            lines.append(f'    评分 {s["score"]} · 现价 ¥{s["price"]}')
            lines.append(f'    MA强度 {s["ma5"]}/{s["ma10"]}/{s["ma20"]} · 量增{int((s["vol_growth"]-1)*100)}% · 涨幅{s["rise_3d"]}%')
            lines.append(f'')
    else:
        lines.append(f'⚠️ 今日无满足条件的股票')
        lines.append(f'  建议暂时空仓等待')
        lines.append(f'')
    
    lines.append(f'⏰ 请在 {next_trade_date} 09:30 开盘后操作')
    lines.append(f'💡 建议机械执行，不要择时')
    lines.append(f'⚠️ 仅供参考，风险自担')
    
    return '\n'.join(lines)

# ============ 主流程 ============
def main():
    print(f'=== 明势量化盘后筛选 ===')
    print(f'时间：{datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")}')
    
    # 判断交易日
    if '--force' not in sys.argv and not is_trading_day():
        print(f'今天非交易日，跳过筛选（加 --force 强制运行）')
        return
    
    today = datetime.date.today()
    today_str = today.strftime('%Y-%m-%d')
    
    # 计算下一个交易日
    next_day = today + datetime.timedelta(days=1)
    while next_day.weekday() >= 5:  # 跳过周末
        next_day += datetime.timedelta(days=1)
    next_trade_str = next_day.strftime('%Y-%m-%d')
    
    print(f'交易日：{today_str}')
    print(f'下一个交易日：{next_trade_str}')
    print()
    
    # 筛选
    print(f'正在扫描股票池...')
    top_stocks, total_screened, _ = screen_stocks()
    
    print(f'扫描完成：{total_screened} 支')
    print()
    
    if top_stocks:
        print(f'🏆 策略推荐 Top {len(top_stocks)}：')
        for i, s in enumerate(top_stocks, 1):
            print(f'  {i}. {s["name"]}（{s["code"]}）评分 {s["score"]} 现价 ¥{s["price"]}')
            print(f'     MA: {s["ma5"]}/{s["ma10"]}/{s["ma20"]} 量增{int((s["vol_growth"]-1)*100)}% 涨{s["rise_3d"]}%')
        
        # 写入策略持仓
        shares = update_strategy_positions(top_stocks, today_str)
        print(f'\n✅ 已写入 strategy_positions 表，每支 {shares} 股')
        
        # 刷新行情价
        print(f'正在刷新行情价...')
        for s in top_stocks:
            prefix = 'sh' if s['code'].startswith('6') else 'sz'
            try:
                url = f'https://qt.gtimg.cn/q={prefix}{s["code"]}'
                req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
                resp = urllib.request.urlopen(req, timeout=5).read().decode('gbk')
                parts = resp.split('~')
                if len(parts) > 3:
                    p = parts[3].strip()
                    if p and all(c in '0123456789.' for c in p):
                        cur_price = round(float(p), 2)
                        conn = sqlite3.connect(DB)
                        conn.execute('UPDATE strategy_positions SET current_price=? WHERE stock_code=?', (cur_price, s['code']))
                        conn.commit()
                        conn.close()
                        print(f'  {s["code"]} {s["name"]}: ¥{cur_price}')
            except:
                pass
    else:
        print('⚠️ 没有满足条件的股票')
    
    # 生成推送消息
    push_msg = build_push_message(top_stocks, total_screened, today_str, next_trade_str)
    print(f'\n=== 推送消息 ===')
    print(push_msg)
    
    # 保存推送消息到文件（供早盘推送使用）
    with open(f'push_draft_{today_str}.txt', 'w', encoding='utf-8') as f:
        f.write(push_msg)
    print(f'\n✅ 推送草稿已保存到 push_draft_{today_str}.txt')

if __name__ == '__main__':
    main()
