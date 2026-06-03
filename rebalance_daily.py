#!/usr/bin/env python3
"""
rebalance_daily.py - 动态调仓引擎（v2.2）
每天15:35运行，替代原 rebalance_20d.py

功能：
1. 每日评估持仓 vs 信号池 → 生成决策
2. 模拟盘自动执行（加仓/减仓/换股/持有）
3. 生成交易指令文件 trade_orders.json（供QMT读取）
4. 推送决策报告到手机
5. 用户跟随模式下自动映射用户仓
6. 写 strategy_log

调仓逻辑：
- 20天为基准锚，实际10~30天动态
- 决策 = f(信号池评分, 持仓评分, 大盘趋势, 持仓天数)
"""
import json, urllib.request, sqlite3, os, sys, datetime, math

os.chdir('/var/www/quant_platform')
DB = 'quant.db'
INITIAL_CAPITAL = 150000
TOP_N = 5

COMMISSION = 0.00025
STAMP_TAX = 0.001
SLIPPAGE = 0.003

# ============ 决策参数 ============
MIN_HOLD_DAYS = 10       # 最短持有天数
MAX_HOLD_DAYS = 30       # 最长持有天数（强制换股）
REBALANCE_BASE = 20      # 基准锚

# 动态决策阈值
SCORE_GAP_MIN = 3.0      # 新候选比现有持仓高X分才值得换
ALERT_PNL_HIGH = 15.0    # 接近止盈阈值
ALERT_PNL_LOW = -6.0     # 接近止损阈值


def today_str():
    return datetime.date.today().strftime('%Y-%m-%d')


def get_trading_days_since(date_str):
    """计算自某天以来的交易日数"""
    try:
        url = 'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sz000001,day,,,60,qfq'
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        resp = urllib.request.urlopen(req, timeout=10).read().decode('utf-8')
        data = json.loads(resp)
        days = [d[0] for d in data['data']['sz000001']['qfqday']]
        return sum(1 for d in days if d > date_str)
    except:
        return 99  # API失败默认允许


def get_latest_signal_pool(conn):
    """获取最新信号池"""
    latest_date = conn.execute("SELECT MAX(date) FROM signal_pool").fetchone()[0]
    if not latest_date:
        return None, []
    stocks = conn.execute(
        "SELECT * FROM signal_pool WHERE date=? ORDER BY score DESC LIMIT ?",
        (latest_date, TOP_N)
    ).fetchall()
    return latest_date, list(stocks)


def get_current_positions(conn):
    """获取当前持仓"""
    return conn.execute(
        "SELECT * FROM strategy_positions WHERE sell_date IS NULL"
    ).fetchall()


def get_user_holdings(conn):
    """获取用户持仓（未卖出的）"""
    return conn.execute(
        "SELECT * FROM user_holdings WHERE sell_date IS NULL"
    ).fetchall()


def score_position(pos):
    """给一个持仓打分（用于和信号池对比）"""
    cp = pos['current_price'] or pos['buy_price'] or 0
    bp = pos['buy_price'] or 0
    if bp <= 0:
        return 0
    pnl = (cp - bp) / bp * 100
    # 持仓评分 = 浮盈贡献（太高的要止盈了反而低分）+ 持有天数因素
    score = 0
    if pnl > 0 and pnl < 20:
        score = pnl * 0.5  # 浮盈越多分越高
    elif pnl >= 20:
        score = 5.0  # 接近止盈，评分降低
    elif pnl <= -8:
        score = -5.0  # 接近止损，负分
    else:
        score = pnl * 0.3
    return max(-10, min(10, score))


def evaluate_portfolio_health(positions, signal_pool_top):
    """评估当前持仓健康度，返回决策"""
    result = {
        'total_assets': INITIAL_CAPITAL,
        'holdings_count': len(positions),
        'avg_hold_days': 0,
        'portfolio_score': 0,
        'signal_score': 0,
        'should_rebalance': False,
        'rebalance_reason': '',
        'trades': [],       # 要执行的操作
        'alerts': [],       # 预警信息
        'suggestions': [],  # 对用户仓的建议
    }
    
    if not positions:
        result['should_rebalance'] = True
        result['rebalance_reason'] = '空仓，需要建仓'
        return result
    
    # 计算持仓评分
    total_score = 0
    total_days = 0
    worst_pos = None
    worst_score = 10
    
    for p in positions:
        s = score_position(p)
        total_score += s
        try:
            days = (datetime.datetime.strptime(today_str(), '%Y-%m-%d') -
                    datetime.datetime.strptime(p['buy_date'], '%Y-%m-%d')).days
            total_days += days
        except:
            days = 0
            total_days += 0
        
        # 最大持有天数强制换股
        trade_days = get_trading_days_since(p['buy_date'])
        if trade_days >= MAX_HOLD_DAYS:
            result['trades'].append({
                'action': 'sell', 'code': p['stock_code'],
                'name': p['stock_name'], 'shares': p['quantity'] or 100,
                'price': p['current_price'] or p['buy_price'],
                'reason': f'超时强制换股（已持有{trade_days}个交易日）',
                'for_sim': True, 'for_user': True,
            })
            result['should_rebalance'] = True
            result['rebalance_reason'] = f'{p["stock_name"]}超时强制换股'
        
        if s < worst_score:
            worst_score = s
            worst_pos = p
    
    result['portfolio_score'] = round(total_score / len(positions), 1) if positions else 0
    result['avg_hold_days'] = total_days // len(positions) if positions else 0
    
    # 信号池评分
    if signal_pool_top:
        result['signal_score'] = round(sum(s['score'] for s in signal_pool_top) / len(signal_pool_top), 1)
    
    # 评分差距大 → 换股
    if signal_pool_top and result['signal_score'] - result['portfolio_score'] >= SCORE_GAP_MIN:
        # 找到最差的持仓替换
        if worst_pos:
            replace_candidate = signal_pool_top[0]
            pnl = 0
            if worst_pos['buy_price'] and worst_pos['current_price']:
                pnl = (worst_pos['current_price'] - worst_pos['buy_price']) / worst_pos['buy_price'] * 100
            result['trades'].append({
                'action': 'sell', 'code': worst_pos['stock_code'],
                'name': worst_pos['stock_name'], 'shares': worst_pos['quantity'] or 100,
                'price': worst_pos['current_price'] or worst_pos['buy_price'],
                'reason': f'评分差{result["signal_score"] - result["portfolio_score"]}分，换入评分更高的候选',
                'for_sim': True, 'for_user': True,
                'user_pnl': f'{pnl:+.1f}%',
            })
            result['trades'].append({
                'action': 'buy', 'code': replace_candidate['stock_code'],
                'name': replace_candidate['stock_name'],
                'price': replace_candidate['price'],
                'score': replace_candidate['score'],
                'news_tag': replace_candidate.get('news_tag', ''),
                'reason': f'新候选评分{replace_candidate["score"]}，持仓评分{worst_score}',
                'for_sim': True, 'for_user': True,
            })
            result['should_rebalance'] = True
            result['rebalance_reason'] = f'评分差距{result["signal_score"] - result["portfolio_score"]}分，最优候选替换最差持仓'
    
    # 空仓但信号池有候选 → 建仓
    if result['holdings_count'] < TOP_N and signal_pool_top:
        need = TOP_N - result['holdings_count']
        for s in signal_pool_top[:need]:
            if s['stock_code'] not in [p['stock_code'] for p in positions]:
                result['trades'].append({
                    'action': 'buy', 'code': s['stock_code'],
                    'name': s['stock_name'],
                    'price': s['price'],
                    'score': s['score'],
                    'news_tag': s.get('news_tag', ''),
                    'reason': f'建仓，信号池评分{s["score"]}',
                    'for_sim': True, 'for_user': True,
                })
                result['should_rebalance'] = True
                result['rebalance_reason'] = f'持仓不足{TOP_N}只，补充建仓'
    
    # 预警
    for p in positions:
        cp = p['current_price'] or p['buy_price'] or 0
        bp = p['buy_price'] or 0
        if bp > 0:
            pnl = (cp - bp) / bp * 100
            if pnl >= ALERT_PNL_HIGH:
                result['alerts'].append(f'⚠️ {p["stock_name"]} 浮盈{pnl:.1f}%，接近止盈线')
            elif pnl <= ALERT_PNL_LOW:
                result['alerts'].append(f'⚠️ {p["stock_name"]} 浮亏{pnl:.1f}%，接近止损线')
    
    return result


def execute_sim_trades(conn, decision, today):
    """执行模拟盘操作"""
    trades_done = []
    
    for t in decision['trades']:
        if not t.get('for_sim'):
            continue
        
        if t['action'] == 'sell':
            code = t['code']
            pos = conn.execute(
                "SELECT * FROM strategy_positions WHERE stock_code=? AND sell_date IS NULL",
                (code,)
            ).fetchone()
            if not pos:
                continue
            
            qty = t.get('shares', pos['quantity'] or 100)
            price = t.get('price', pos['current_price'] or pos['buy_price'])
            
            cost = price * qty * (COMMISSION + STAMP_TAX + SLIPPAGE)
            sell_total = price * qty - cost
            buy_total = pos['buy_price'] * qty * (1 + COMMISSION + SLIPPAGE)
            profit_amount = sell_total - buy_total
            profit_pct = (sell_total / buy_total - 1) * 100
            
            try:
                hold_days = (datetime.datetime.strptime(today, '%Y-%m-%d') -
                            datetime.datetime.strptime(pos['buy_date'], '%Y-%m-%d')).days
            except:
                hold_days = 0
            
            conn.execute(
                "UPDATE strategy_positions SET sell_date=?, sell_price=?, current_price=? WHERE id=?",
                (today, price, price, pos['id'])
            )
            conn.execute(
                "INSERT INTO trade_records (stock_code, stock_name, buy_date, buy_price, "
                "sell_date, sell_price, quantity, hold_days, profit_pct, profit_amount, exit_reason) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (pos['stock_code'], pos['stock_name'], pos['buy_date'], pos['buy_price'],
                 today, price, qty, hold_days,
                 round(profit_pct, 2), round(profit_amount, 2), t['reason'][:30])
            )
            trades_done.append(f'🔴 卖出 {pos["stock_name"]}（{code}）收益{profit_pct:+.1f}% · {t["reason"]}')
            print(f"  卖出 {code} {pos['stock_name']} 收益{profit_pct:+.1f}% - {t['reason']}")
        
        elif t['action'] == 'buy':
            code = t['code']
            name = t['name']
            price = t['price']
            score = t.get('score', 0)
            
            # 计算仓位
            per_value = INITIAL_CAPITAL * 0.9 / TOP_N
            shares = max(100, int(per_value / price / 100) * 100)
            shares = min(shares, int(INITIAL_CAPITAL * 0.9 / price))  # 总资金限制
            
            conn.execute(
                "INSERT INTO strategy_positions (stock_code, stock_name, buy_date, buy_price, quantity, current_price, note) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (code, name, today, price, shares, price, f"评分{score}")
            )
            news_info = f' [{t.get("news_tag", "")}]' if t.get('news_tag') else ''
            trades_done.append(f'🟢 买入 {name}（{code}）¥{price}×{shares}股 评分{score}{news_info} · {t["reason"]}')
            print(f"  买入 {code} {name} ¥{price}×{shares} 评分{score} - {t['reason']}")
    
    return trades_done


def generate_trade_orders(decision, today):
    """生成交易指令文件（供QMT读取）"""
    orders = []
    for t in decision['trades']:
        orders.append({
            'date': today,
            'time': datetime.datetime.now().strftime('%H:%M:%S'),
            'action': t['action'],
            'stock_code': t['code'],
            'stock_name': t.get('name', ''),
            'price': t.get('price', 0),
            'shares': t.get('shares', 100),
            'reason': t['reason'],
            'status': 'pending',
        })
    
    # 同时写入文件（服务器和本地各一份）
    data = {
        'generated_at': datetime.datetime.now().isoformat(),
        'date': today,
        'orders': orders,
        'summary': {
            'total_orders': len(orders),
            'buys': sum(1 for o in orders if o['action'] == 'buy'),
            'sells': sum(1 for o in orders if o['action'] == 'sell'),
        }
    }
    
    with open('trade_orders.json', 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    
    return data


def push_decision_report(decision, trades_done, today):
    """推送决策报告到手机"""
    from push import send_text
    
    msg = f"**📋 明势量化 · 动态调仓报告**\n📅 {today}\n\n"
    
    if decision['should_rebalance']:
        msg += f"**🔧 今日执行：{decision['rebalance_reason']}**\n\n"
        for td in trades_done:
            msg += f"{td}\n"
        msg += "\n"
    else:
        msg += "**🧘 今日无需调仓**\n"
        msg += f"持仓评分 {decision['portfolio_score']} · 信号池评分 {decision['signal_score']}\n\n"
    
    # 预警
    for a in decision.get('alerts', []):
        msg += f"{a}\n"
    if decision.get('alerts'):
        msg += "\n"
    
    # 建议
    for s in decision.get('suggestions', []):
        msg += f"💡 {s}\n"
    
    msg += f"\n📄 交易指令已生成（trade_orders.json）\n"
    msg += "⚠️ 以上为模拟盘操作，仅供参考"
    
    # 推送给所有已配置用户
    conn = sqlite3.connect(DB)
    cur = conn.execute(
        "SELECT feishu_webhook, wecom_webhook FROM user_push_settings WHERE push_signal=1"
    )
    pushed = 0
    for r in cur.fetchall():
        wh = r[1] or r[0] or ''
        method = 'wecom' if r[1] else 'feishu'
        if wh:
            send_text(msg, wh, title='📋 明势量化·调仓报告', method=method)
            pushed += 1
    conn.close()
    print(f"决策报告已推送给 {pushed} 个用户")


def follow_user_holdings(conn, decision, today):
    """用户跟随模式下，将模拟盘操作映射到用户仓"""
    for t in decision['trades']:
        if not t.get('for_user'):
            continue
        
        if t['action'] == 'sell':
            code = t['code']
            # 只对开启了"同步策略"的用户执行
            users = conn.execute(
                "SELECT u.id FROM users u "
                "JOIN user_push_settings p ON u.id=p.user_id "
                "WHERE p.follow_strategy=1"
            ).fetchall()
            
            for u in users:
                user_pos = conn.execute(
                    "SELECT * FROM user_holdings WHERE user_id=? AND stock_code=? AND sell_date IS NULL",
                    (u['id'], code)
                ).fetchone()
                if user_pos:
                    qty = user_pos['quantity'] or 100
                    price = t.get('price', user_pos['current_price'] or user_pos['buy_price'])
                    
                    cost = price * qty * (COMMISSION + STAMP_TAX + SLIPPAGE)
                    sell_total = price * qty - cost
                    buy_total = user_pos['buy_price'] * qty * (1 + COMMISSION + SLIPPAGE)
                    profit_amount = sell_total - buy_total
                    profit_pct = (sell_total / buy_total - 1) * 100
                    
                    try:
                        hold_days = (datetime.datetime.strptime(today, '%Y-%m-%d') -
                                    datetime.datetime.strptime(user_pos['buy_date'], '%Y-%m-%d')).days
                    except:
                        hold_days = 0
                    
                    conn.execute(
                        "UPDATE user_holdings SET sell_date=?, sell_price=?, current_price=? WHERE id=?",
                        (today, price, price, user_pos['id'])
                    )
                    decision['suggestions'].append(
                        f'用户{u["id"]}持仓{code}已跟随卖出，收益{profit_pct:+.1f}%')
                    print(f"  用户{u['id']} 跟随卖出 {code}")
        
        elif t['action'] == 'buy':
            code = t['code']
            name = t['name']
            price = t['price']
            
            users = conn.execute(
                "SELECT u.id FROM users u "
                "JOIN user_push_settings p ON u.id=p.user_id "
                "WHERE p.follow_strategy=1"
            ).fetchall()
            
            for u in users:
                # 检查是否已有该股票
                existing = conn.execute(
                    "SELECT id FROM user_holdings WHERE user_id=? AND stock_code=? AND sell_date IS NULL",
                    (u['id'], code)
                ).fetchone()
                if existing:
                    continue
                
                per_value = INITIAL_CAPITAL * 0.9 / TOP_N
                shares = max(100, int(per_value / price / 100) * 100)
                
                conn.execute(
                    "INSERT INTO user_holdings (user_id, stock_code, stock_name, buy_date, buy_price, quantity, current_price) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (u['id'], code, name, today, price, shares, price)
                )
                decision['suggestions'].append(
                    f'用户{u["id"]}已跟随买入{name}({code}) ¥{price}×{shares}股')
                print(f"  用户{u['id']} 跟随买入 {code} {name}")


def write_strategy_log(conn, today, decision, trades_done):
    """写策略日志"""
    extra = {
        'should_rebalance': decision['should_rebalance'],
        'reason': decision['rebalance_reason'],
        'portfolio_score': decision['portfolio_score'],
        'signal_score': decision['signal_score'],
        'trades_count': len(decision['trades']),
        'alerts_count': len(decision.get('alerts', [])),
        'holdings_count': decision['holdings_count'],
        'trades': [{'action': t['action'], 'code': t['code'], 'reason': t['reason']} for t in decision['trades']],
    }
    conn.execute(
        "INSERT INTO strategy_log (date, log_type, content, extra_data) VALUES (?, 'rebalance', ?, ?)",
        (today, ' | '.join(trades_done) if trades_done else '无需调仓', json.dumps(extra))
    )


def main():
    today = today_str()
    print(f"=== 明势量化动态调仓 === {today}")
    
    if datetime.date.today().weekday() >= 5:
        print("非交易日，跳过")
        return
    
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    
    # 获取信号池和当前持仓
    latest_date, signal_pool = get_latest_signal_pool(conn)
    positions = get_current_positions(conn)
    
    print(f"信号池日期: {latest_date or '无'}")
    print(f"当前持仓: {len(positions)} 只")
    
    # 评估
    decision = evaluate_portfolio_health(positions, signal_pool)
    print(f"持仓评分: {decision['portfolio_score']}")
    print(f"信号评分: {decision['signal_score']}")
    print(f"需要调仓: {decision['should_rebalance']}")
    if decision['rebalance_reason']:
        print(f"原因: {decision['rebalance_reason']}")
    
    # 执行模拟盘
    trades_done = []
    if decision['should_rebalance'] and decision['trades']:
        trades_done = execute_sim_trades(conn, decision, today)
    
    # 用户跟随
    follow_user_holdings(conn, decision, today)
    
    conn.commit()
    
    # 生成交易指令文件
    order_data = generate_trade_orders(decision, today)
    print(f"交易指令: {len(order_data['orders'])} 条")
    
    # 写策略日志
    write_strategy_log(conn, today, decision, trades_done)
    conn.commit()
    
    # 推送报告
    push_decision_report(decision, trades_done, today)
    
    conn.close()
    print("=== 调仓完成 ===")


if __name__ == '__main__':
    main()
