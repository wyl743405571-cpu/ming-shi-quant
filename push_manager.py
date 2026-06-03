#!/usr/bin/env python3
# Push manager - morning report & signal push
import sys, os, sqlite3
from datetime import datetime

BASE = "/var/www/quant_platform"
sys.path.insert(0, BASE)
DB = os.path.join(BASE, "quant.db")
IC = 150000

def get_stats():
    try:
        conn = sqlite3.connect(DB)
        cur = conn.execute("SELECT COUNT(*),COALESCE(SUM(profit_amount),0),COALESCE(SUM(CASE WHEN profit_amount>0 THEN 1 ELSE 0 END),0) FROM trade_records")
        row = cur.fetchone()
        conn.close()
        n, pnl, w = (row[0] or 0), (row[1] or 0), (row[2] or 0)
        l = n - w
        ret = pnl / IC * 100 if IC else 0
        wr = w / n * 100 if n else 0
        return {
            "trades": n, "wins": w, "losses": l,
            "win_rate": round(wr, 1), "return_pct": round(ret, 1), "pnl": round(pnl)
        }
    except Exception as e:
        return {"trades": 0, "wins": 0, "losses": 0, "win_rate": 0, "return_pct": 0, "pnl": 0}

def get_screening():
    """获取最新选股结果"""
    try:
        conn = sqlite3.connect(DB)
        rows = conn.execute(
            "SELECT stock_code, stock_name, buy_date, buy_price, current_price "
            "FROM strategy_positions ORDER BY id DESC LIMIT 5"
        ).fetchall()
        conn.close()
        return rows
    except:
        return []

def get_users():
    conn = sqlite3.connect(DB)
    t = datetime.now().strftime("%Y-%m-%d")
    cur = conn.execute(
        "SELECT u.id,u.username,u.is_paid,p.feishu_webhook,p.wecom_webhook,p.push_method "
        "FROM users u LEFT JOIN user_push_settings p ON u.id=p.user_id "
        "WHERE p.id IS NOT NULL AND (u.is_paid=1 OR u.trial_end>=?)", (t,))
    users = []
    for r in cur.fetchall():
        webhook = r[4] or r[3] or ""  # wecom优先, 否则feishu
        method = r[5] or "feishu"
        if r[4]: method = "wecom"
        users.append({"id": r[0], "username": r[1], "is_paid": r[2], "webhook": webhook, "method": method})
    conn.close()
    return users

def send(users, kind="morning"):
    for u in users:
        wh = u.get("webhook", "")
        if not wh:
            continue
        print("  Send to", u["username"])
        if "--dry" not in sys.argv:
            try:
                from push import send_text
                from news_fetcher import fetch_market_overview
                s = get_stats()
                positions = get_screening()
                today = datetime.now().strftime("%Y-%m-%d")
                today_short = datetime.now().strftime("%m-%d")

                if kind == "morning":
                    msg = f"**📊 明势量化 · 盘前早报 {today_short}**\n\n"
                    
                    # 隔夜美股
                    try:
                        mkt = fetch_market_overview()
                        if mkt:
                            msg += "**🌙 隔夜美股**\n"
                            for k in ['道琼斯', '纳斯达克', '标普500']:
                                if k in mkt:
                                    msg += f"{mkt[k]}\n"
                            msg += "\n"
                    except:
                        pass
                    
                    # 事件关注池
                    try:
                        conn = sqlite3.connect(DB)
                        wd = conn.execute("SELECT MAX(date) FROM watch_pool").fetchone()[0]
                        if wd:
                            watch = conn.execute(
                                "SELECT stock_name, stock_code, news_title, ma_status FROM watch_pool WHERE date=? ORDER BY score DESC LIMIT 5",
                                (wd,)
                            ).fetchall()
                            if watch:
                                msg += "**📡 今日事件关注**\n"
                                for w in watch:
                                    msg += f"· {w[0]}（{w[1]}）📰 {w[2][:25]}\n  {w[3]}\n"
                                msg += "\n"
                        conn.close()
                    except:
                        pass
                    
                    # 昨日信号池
                    try:
                        conn = sqlite3.connect(DB)
                        ld = conn.execute("SELECT MAX(date) FROM signal_pool").fetchone()[0]
                        if ld:
                            sigs = conn.execute(
                                "SELECT stock_name, stock_code, score, news_tag FROM signal_pool WHERE date=? ORDER BY score DESC LIMIT 5",
                                (ld,)
                            ).fetchall()
                            if sigs:
                                msg += "**🔥 策略信号**（最新）\n"
                                for sig in sigs:
                                    tag = sig[3] or ''
                                    msg += f"· {tag} {sig[0]}（{sig[1]}）评分{sig[2]}\n"
                                msg += "\n"
                        conn.close()
                    except:
                        pass
                    
                    # 持仓预警
                    if positions:
                        alert_lines = []
                        for p in positions:
                            cur = p[4] or p[3] or 0
                            bp = p[3] or 0
                            if bp > 0:
                                pnl = (cur - bp) / bp * 100
                                if pnl >= 15:
                                    alert_lines.append(f"· ⚠️ {p[1]}（{p[0]}）浮盈{pnl:.1f}%，接近止盈")
                                elif pnl <= -6:
                                    alert_lines.append(f"· ⚠️ {p[1]}（{p[0]}）浮亏{pnl:.1f}%，接近止损")
                        if alert_lines:
                            msg += "**⚠️ 今日关注**\n" + '\n'.join(alert_lines) + "\n\n"
                    
                    msg += f"累计收益 **+{s['return_pct']}%** | 胜率 **{s['win_rate']}%**\n"
                    msg += "⚠️ 仅供参考 · 投资有风险"

                elif kind == "signal":
                    msg = f"**📡 选股信号 · {today_short}**\n\n"
                    if positions:
                        msg += "**今日推荐：**\n"
                        for p in positions:
                            bp = p[3] or 0
                            cur = p[4] or bp
                            pnl = (cur - bp) / bp * 100 if bp > 0 else 0
                            pnl_str = f"+{pnl:.1f}%" if pnl >= 0 else f"{pnl:.1f}%"
                            msg += f"· {p[1]}（{p[0]}）买入 ¥{bp} | 现价 ¥{cur} | {pnl_str}\n"
                    else:
                        msg += "暂无选股结果，等待下次调仓。\n"
                    msg += f"\n回测累计：+{s['return_pct']}%（{s['trades']}笔）"

                send_text(msg, webhook=wh, title="明势量化", method=u.get("method", "feishu"))
            except Exception as e:
                print("  Error:", e)

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "test"
    users = get_users()
    print("Users:", len(users))

    if cmd == "test":
        for u in users:
            wh = u.get("webhook", "")
            print(" ", u["username"], "wh=", wh[:20] if wh else "none")
        s = get_stats()
        print(f"Stats: {s['trades']}笔 +{s['return_pct']}% 胜率{s['win_rate']}%")
    elif cmd == "morning":
        send(users, "morning")
    elif cmd == "signal":
        send(users, "signal")
    else:
        print("Usage:", sys.argv[0], "[morning|signal|test]")
