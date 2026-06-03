#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
明势量化 - 量化策略服务平台（本地验证版）
功能：用户注册/登录、选股池展示、信号推送、试用期限管理
运行：python app.py（本地 http://localhost:5001）
"""

import os, json
import urllib.request
import re
import sqlite3
import hashlib
import secrets
from datetime import datetime, timedelta
from functools import wraps

from flask import Flask, render_template, request, redirect, url_for, session, jsonify, flash
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "dev_secret_key_2026"

# ============ 交易日判断工具 ============
def check_trading_day(d=None):
    """判断指定日期是否为A股交易日，通过查询最近5条日K线"""
    import json, urllib.request, datetime
    if d is None: d = datetime.date.today()
    ds = d.strftime('%Y-%m-%d') if hasattr(d, 'strftime') else str(d)[:10]
    try:
        r = urllib.request.urlopen(urllib.request.Request(
            'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sz000001,day,,,5,qfq',
            headers={'User-Agent':'Mozilla/5.0'}), timeout=5).read()
        days = json.loads(r)['data']['sz000001']['qfqday']
        # 检查传入日期是否在最近5条K线中（不只查最后一条）
        for kline in days:
            if kline[0] == ds:
                return True
        return False
    except: return True



# ============ 配置 ============
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "quant.db")
INITIAL_CAPITAL = 150000  # 初始资金 ¥15万
FEISHU_WEBHOOK = ""  # 飞书 Webhook 地址，部署时填写

# ============ 数据库初始化 ============
def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    # 用户表
    c.execute("""
    CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        username TEXT UNIQUE NOT NULL,
        password_hash TEXT NOT NULL,
        email TEXT,
        phone TEXT,
        register_date TEXT NOT NULL,
        trial_end TEXT NOT NULL,
        is_paid INTEGER DEFAULT 0,
        paid_until TEXT,
        is_admin INTEGER DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)
    # 检查是否存在管理员账号，不存在则创建
    c.execute("SELECT id FROM users WHERE is_admin=1")
    if not c.fetchone():
        admin_pw = generate_password_hash("admin123456")
        c.execute(
            "INSERT INTO users (username, password_hash, email, register_date, trial_end, is_paid, is_admin) VALUES (?, ?, ?, ?, ?, ?, ?)",
            ("admin", admin_pw, "admin@quant.com", datetime.now().strftime("%Y-%m-%d"), "2099-12-31", 1, 1)
        )
        print("[OK] 已创建管理员账号：admin / admin123456")
        print("[WARN] 请登录后立即修改密码！")
    c.execute("""
    CREATE TABLE IF NOT EXISTS signals (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        stock_code TEXT NOT NULL,
        stock_name TEXT,
        signal_type TEXT NOT NULL,  -- 'buy' / 'sell'
        price REAL,
        ma5 REAL, ma10 REAL, ma20 REAL,
        vol_ratio REAL,
        reason TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)
    # 反馈表（用户反馈/建议，含AI回复闭环）
    c.execute("""
    CREATE TABLE IF NOT EXISTS feedback (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER,
        contact TEXT,
        content TEXT NOT NULL,
        page TEXT,
        ai_suggestion TEXT,
        admin_reply TEXT,
        status TEXT DEFAULT 'new',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        replied_at TEXT
    )
    """)
    # 兼容旧表：加新列（如果不存在）
    for col in ["ai_suggestion", "admin_reply", "replied_at"]:
        try: c.execute(f"ALTER TABLE feedback ADD COLUMN {col} TEXT")
        except: pass
    # 模拟盘收益表
    c.execute("""
    CREATE TABLE IF NOT EXISTS portfolio (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        total_return REAL,
        annual_return REAL,
        max_drawdown REAL,
        sharpe_ratio REAL,
        win_rate REAL,
        total_trades INTEGER,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)
    # 交易记录表（模拟盘）
    c.execute("""
    CREATE TABLE IF NOT EXISTS trade_records (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        stock_code TEXT NOT NULL,
        stock_name TEXT,
        buy_date TEXT NOT NULL,
        buy_price REAL NOT NULL,
        sell_date TEXT,
        sell_price REAL,
        quantity INTEGER DEFAULT 100,
        hold_days INTEGER,
        profit_pct REAL,
        profit_amount REAL,
        exit_reason TEXT,
        batch_id TEXT,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)
    # 交易成本统计表
    c.execute("""
    CREATE TABLE IF NOT EXISTS cost_stats (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        period TEXT NOT NULL,
        total_trades INTEGER DEFAULT 0,
        total_cost REAL DEFAULT 0,
        total_profit REAL DEFAULT 0,
        cost_ratio REAL DEFAULT 0,
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)
    # 用户推送配置表
    c.execute("""
    CREATE TABLE IF NOT EXISTS user_push_settings (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        user_id INTEGER NOT NULL UNIQUE,
        feishu_webhook TEXT DEFAULT '',
        wxpusher_uid TEXT DEFAULT '',
        push_morning INTEGER DEFAULT 1,
        push_buy_signal INTEGER DEFAULT 1,
        push_sell_signal INTEGER DEFAULT 1,
        push_alert INTEGER DEFAULT 1,
        push_method TEXT DEFAULT 'feishu',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP,
        updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
        FOREIGN KEY (user_id) REFERENCES users(id)
    )
    """)
    # 兼容旧表结构：如果缺少 push_buy_signal/push_sell_signal 列则添加
    try:
        c.execute("ALTER TABLE user_push_settings ADD COLUMN push_buy_signal INTEGER DEFAULT 1")
    except:
        pass
    try:
        c.execute("ALTER TABLE user_push_settings ADD COLUMN push_sell_signal INTEGER DEFAULT 1")
    except:
        pass
    # 企业微信 webhook 字段
    try:
        c.execute("ALTER TABLE user_push_settings ADD COLUMN wecom_webhook TEXT DEFAULT ''")
    except:
        pass
    # push_weekly 字段
    try:
        c.execute("ALTER TABLE user_push_settings ADD COLUMN push_weekly INTEGER DEFAULT 1")
    except:
        pass
    # push_alert 字段（盘中预警）
    try:
        c.execute("ALTER TABLE user_push_settings ADD COLUMN push_alert INTEGER DEFAULT 1")
    except:
        pass
    # follow_strategy 字段（用户跟随）
    try:
        c.execute("ALTER TABLE user_push_settings ADD COLUMN follow_strategy INTEGER DEFAULT 0")
    except:
        pass
    # 股票字典表
    c.execute("""
    CREATE TABLE IF NOT EXISTS stock_list (
        code TEXT PRIMARY KEY,
        name TEXT NOT NULL
    )
    """)
    # 信号池表（daily_screening 写入，每天更新）
    c.execute("""
    CREATE TABLE IF NOT EXISTS signal_pool (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        stock_code TEXT NOT NULL,
        stock_name TEXT DEFAULT '',
        score REAL DEFAULT 0,
        price REAL DEFAULT 0,
        ma5 REAL DEFAULT 0,
        ma10 REAL DEFAULT 0,
        ma20 REAL DEFAULT 0,
        vol_growth REAL DEFAULT 0,
        rise_3d REAL DEFAULT 0,
        news_tag TEXT DEFAULT '',   -- 🔥双重确认 / 📊纯量化 / 空
        news_title TEXT DEFAULT '',
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)
    # signal_pool 迁移（老表加 news 列）
    try:
        c.execute("ALTER TABLE signal_pool ADD COLUMN news_tag TEXT DEFAULT ''")
    except: pass
    try:
        c.execute("ALTER TABLE signal_pool ADD COLUMN news_title TEXT DEFAULT ''")
    except: pass
    
    # 事件关注池（有利好但未达标）
    c.execute("""
    CREATE TABLE IF NOT EXISTS watch_pool (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        stock_code TEXT NOT NULL,
        stock_name TEXT DEFAULT '',
        news_title TEXT DEFAULT '',
        news_detail TEXT DEFAULT '',
        ma_status TEXT DEFAULT '',       -- "差1.2%突破MA20"
        score REAL DEFAULT 0,
        stage TEXT DEFAULT '观察',       -- 观察/关注/升级/失效
        upgraded_at TEXT DEFAULT NULL,   -- 升级为正式信号的时间
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)
    
    # 新闻缓存（避免重复抓取）
    c.execute("""
    CREATE TABLE IF NOT EXISTS news_cache (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        stock_code TEXT NOT NULL,
        news_date TEXT NOT NULL,
        title TEXT NOT NULL,
        source TEXT DEFAULT '',
        sentiment TEXT DEFAULT '中性',
        fetched_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)
    try:
        c.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_news_stock_title ON news_cache(stock_code, title)")
    except: pass
    
    # 策略日志（PDCA 数据源）
    c.execute("""
    CREATE TABLE IF NOT EXISTS strategy_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        log_type TEXT NOT NULL,       -- screening/recap/rebalance/alert/tuning
        content TEXT NOT NULL,
        extra_data TEXT DEFAULT '{}',  -- JSON
        created_at TEXT DEFAULT CURRENT_TIMESTAMP
    )
    """)
    # 页面访问统计
    c.execute("""
    CREATE TABLE IF NOT EXISTS page_views (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        date TEXT NOT NULL,
        path TEXT NOT NULL DEFAULT '/',
        count INTEGER DEFAULT 1,
        UNIQUE(date, path)
    )
    """)
    conn.commit()
    conn.close()

init_db()

# ============ 工具函数 ============
def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


@app.before_request
def track_page_view():
    """简单的页面访问统计"""
    if request.path.startswith('/static/') or request.path.startswith('/api/'):
        return
    try:
        today = datetime.now().strftime('%Y-%m-%d')
        path = request.path
        conn = get_db()
        conn.execute(
            "INSERT INTO page_views (date, path, count) VALUES (?, ?, 1) "
            "ON CONFLICT(date, path) DO UPDATE SET count = count + 1",
            (today, path)
        )
        conn.commit()
        conn.close()
    except:
        pass
def get_backtest_stats():
    """获取回测统计数据（含交易日历、收益归因等）"""
    try:
        conn = get_db()
        r = conn.execute('SELECT COUNT(*),SUM(profit_amount),SUM(CASE WHEN profit_amount>0 THEN 1 ELSE 0 END) FROM trade_records').fetchone()
        conn.close()
        n = int(r[0]) if r[0] else 0
        pnl = float(r[1]) if r[1] else 0.0
        wins = int(r[2]) if r[2] else 0
        ret = round(pnl / INITIAL_CAPITAL * 100, 1) if INITIAL_CAPITAL > 0 else 0.0
        wr = round(wins / n * 100, 1) if n > 0 else 0.0
        alpha = round(ret - 20.65, 1)

        # 交易日历数据
        conn2 = get_db()
        rows = conn2.execute('SELECT buy_date,profit_amount FROM trade_records WHERE profit_amount IS NOT NULL').fetchall()
        conn2.close()
        trade_dates = {}
        for row in rows:
            d = row['buy_date']
            amt = row['profit_amount'] or 0
            if d not in trade_dates:
                trade_dates[d] = {'pnl': 0, 'count': 0}
            trade_dates[d]['pnl'] += amt
            trade_dates[d]['count'] += 1

        # 月度收益数据
        monthly_pnl_list = {}
        for row in rows:
            d = row['buy_date']
            m = d[:7]  # '2025-11'
            amt = row['profit_amount'] or 0
            if m not in monthly_pnl_list:
                monthly_pnl_list[m] = {'month': m, 'pnl': 0, 'count': 0}
            monthly_pnl_list[m]['pnl'] += amt
            monthly_pnl_list[m]['count'] += 1
        # 按月份排序
        sorted_months = sorted(monthly_pnl_list.values(), key=lambda x: x['month'])
        # 计算月度收益率（占初始资本）
        for m in sorted_months:
            m['pnl_pct'] = round(m['pnl'] / INITIAL_CAPITAL * 100, 1)

        # 收益归因计算
        total_cost_pct = 10.2
        net_return_pct = round(max(ret - total_cost_pct, 0), 1)
        hf_trades = 75
        hf_cost_rate = 0.75
        hf_cost_pct = round(hf_trades * hf_cost_rate, 1)
        hf_net_pct = round(ret - hf_cost_pct, 1)
        saved_pct = round(hf_cost_pct - total_cost_pct, 1)

        return {
            'total_trades': n, 'total_pnl': round(pnl, 2),
            'total_assets': round(INITIAL_CAPITAL + pnl, 2),
            'initial_capital': INITIAL_CAPITAL, 'return_pct': ret,
            'win_rate': wr, 'wins': wins, 'alpha': alpha, 'csi300': 20.65,
            'strategy_params': 'MA5>10>20 + MA60 + 量增>7% + 0~10%涨幅 | Top5等权 | 20天调仓',
            'cost_note': '滑点千3 + 佣金万2.5 + 印花税千1',
            'max_drawdown': 8.34,
            'trade_dates': trade_dates,
            'monthly_pnl': sorted_months,
            'total_cost_pct': total_cost_pct,
            'net_return_pct': net_return_pct,
            'hf_cost_pct': hf_cost_pct,
            'hf_net_pct': hf_net_pct,
            'saved_pct': saved_pct,
        }
    except:
        return {'total_trades':0,'total_pnl':0,'total_assets':0,'initial_capital':150000,
                'return_pct':0,'win_rate':0,'wins':0,'alpha':0,'csi300':0,
                'strategy_params':'','cost_note':'','max_drawdown':0,
                'trade_dates':{},'monthly_pnl':[],'total_cost_pct':0,'net_return_pct':0,
                'hf_cost_pct':0,'hf_net_pct':0,'saved_pct':0}

@app.context_processor
def inject_backtest_stats():
    notice = ""
    try:
        import os as _os
        p = _os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "system_notice.txt")
        if _os.path.exists(p):
            with open(p, "r", encoding="utf-8") as f:
                notice = f.read().strip()
    except:
        pass
    return {'bt': get_backtest_stats(), 'now': __import__('datetime').datetime.now(),
            'is_trading_day': check_trading_day(), 'system_notice': notice}
def is_trial_valid(user):
    """检查用户是否在试用期内（或已付费）"""
    if user["is_paid"] and user["paid_until"]:
        paid_until = datetime.strptime(user["paid_until"], "%Y-%m-%d")
        if datetime.now() < paid_until:
            return True
    trial_end = datetime.strptime(user["trial_end"], "%Y-%m-%d")
    return datetime.now() < trial_end



def get_stock_price(stock_code):
    """通过腾讯API获取股票当前价"""
    try:
        prefix = "sh" if stock_code.startswith("6") else "sz"
        url = f"https://qt.gtimg.cn/q={prefix}{stock_code}"
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        resp = urllib.request.urlopen(req, timeout=5).read().decode("gbk")
        # 腾讯API格式: ~名称~代码~当前价~昨收~今开~成交量...
        parts = resp.split('~')
        if len(parts) > 3:
            price_str = parts[3].strip()
            if price_str and re.match(r'^[\d.]+$', price_str):
                return round(float(price_str), 2)
    except:
        pass
    return None

def require_login(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return f(*args, **kwargs)
    return decorated

def require_admin(f):
    @wraps(f)
    def decorated(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        if not session.get("is_admin"):
            flash("无管理员权限")
            return redirect(url_for("dashboard"))
        return f(*args, **kwargs)
    return decorated

# ============ 路由 ============

def get_strategy_pool():
    """获取推荐股票池（按评分排序，显示Top 3）"""
    try:
        conn = get_db()
        rows = conn.execute(
            "SELECT stock_code, stock_name, buy_date, buy_price, quantity, current_price, created_at, note "
            "FROM strategy_positions ORDER BY id ASC"
        ).fetchall()
        conn.close()
        from datetime import datetime as _dt, timedelta
        pool = []
        for r in rows:
            utc_str = r["created_at"]
            local_str = utc_str
            if utc_str:
                try:
                    utc_dt = _dt.strptime(utc_str[:19], "%Y-%m-%d %H:%M:%S")
                    cst_dt = utc_dt + timedelta(hours=8)
                    local_str = cst_dt.strftime("%Y-%m-%d %H:%M")
                except:
                    local_str = utc_str[:16]
            pool.append({"code":r["stock_code"],"name":r["stock_name"],"buy_date":r["buy_date"],
                        "buy_price":r["buy_price"],"quantity":r["quantity"],
                        "current_price":r["current_price"],
                        "score": float(__import__("re").search(r"评分([\d.]+)", r["note"] or "").group(1)) if __import__("re").search(r"评分([\d.]+)", r["note"] or "") else None,
                        "updated_at":local_str})
        # 按评分降序取前3
        pool.sort(key=lambda x: x["score"] or 0, reverse=True)
        pool = pool[:3]
        last_update = pool[0]["updated_at"] if pool else ""
        return {"stocks": pool, "update_time": last_update}
    except:
        return {"stocks": [], "update_time": ""}


@app.route("/")
def index():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    return render_template("index.html")


@app.route("/sitemap.xml")
def sitemap():
    """SEO: 站点地图"""
    pages = [
        {"loc": "https://quant.aicreditsapi.com/", "priority": "1.0"},
        {"loc": "https://quant.aicreditsapi.com/whitepaper", "priority": "0.9"},
        {"loc": "https://quant.aicreditsapi.com/register", "priority": "0.8"},
        {"loc": "https://quant.aicreditsapi.com/login", "priority": "0.5"},
        {"loc": "https://quant.aicreditsapi.com/feedback", "priority": "0.6"},
    ]
    from xml.etree.ElementTree import Element, SubElement, tostring
    from xml.dom import minidom
    root = Element("urlset")
    root.set("xmlns", "http://www.sitemaps.org/schemas/sitemap/0.9")
    for p in pages:
        u = SubElement(root, "url")
        SubElement(u, "loc").text = p["loc"]
        SubElement(u, "priority").text = p["priority"]
    rough = tostring(root, encoding="unicode")
    dom = minidom.parseString(rough)
    response = app.make_response(dom.toprettyxml(indent="  "))
    response.headers["Content-Type"] = "application/xml"
    return response


@app.route("/robots.txt")
def robots():
    """SEO: 爬虫规则"""
    txt = "User-agent: *\nAllow: /\nSitemap: https://quant.aicreditsapi.com/sitemap.xml\n"
    return app.make_response(txt)


@app.route("/whitepaper")
def whitepaper():
    """策略白皮书公开页面（含回测数据）"""
    conn = get_db()
    trades = conn.execute(
        "SELECT * FROM trade_records ORDER BY buy_date ASC"
    ).fetchall()
    conn.close()
    return render_template("whitepaper.html", trades=trades)


@app.route("/register", methods=["GET", "POST"])
def register():
    error = None
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        email = request.form.get("email", "").strip()
        if not username or not password or not email:
            error = "用户名、密码、邮箱均为必填项"
        elif "@" not in email or "." not in email:
            error = "邮箱格式不正确"
        elif len(password) < 6:
            error = "密码至少6位"
        else:
            trial_end = (datetime.now() + timedelta(days=90)).strftime("%Y-%m-%d")
            pw_hash = generate_password_hash(password)
            conn = get_db()
            try:
                conn.execute(
                    "INSERT INTO users (username, password_hash, email, register_date, trial_end) VALUES (?, ?, ?, ?, ?)",
                    (username, pw_hash, email, datetime.now().strftime("%Y-%m-%d"), trial_end)
                )
                conn.commit()
                conn.close()
                flash("注册成功！试用90天已开始。")
                return redirect(url_for("login"))
            except sqlite3.IntegrityError:
                error = "用户名已存在"
            finally:
                conn.close()
    return render_template("register.html", error=error)

@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
        conn.close()
        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session["is_admin"] = user["is_admin"]
            return redirect(url_for("dashboard"))
        return render_template("login.html", error="用户名或密码错误")
    return render_template("login.html", error=None)

@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("index"))

@app.route("/dashboard")
@require_login
def dashboard():
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    trial_valid = is_trial_valid(user)
    days_left = 0
    if user["paid_until"]:
        paid_until = datetime.strptime(user["paid_until"], "%Y-%m-%d")
        days_left = (paid_until - datetime.now()).days
    else:
        trial_end = datetime.strptime(user["trial_end"], "%Y-%m-%d")
        days_left = (trial_end - datetime.now()).days
    
    # ============ 模拟回测账户数据 ============
    INITIAL_CAPITAL = 150000  # 初始资金 ¥100万
    all_trades = conn.execute(
        "SELECT * FROM trade_records ORDER BY buy_date ASC"
    ).fetchall()
    
    # 逐笔滚动计算模拟账户
    sim = INITIAL_CAPITAL
    equity_curve = []
    monthly_pnl = {}
    total_profit_amount = 0
    wins = 0
    losses = 0
    max_drawdown = 0
    peak = INITIAL_CAPITAL
    trade_details = []
    
    for t in all_trades:
        amt = t["profit_amount"] if t["profit_amount"] else 0
        old_sim = sim
        # 组合回测：用实际盈亏金额累加，不用收益率复乘（收益率是单票的，组合不能复乘）
        sim = sim + amt
        total_profit_amount += amt
        if amt > 0:
            wins += 1
        elif amt < 0:
            losses += 1
        
        # Drawdown tracking
        if sim > peak:
            peak = sim
        dd = (peak - sim) / peak * 100
        if dd > max_drawdown:
            max_drawdown = dd
        
        # Monthly grouping
        if t["buy_date"]:
            month_key = t["buy_date"][:7]
            if month_key not in monthly_pnl:
                monthly_pnl[month_key] = {"month": month_key, "pnl": 0, "count": 0}
            monthly_pnl[month_key]["pnl"] += amt
            monthly_pnl[month_key]["count"] += 1
        
        # Equity curve point at buy/sell
        equity_curve.append({"date": t["buy_date"], "value": round((sim / INITIAL_CAPITAL - 1) * 100, 2)})
        if t["sell_date"]:
            equity_curve.append({"date": t["sell_date"], "value": round((sim / INITIAL_CAPITAL - 1) * 100, 2)})
        
        trade_details.append({
            "stock_name": t["stock_name"] or t["stock_code"],
            "stock_code": t["stock_code"],
            "buy_date": t["buy_date"],
            "sell_date": t["sell_date"],
            "buy_price": t["buy_price"],
            "sell_price": t["sell_price"],
            "hold_days": t["hold_days"],
            "profit_pct": t["profit_pct"],
            "profit_amount": round(amt, 2),
            "exit_reason": t["exit_reason"]
        })
    
    total_trades = len(all_trades)
    win_rate = round(wins / total_trades * 100, 1) if total_trades > 0 else 0
    total_return_pct = round((sim / INITIAL_CAPITAL - 1) * 100, 2)
    
    # 交易成本估算（佣金万2.5 + 印花税千1 + 滑点千1）
    cost_rate_buy = 0.00325
    cost_rate_sell = 0.00425
    total_trade_cost = 0
    for t in all_trades:
        qty = t["quantity"] if t["quantity"] else 100
        buy_cost = t["buy_price"] * qty * cost_rate_buy
        sell_cost = (t["sell_price"] * qty * cost_rate_sell) if t["sell_price"] else 0
        total_trade_cost += buy_cost + sell_cost
    
    simulated_account = {
        "initial_capital": INITIAL_CAPITAL,
        "total_assets": round(sim, 2),
        "total_return_pct": total_return_pct,
        "total_profit": round(sim - INITIAL_CAPITAL, 2),
        "total_trade_cost": round(total_trade_cost, 2),
        "csi300_start": 4054.93,
        "csi300_end": 4892.12,
        "csi300_return": round((4892.12 - 4054.93) / 4054.93 * 100, 2),
        "max_drawdown": round(max_drawdown, 2),
        "win_rate": win_rate,
        "total_trades": total_trades,
        "wins": wins,
        "monthly_pnl": [v for v in sorted(monthly_pnl.values(), key=lambda x: x["month"])]
    }
    
    # Recent 5 trades for sidebar
    recent_trades = trade_details[-5:][::-1]  # last 5, newest first
    
    conn.close()
    return render_template("dashboard.html",
                           user=user,
                           trial_valid=trial_valid,
                           days_left=days_left,
                           simulated_account=simulated_account,
                           equity_curve=equity_curve,
                           recent_trades=recent_trades,
                           trades=[dict(t) for t in trade_details])

@app.route("/signals")
@require_login
def signals():
    """信号池 - 展示每日筛选结果（从 signal_pool）"""
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    trial_valid = is_trial_valid(user)
    
    latest_date = conn.execute("SELECT MAX(date) FROM signal_pool").fetchone()[0]
    pool_signals = []
    if latest_date:
        pool_signals = conn.execute(
            "SELECT * FROM signal_pool WHERE date=? ORDER BY score DESC",
            (latest_date,)
        ).fetchall()
    
    # 事件关注池
    watch_date = conn.execute("SELECT MAX(date) FROM watch_pool").fetchone()[0]
    watch_stocks = []
    if watch_date:
        watch_stocks = conn.execute(
            "SELECT * FROM watch_pool WHERE date=? ORDER BY score DESC",
            (watch_date,)
        ).fetchall()
    
    conn.close()
    return render_template("signals.html",
                           user=user, trial_valid=trial_valid,
                           pool_signals=[dict(s) for s in pool_signals],
                           signal_date=latest_date,
                           watch_stocks=[dict(s) for s in watch_stocks],
                           watch_date=watch_date)

@app.route("/api/signals")
@require_login
def api_signals():
    """API：返回选股信号 JSON（供前端 AJAX 调用）"""
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    trial_valid = is_trial_valid(user)
    if trial_valid:
        signas = conn.execute("SELECT * FROM signals ORDER BY date DESC LIMIT 100").fetchall()
    else:
        signas = conn.execute(
            "SELECT * FROM signals WHERE date >= ? ORDER BY date DESC LIMIT 20",
            ((datetime.now() - timedelta(days=3)).strftime("%Y-%m-%d"),)
        ).fetchall()
    conn.close()
    result = []
    for s in signals:
        result.append({
            "date": s["date"],
            "stock_code": s["stock_code"],
            "stock_name": s["stock_name"],
            "signal_type": s["signal_type"],
            "price": s["price"],
            "vol_ratio": s["vol_ratio"],
            "reason": s["reason"]
        })
    return jsonify(result)

@app.route("/api/portfolio")
@require_login
def api_portfolio():
    """API：返回模拟盘收益数据"""
    conn = get_db()
    data = conn.execute("SELECT * FROM portfolio ORDER BY date ASC").fetchall()
    conn.close()
    result = []
    for d in data:
        result.append({
            "date": d["date"],
            "total_return": d["total_return"],
            "annual_return": d["annual_return"],
            "max_drawdown": d["max_drawdown"],
            "sharpe_ratio": d["sharpe_ratio"],
            "win_rate": d["win_rate"]
        })
    return jsonify(result)

# ============ 反馈页面（含AI自动回复）============
def auto_reply_feedback(content):
    """反馈自动回复逻辑"""
    c = content.lower()
    # 已有功能的自动回复
    if any(k in c for k in ["怎么加", "怎么买", "添加股票", "添加持仓", "怎么添加"]):
        return ("这个功能有的。在「模拟盘」页面下方有「添加持仓」表单，输入股票代码/名称、日期、价格即可添加。也支持填写卖出日和卖出价一次性录入完整交易。", True)
    if any(k in c for k in ["怎么卖", "怎么平仓", "卖出股票", "如何卖出"]):
        return ("在「模拟盘」页面的「我的持仓」表格中，每行有「卖出」按钮，点击后在行内填写卖出日期和价格即可。", True)
    if any(k in c for k in ["推送不", "收不到", "没收到", "推送失败"]):
        return ("检查一下：1）飞书Webhook地址是否正确 2）是否在推送设置页面勾选了要接收的推送类型 3）机器人是否在群内。如果都没问题，请重新保存配置试试。", True)
    if any(k in c for k in ["白皮书", "看不懂", "策略逻辑", "买卖条件"]):
        return ("完整的策略说明在「白皮书」页面（首页也有入口），所有买卖条件、回测方法、成本模型都有详细解释。", True)
    if any(k in c for k in ["回测", "数据不对", "收益不对", "数据和首页"]) and "bug" not in c:
        return ("回测数据来自 trade_records 表，由回测引擎计算后自动更新。如果觉得数据有问题，可以在管理后台查看原始交易记录。", True)
    # 无法自动回复的，返回建议
    return (None, False)

@app.route("/feedback", methods=["GET", "POST"])
def feedback():
    """反馈/建议页面（含AI自动回复）"""
    user_id = session.get("user_id")
    if request.method == "POST":
        content = request.form.get("content", "").strip()
        contact = request.form.get("contact", "").strip()
        if not content:
            return render_template("feedback.html", success=False,
                                   feedbacks=get_user_feedbacks(user_id), error="请填写反馈内容")
        conn = get_db()
        # AI 自动分析
        reply, is_auto = auto_reply_feedback(content)
        if is_auto:
            status = "replied"
            admin_reply = reply
            ai_suggestion = reply
        else:
            status = "analyzed"
            ai_suggestion = reply or "需要人工判断"
            admin_reply = None
            # 通知管理员有新反馈 - 通过信号推送
            try:
                wh = conn.execute(
                    "SELECT feishu_webhook FROM user_push_settings WHERE user_id=?",
                    (session.get("user_id"),)
                ).fetchone()
                if wh and wh["feishu_webhook"]:
                    from push import send_text
                    summary = content[:80] + ("..." if len(content) > 80 else "")
                    msg = f"**📬 新反馈需要处理**\n\n内容：{summary}\n联系方式：{contact or '未留'}"
                    send_text(msg, webhook=wh["feishu_webhook"], title="明势量化·反馈")
            except:
                pass
        
        conn.execute(
            "INSERT INTO feedback (user_id, contact, content, status, ai_suggestion, admin_reply) VALUES (?, ?, ?, ?, ?, ?)",
            (user_id, contact, content, status, ai_suggestion, admin_reply)
        )
        conn.commit()
        conn.close()
        return render_template("feedback.html", success=True,
                               feedbacks=get_user_feedbacks(user_id),
                               is_auto=is_auto, reply=admin_reply)
    return render_template("feedback.html", success=False,
                           feedbacks=get_user_feedbacks(user_id))


def get_user_feedbacks(user_id):
    """获取用户的反馈历史"""
    if not user_id:
        return []
    conn = get_db()
    rows = conn.execute(
        "SELECT id, content, ai_suggestion, admin_reply, status, created_at, replied_at "
        "FROM feedback WHERE user_id=? ORDER BY id DESC LIMIT 20", (user_id,)
    ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


# ============ 管理端：查看和回复反馈 ============
@app.route("/admin/feedback", methods=["GET", "POST"])
@require_admin
def admin_feedback():
    """管理员查看和回复反馈"""
    conn = get_db()
    if request.method == "POST":
        fid = request.form.get("id", type=int)
        reply = request.form.get("reply", "").strip()
        if fid and reply:
            conn.execute(
                "UPDATE feedback SET admin_reply=?, status='replied', replied_at=CURRENT_TIMESTAMP WHERE id=?",
                (reply, fid)
            )
            conn.commit()
    # 待处理和已处理的分组
    pending = conn.execute(
        "SELECT f.*, u.username FROM feedback f LEFT JOIN users u ON f.user_id=u.id "
        "WHERE f.status IN ('new','analyzed') ORDER BY f.id DESC LIMIT 30"
    ).fetchall()
    replied = conn.execute(
        "SELECT f.*, u.username FROM feedback f LEFT JOIN users u ON f.user_id=u.id "
        "WHERE f.status='replied' ORDER BY f.id DESC LIMIT 30"
    ).fetchall()
    conn.close()
    return render_template("admin_feedback.html", pending=[dict(r) for r in pending],
                           replied=[dict(r) for r in replied])

# ============ 管理端：统计注册人数和推广效果 ============
@app.route("/admin/stats")
@require_admin
def admin_stats():
    """管理员统计页面：注册人数、推广效果"""
    conn = get_db()
    
    # 总注册人数
    total_users = conn.execute("SELECT COUNT(*) as cnt FROM users").fetchone()["cnt"]
    
    # 今日注册人数
    today = datetime.now().strftime("%Y-%m-%d")
    today_users = conn.execute(
        "SELECT COUNT(*) as cnt FROM users WHERE register_date = ?", (today,)
    ).fetchone()["cnt"]
    
    # 本周注册人数（本周一是几天前）
    weekday = datetime.now().weekday()  # 0=周一, 6=周日
    monday = datetime.now() - timedelta(days=weekday)
    week_users = conn.execute(
        "SELECT COUNT(*) as cnt FROM users WHERE register_date >= ?", (monday.strftime("%Y-%m-%d"),)
    ).fetchone()["cnt"]
    
    # 本月注册人数
    month_start = datetime.now().replace(day=1).strftime("%Y-%m-%d")
    month_users = conn.execute(
        "SELECT COUNT(*) as cnt FROM users WHERE register_date >= ?", (month_start,)
    ).fetchone()["cnt"]
    
    # 试用期用户数（未付费且在试用期内）
    trial_users = conn.execute(
        "SELECT COUNT(*) as cnt FROM users WHERE is_paid = 0 AND trial_end >= ?", (today,)
    ).fetchone()["cnt"]
    
    # 付费用户数
    paid_users = conn.execute(
        "SELECT COUNT(*) as cnt FROM users WHERE is_paid = 1"
    ).fetchone()["cnt"]
    
    # 试用已到期用户数
    expired_users = conn.execute(
        "SELECT COUNT(*) as cnt FROM users WHERE is_paid = 0 AND trial_end < ?", (today,)
    ).fetchone()["cnt"]
    
    # 最近30天注册趋势（按日期分组）
    thirty_days_ago = (datetime.now() - timedelta(days=30)).strftime("%Y-%m-%d")
    daily_regs = conn.execute("""
        SELECT register_date as date, COUNT(*) as cnt 
        FROM users 
        WHERE register_date >= ?
        GROUP BY register_date 
        ORDER BY register_date ASC
    """, (thirty_days_ago,)).fetchall()
    
    # 最近10个注册用户
    recent_users = conn.execute("""
        SELECT id, username, email, register_date, trial_end, is_paid, is_admin
        FROM users 
        ORDER BY id DESC 
        LIMIT 10
    """).fetchall()
    
    # 推送配置人数
    push_users = conn.execute(
        "SELECT COUNT(*) as cnt FROM user_push_settings"
    ).fetchone()["cnt"]
    
    # 页面访问统计
    today_views = conn.execute(
        "SELECT SUM(count) as cnt FROM page_views WHERE date=?", (today,)
    ).fetchone()["cnt"] or 0
    total_views = conn.execute(
        "SELECT SUM(count) as cnt FROM page_views"
    ).fetchone()["cnt"] or 0
    top_pages = conn.execute(
        "SELECT path, SUM(count) as cnt FROM page_views GROUP BY path ORDER BY cnt DESC LIMIT 5"
    ).fetchall()
    
    # 跟随策略人数
    follow_users = conn.execute(
        "SELECT COUNT(*) as cnt FROM user_push_settings WHERE follow_strategy=1"
    ).fetchone()["cnt"]
    
    # 今日信号池
    today_str2 = today
    signal_count = 0
    signal_fire = 0
    signal_quant = 0
    try:
        ld = conn.execute("SELECT MAX(date) FROM signal_pool").fetchone()[0]
        if ld:
            signal_count = conn.execute("SELECT COUNT(*) FROM signal_pool WHERE date=?", (ld,)).fetchone()[0]
            signal_fire = conn.execute("SELECT COUNT(*) FROM signal_pool WHERE date=? AND news_tag='🔥'", (ld,)).fetchone()[0]
            signal_quant = signal_count - signal_fire
    except: pass
    
    # 事件关注池
    watch_count = 0
    try:
        wd = conn.execute("SELECT MAX(date) FROM watch_pool").fetchone()[0]
        if wd:
            watch_count = conn.execute("SELECT COUNT(*) FROM watch_pool WHERE date=?", (wd,)).fetchone()[0]
    except: pass
    
    # 策略持仓数
    strategy_count = conn.execute(
        "SELECT COUNT(*) as cnt FROM strategy_positions"
    ).fetchone()["cnt"]
    
    # 今日交易记录
    today_trades = conn.execute(
        "SELECT COUNT(*) as cnt FROM trade_records WHERE sell_date=?", (today,)
    ).fetchone()["cnt"]
    
    # 策略日志
    log_count = conn.execute(
        "SELECT COUNT(*) as cnt FROM strategy_log"
    ).fetchone()["cnt"]
    
    # 交易指令文件
    order_count = 0
    try:
        if os.path.exists('/var/www/quant_platform/trade_orders.json'):
            with open('/var/www/quant_platform/trade_orders.json') as f:
                od = json.load(f)
                order_count = len(od.get('orders', []))
    except: pass
    
    # 最新反馈
    recent_feedback = conn.execute("""
        SELECT id, contact, content, status, created_at 
        FROM feedback ORDER BY id DESC LIMIT 10
    """).fetchall()
    
    conn.close()
    
    today_str = today
    return render_template("admin_stats.html",
                           today=today_str,
                           total_users=total_users,
                           today_users=today_users,
                           week_users=week_users,
                           month_users=month_users,
                           trial_users=trial_users,
                           paid_users=paid_users,
                           expired_users=expired_users,
                           daily_regs=[dict(r) for r in daily_regs],
                           recent_users=recent_users,
                           push_users=push_users,
                           follow_users=follow_users,
                           signal_count=signal_count,
                           signal_fire=signal_fire,
                           signal_quant=signal_quant,
                           watch_count=watch_count,
                           strategy_count=strategy_count,
                           today_trades=today_trades,
                           log_count=log_count,
                           order_count=order_count,
                           today_views=today_views,
                           total_views=total_views,
                           top_pages=[dict(r) for r in top_pages],
                           recent_feedback=[dict(r) for r in recent_feedback])

# ============ 管理端：生成选股信号（手动触发，实际应设定时任务）============
@app.route("/admin/push_signal", methods=["POST"])
def admin_push_signal():
    """手动触发：生成今日选股信号 + 信号推送（部署时填写 WEBOOK 地址）"""
    # 这里调用你的 auto_push.py 逻辑，简化示意：
    today = datetime.now().strftime("%Y-%m-%d")
    # 示例数据（实际应调用 backtest_ma_alignment.py 的选股逻辑）
    sample_signals = [
        {"code": "600519", "name": "贵州茅台", "price": 1680.0, "vol_ratio": 2.3, "reason": "5MA>10MA>20MA，量比2.3"},
        {"code": "300750", "name": "宁德时代", "price": 195.5, "vol_ratio": 2.1, "reason": "5MA>10MA>20MA，量比2.1"},
    ]
    conn = get_db()
    for sig in sample_signals:
        conn.execute(
            "INSERT INTO signals (date, stock_code, stock_name, signal_type, price, vol_ratio, reason, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (today, sig["code"], sig["name"], "buy", sig["price"], sig["vol_ratio"], sig["reason"], datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        )
    conn.commit()
    conn.close()
    # TODO: 调用信号推送（复用 push.py）
    return jsonify({"status": "ok", "count": len(sample_signals)})

# ============ 模拟盘交易日志 ============
@app.route("/portfolio")
@require_login
def portfolio():
    """模拟盘页：策略持仓(只读) + 用户自选(可操作)"""
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    trial_valid = is_trial_valid(user)
    
    # 策略持仓（全局，只读）- 非交易日过滤当天买入
    today_str_ptf = datetime.now().strftime("%Y-%m-%d")
    strategy_positions = conn.execute(
        "SELECT * FROM strategy_positions ORDER BY id DESC"
    ).fetchall()
    # 非交易日时，过滤掉当天买入的持仓
    if not check_trading_day():
        strategy_positions = [sp for sp in strategy_positions if sp["buy_date"] != today_str_ptf]
    
    # 用户自选持仓（可操作，限5支）
    manual_holdings = conn.execute(
        "SELECT * FROM user_holdings WHERE user_id = ? AND source='manual' ORDER BY id DESC",
        (session["user_id"],)
    ).fetchall()
    
    conn.close()
    from datetime import datetime as dt
    today_dt = dt.now()
    today_str = today_dt.strftime("%Y-%m-%d")
    
    # 计算每只持仓的持有天数
    def calc_hold_days(buy_date_str, sell_date_str=None):
        try:
            buy = dt.strptime(buy_date_str, "%Y-%m-%d")
            if sell_date_str:
                sell = dt.strptime(sell_date_str, "%Y-%m-%d")
                return (sell - buy).days
            return (today_dt - buy).days
        except:
            return 0
    
    sp_with_days = []
    for sp in strategy_positions:
        d = dict(sp)
        # UTC → CST (+8h)
        if d.get("created_at"):
            try:
                utc_dt = dt.strptime(d["created_at"][:19], "%Y-%m-%d %H:%M:%S")
                d["created_at"] = (utc_dt + dt.timedelta(hours=8)).strftime("%Y-%m-%d %H:%M")
            except:
                d["created_at"] = d["created_at"][:16]
        sell = sp["sell_date"] if sp["sell_date"] else None
        d["hold_days"] = calc_hold_days(sp["buy_date"], sell)
        sp_with_days.append(d)
    
    mh_with_days = []
    for m in manual_holdings:
        d = dict(m)
        sell = m["sell_date"] if m["sell_date"] else None
        d["hold_days"] = calc_hold_days(m["buy_date"], sell)
        mh_with_days.append(d)
    
    # ============ 计算汇总数据 ============
    INITIAL_CAPITAL = 150000
    total_market_value = 0.0
    total_cost = 0.0
    floating_pnl = 0.0
    strategy_count = len(sp_with_days)
    manual_count = len(mh_with_days)

    strategy_market_value = 0.0
    strategy_cost = 0.0
    manual_market_value = 0.0
    manual_cost = 0.0
    
    for pos in sp_with_days:
        ref_p = pos.get("sell_price") or pos.get("current_price") or pos.get("buy_price", 0)
        qty = pos.get("quantity", 100)
        mv = ref_p * qty
        cost = pos.get("buy_price", 0) * qty
        pnl = mv - cost
        total_market_value += mv
        total_cost += cost
        strategy_market_value += mv
        strategy_cost += cost
        if not pos.get("sell_date"):
            floating_pnl += pnl
    
    for pos in mh_with_days:
        ref_p = pos.get("sell_price") or pos.get("current_price") or pos.get("buy_price", 0)
        qty = pos.get("quantity", 100)
        mv = ref_p * qty
        cost = pos.get("buy_price", 0) * qty
        pnl = mv - cost
        total_market_value += mv
        total_cost += cost
        manual_market_value += mv
        manual_cost += cost
        if not pos.get("sell_date"):
            floating_pnl += pnl

    strategy_pnl = strategy_market_value - strategy_cost
    strategy_pnl_pct = (strategy_pnl / strategy_cost * 100) if strategy_cost > 0 else 0
    strategy_assets = INITIAL_CAPITAL + strategy_pnl
    strategy_ratio = (strategy_market_value / strategy_assets * 100) if strategy_assets > 0 else 0
    strategy_cash = strategy_assets - strategy_market_value

    manual_pnl = manual_market_value - manual_cost
    manual_pnl_pct = (manual_pnl / manual_cost * 100) if manual_cost > 0 else 0
    manual_assets = INITIAL_CAPITAL + manual_pnl
    manual_ratio = (manual_market_value / manual_assets * 100) if manual_assets > 0 else 0
    manual_cash = manual_assets - manual_market_value

    # 已实现盈亏（已卖出的manual holdings）
    realized_pnl = 0.0
    realized_count = 0
    for m in mh_with_days:
        if m.get("sell_price") and m.get("sell_date"):
            rp = m["sell_price"] * m["quantity"]
            rc = m["buy_price"] * m["quantity"]
            realized_pnl += (rp - rc)
            realized_count += 1

    # 浮动盈亏（未卖出的manual holdings）
    unrealized_pnl = 0.0
    for m in mh_with_days:
        if not m.get("sell_date"):
            ref_p = m.get("current_price") or m.get("buy_price", 0)
            uc = ref_p * m["quantity"]
            ub = m["buy_price"] * m["quantity"]
            unrealized_pnl += (uc - ub)

    summary = {
        "strategy_count": strategy_count,
        "manual_count": manual_count,
        "strategy_assets": round(strategy_assets, 2),
        "strategy_pnl": round(strategy_pnl, 2),
        "strategy_pnl_pct": round(strategy_pnl_pct, 2),
        "strategy_market_value": round(strategy_market_value, 2),
        "strategy_cash": round(strategy_cash, 2),
        "strategy_ratio": round(strategy_ratio, 2),
        "manual_assets": round(manual_assets, 2),
        "manual_pnl": round(manual_pnl, 2),
        "manual_pnl_pct": round(manual_pnl_pct, 2),
        "manual_market_value": round(manual_market_value, 2),
        "manual_cash": round(manual_cash, 2),
        "manual_ratio": round(manual_ratio, 2),
        "initial_capital": INITIAL_CAPITAL,
        "realized_pnl": round(realized_pnl, 2),
        "realized_count": realized_count,
        "unrealized_pnl": round(unrealized_pnl, 2),
        "manual_total_trades": len(mh_with_days),
    }

    return render_template("portfolio.html",
                           user=user, trial_valid=trial_valid,
                           strategy_positions=sp_with_days,
                           manual_holdings=mh_with_days,
                           today=today_str,
                           summary=summary)

@app.route("/api/trades")
@require_login
def api_trades():
    """API：返回所有交易记录"""
    conn = get_db()
    trades = conn.execute("SELECT * FROM trade_records ORDER BY buy_date DESC").fetchall()
    conn.close()
    return jsonify([dict(t) for t in trades])


# ============ 模拟盘 - 用户自选股 API ============
@app.route("/api/holdings", methods=["GET"])
@require_login
def api_get_holdings():
    conn = get_db()
    rows = conn.execute("SELECT * FROM user_holdings WHERE user_id = ? ORDER BY id DESC", (session["user_id"],)).fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])

@app.route("/api/holdings/add", methods=["POST"])
@require_login
def api_add_holding():
    data = request.get_json()
    if not data or not data.get("stock_code"):
        return jsonify({"status": "error", "message": "请填写股票代码"})
    buy_date_str = data.get("buy_date", "")
    if not buy_date_str:
        return jsonify({"status": "error", "message": "请填写买入日期"})
    try:
        # 兼容 "2026/05/29" 和 "2026-05-29" 两种格式
        normalized = buy_date_str.replace("/", "-")
        bd = datetime.strptime(normalized, "%Y-%m-%d")
        if bd > datetime.now():
            return jsonify({"status": "error", "message": "买入日期不能是未来日期"})
        if bd.weekday() >= 5:
            return jsonify({"status": "error", "message": "买入日期不能是周末"})
        if not check_trading_day(bd):
            return jsonify({"status": "error", "message": "当天不是交易日"})
    except ValueError:
        return jsonify({"status": "error", "message": "日期格式错误，请使用YYYY-MM-DD格式"})
    conn = get_db()
    sell_date_str = data.get("sell_date", "")
    sell_price = data.get("sell_price")
    if sell_date_str:
        # 可选校验卖出日
        try:
            sd = datetime.strptime(sell_date_str.replace("/", "-"), "%Y-%m-%d")
            if sd > datetime.now():
                return jsonify({"status": "error", "message": "卖出日期不能是未来日期"})
        except ValueError:
            return jsonify({"status": "error", "message": "卖出日期格式错误"})
    conn.execute("INSERT INTO user_holdings (user_id, stock_code, stock_name, buy_date, buy_price, quantity, source, sell_date, sell_price) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (session["user_id"], data["stock_code"], data.get("stock_name", ""), buy_date_str, data["buy_price"], data.get("quantity", 100), data.get("source", "manual"), sell_date_str or None, sell_price))
    conn.commit()
    conn.close()
    return jsonify({"status": "ok"})

@app.route("/api/holdings/remove", methods=["POST"])
@require_login
def api_remove_holding():
    data = request.get_json()
    conn = get_db()
    conn.execute("DELETE FROM user_holdings WHERE id = ? AND user_id = ?", (data["id"], session["user_id"]))
    conn.commit()
    conn.close()
    return jsonify({"status": "ok"})

@app.route("/api/holdings/sell", methods=["POST"])
@require_login
def api_sell_holding():
    data = request.get_json()
    conn = get_db()
    conn.execute("UPDATE user_holdings SET sell_date=?, sell_price=? WHERE id=? AND user_id=?", (data["sell_date"], data["sell_price"], data["id"], session["user_id"]))
    conn.commit()
    conn.close()
    return jsonify({"status": "ok"})

@app.route("/api/calendar")
@require_login
def api_calendar():
    """API：返回日历数据（交易日+空仓日）"""
    year = request.args.get("year", type=int, default=datetime.now().year)
    month = request.args.get("month", type=int, default=datetime.now().month)
    
    conn = get_db()
    # 获取该月的交易记录
    month_start = f"{year:04d}-{month:02d}-01"
    if month == 12:
        month_end = f"{year+1:04d}-01-01"
    else:
        month_end = f"{year:04d}-{month+1:02d}-01"
    
    trades = conn.execute(
        "SELECT buy_date as trade_date, profit_pct FROM trade_records WHERE buy_date >= ? AND buy_date < ? AND profit_pct IS NOT NULL",
        (month_start, month_end)
    ).fetchall()
    
    # 收益曲线
    portfolio_data = conn.execute(
        "SELECT date, total_return FROM portfolio ORDER BY date ASC"
    ).fetchall()
    conn.close()
    
    # 构建日历数据
    calendar_days = {}
    for t in trades:
        d = t["trade_date"]
        p = t["profit_pct"]
        if d not in calendar_days:
            calendar_days[d] = {"has_trade": True, "pnl": 0, "count": 0}
        calendar_days[d]["pnl"] += (p or 0)
        calendar_days[d]["count"] += 1
    
    return jsonify({
        "days": calendar_days,
        "equity_curve": [{"date": d["date"], "value": d["total_return"]} for d in portfolio_data],
        "stats": {
            "total_trades": len(trades),
            "trade_days": len(calendar_days)
        }
    })

# ============ 管理端：导入回测交易数据 ============
@app.route("/admin/import_trades", methods=["POST"])
@require_admin
def admin_import_trades():
    """导入回测交易数据（JSON格式）"""
    data = request.get_json()
    if not data or "trades" not in data:
        return jsonify({"status": "error", "message": "无效数据"})
    
    conn = get_db()
    count = 0
    for t in data["trades"]:
        conn.execute(
            """INSERT INTO trade_records 
               (stock_code, stock_name, buy_date, buy_price, sell_date, sell_price, 
                quantity, hold_days, profit_pct, profit_amount, exit_reason)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (t["code"], t.get("name", ""), t["buy_date"], t["buy_price"],
             t.get("sell_date"), t.get("sell_price"),
             t.get("quantity", 100), t.get("hold_days"),
             t.get("profit_pct"), t.get("profit_amount"), t.get("exit_reason"))
        )
        count += 1
    conn.commit()
    conn.close()
    return jsonify({"status": "ok", "imported": count})

# ============ 用户推送配置 ============
@app.route("/settings", methods=["GET", "POST"])
@require_login
def settings():
    """推送配置页面"""
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    trial_valid = is_trial_valid(user)
    
    # 获取现有配置
    push_settings = conn.execute(
        "SELECT * FROM user_push_settings WHERE user_id = ?", (session["user_id"],)
    ).fetchone()
    
    if request.method == "POST":
        feishu_webhook = request.form.get("feishu_webhook", "").strip()
        push_morning = 1 if request.form.get("push_morning") else 0
        push_buy_signal = 1 if request.form.get("push_buy_signal") else 0
        push_sell_signal = 1 if request.form.get("push_sell_signal") else 0
        push_alert = 1 if request.form.get("push_alert") else 0
        push_method = request.form.get("push_method", "feishu")
        
        if push_settings:
            conn.execute(
                """UPDATE user_push_settings SET feishu_webhook=?, push_morning=?, push_buy_signal=?, push_sell_signal=?, push_alert=?, push_method=?, updated_at=CURRENT_TIMESTAMP WHERE user_id=?""",
                (feishu_webhook, push_morning, push_buy_signal, push_sell_signal, push_alert, push_method, session["user_id"])
            )
        else:
            conn.execute(
                """INSERT INTO user_push_settings (user_id, feishu_webhook, push_morning, push_buy_signal, push_sell_signal, push_alert, push_method) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (session["user_id"], feishu_webhook, push_morning, push_buy_signal, push_sell_signal, push_alert, push_method)
            )
        conn.commit()
        conn.close()
        return render_template("settings.html", user=user, trial_valid=trial_valid,
                               push=push_settings, msg="✅ 推送配置已保存",
                               strategy_pool=get_strategy_pool())
    
    conn.close()
    return render_template("settings.html",
                           user=user, trial_valid=trial_valid,
                           push=push_settings, msg=None,
                           strategy_pool=get_strategy_pool())


@app.route("/push", methods=["GET", "POST"])
@require_login
def push_page():
    """推送配置独立页"""
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id = ?", (session["user_id"],)).fetchone()
    trial_valid = is_trial_valid(user)
    push_settings = conn.execute(
        "SELECT * FROM user_push_settings WHERE user_id = ?", (session["user_id"],)
    ).fetchone()
    
    if request.method == "POST":
        webhook_url = request.form.get("webhook_url", "").strip()
        wecom_url = request.form.get("wecom_url", "").strip()
        push_morning = 1 if request.form.get("push_morning") else 0
        push_signal = 1 if request.form.get("push_signal") else 0
        push_alert = 1 if request.form.get("push_alert") else 0
        push_weekly = 1 if request.form.get("push_weekly") else 0
        follow_strategy = 1 if request.form.get("follow_strategy") else 0
        push_method = request.form.get("push_method", "feishu")
        
        if push_settings:
            conn.execute(
                """UPDATE user_push_settings SET feishu_webhook=?, wecom_webhook=?, push_morning=?, push_buy_signal=?, push_signal=?, push_alert=?, push_weekly=?, follow_strategy=?, push_method=?, updated_at=CURRENT_TIMESTAMP WHERE user_id=?""",
                (webhook_url, wecom_url, push_morning, push_signal, push_signal, push_alert, push_weekly, follow_strategy, push_method, session["user_id"])
            )
        else:
            conn.execute(
                """INSERT INTO user_push_settings (user_id, feishu_webhook, wecom_webhook, push_morning, push_buy_signal, push_signal, push_alert, push_weekly, follow_strategy, push_method) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (session["user_id"], webhook_url, wecom_url, push_morning, push_signal, push_signal, push_alert, push_weekly, follow_strategy, push_method)
            )
        conn.commit()
        conn.close()
        return render_template("push.html", user=user, trial_valid=trial_valid,
                               push=push_settings, msg="✅ 推送配置已保存")
    
    conn.close()
    return render_template("push.html",
                           user=user, trial_valid=trial_valid,
                           push=push_settings, msg=None)


# ============ 策略持仓管理（管理员） ============
@app.route("/api/strategy/list")
@require_admin
def api_list_strategy():
    conn = get_db()
    rows = conn.execute("SELECT * FROM strategy_positions ORDER BY id DESC").fetchall()
    conn.close()
    return jsonify([dict(r) for r in rows])


@app.route("/api/strategy/add", methods=["POST"])
@require_admin
def api_add_strategy():
    """添加策略持仓"""
    data = request.get_json()
    if not data or not data.get("stock_code"):
        return jsonify({"status": "error", "message": "请填写股票代码"})
    conn = get_db()
    conn.execute(
        "INSERT INTO strategy_positions (stock_code, stock_name, buy_date, buy_price, quantity, note) VALUES (?, ?, ?, ?, ?, ?)",
        (data["stock_code"], data.get("stock_name", ""), data["buy_date"],
         data["buy_price"], data.get("quantity", 100), data.get("note", ""))
    )
    conn.commit()
    conn.close()
    return jsonify({"status": "ok"})

@app.route("/api/strategy/remove", methods=["POST"])
@require_admin
def api_remove_strategy():
    """删除策略持仓"""
    data = request.get_json()
    conn = get_db()
    conn.execute("DELETE FROM strategy_positions WHERE id = ?", (data["id"],))
    conn.commit()
    conn.close()
    return jsonify({"status": "ok"})


@app.route("/api/refresh_prices", methods=["POST"])
@require_login
def api_refresh_prices():
    """刷新所有持仓的当前价"""
    conn = get_db()
    # 获取所有 unique 股票代码
    codes = set()
    for row in conn.execute("SELECT stock_code FROM strategy_positions"):
        codes.add(row["stock_code"])
    for row in conn.execute("SELECT stock_code FROM user_holdings"):
        codes.add(row["stock_code"])
    
    updated = 0
    errors = []
    for code in codes:
        price = get_stock_price(code)
        if price:
            conn.execute("UPDATE strategy_positions SET current_price=? WHERE stock_code=?", (price, code))
            conn.execute("UPDATE user_holdings SET current_price=? WHERE stock_code=?", (price, code))
            updated += 1
        else:
            errors.append(code)
    conn.commit()
    conn.close()
    return jsonify({"status": "ok", "updated": updated, "errors": errors})

# ============ 股票搜索 ============
@app.route("/api/stock/search")
def api_stock_search():
    """搜索A股股票（代码或名称模糊匹配），支持全A股实时查询"""
    q = request.args.get("q", "").strip().upper()
    if not q or len(q) < 1:
        return jsonify([])
    conn = get_db()
    rows = conn.execute(
        "SELECT code, name FROM stock_list WHERE code LIKE ? OR name LIKE ? ORDER BY code LIMIT 15",
        (f"%{q}%", f"%{q}%")
    ).fetchall()
    results = [{"code": r["code"], "name": r["name"]} for r in rows]
    
    # 如果本地没找到，且输入看起来像股票代码（6位数字），实时查询腾讯API
    if not results and len(q) >= 6 and q.isdigit():
        prefix = "sh" if q.startswith(("6", "9")) else "sz"
        try:
            url = f"https://qt.gtimg.cn/q={prefix}{q}"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            resp = urllib.request.urlopen(req, timeout=5).read().decode("gbk")
            parts = resp.split('~')
            if len(parts) > 3 and parts[1].strip():
                name = parts[1].strip()
                code = q
                # 存入本地库，以后直接查
                try:
                    conn.execute("INSERT OR IGNORE INTO stock_list (code, name) VALUES (?, ?)", (code, name))
                    conn.commit()
                except:
                    pass
                results.append({"code": code, "name": name})
        except:
            pass
    
    conn.close()
    return jsonify(results)

@app.route("/api/stock/init")
def api_stock_init():
    """初始化股票列表"""
    conn = get_db()
    cnt = conn.execute("SELECT COUNT(*) as c FROM stock_list").fetchone()["c"]
    if cnt > 100:
        conn.close()
        return jsonify({"status": "ok", "count": cnt, "message": "已有数据，跳过"})
    
    builtin = [
        ("600519", "贵州茅台"),("000858", "五粮液"),("000333", "美的集团"),
        ("600036", "招商银行"),("601318", "中国平安"),("600900", "长江电力"),
        ("000002", "万科A"),("600887", "伊利股份"),("601166", "兴业银行"),
        ("600030", "中信证券"),("000001", "平安银行"),("002594", "比亚迪"),
        ("300750", "宁德时代"),("000651", "格力电器"),("601398", "工商银行"),
        ("601939", "建设银行"),("600276", "恒瑞医药"),("300059", "东方财富"),
        ("002415", "海康威视"),("000725", "京东方A"),("601012", "隆基绿能"),
        ("600585", "海螺水泥"),("002714", "牧原股份"),("300124", "汇川技术"),
        ("600309", "万华化学"),("000568", "泸州老窖"),("002304", "洋河股份"),
        ("600809", "山西汾酒"),("000596", "古井贡酒"),("601899", "紫金矿业"),
        ("601857", "中国石油"),("600028", "中国石化"),("600941", "中国移动"),
        ("601728", "中国电信"),("600050", "中国联通"),("601668", "中国建筑"),
        ("600048", "保利发展"),("001979", "招商蛇口"),("600031", "三一重工"),
        ("000338", "潍柴动力"),("601766", "中国中车"),("600104", "上汽集团"),
        ("000625", "长安汽车"),("601633", "长城汽车"),("002230", "科大讯飞"),
        ("300015", "爱尔眼科"),("002475", "立讯精密"),("603259", "药明康德"),
        ("300274", "阳光电源"),("601985", "中国核电"),("600886", "国投电力"),
        ("600438", "通威股份"),("002129", "中环股份"),("601225", "陕西煤业"),
        ("600188", "兖矿能源"),("002466", "天齐锂业"),("300014", "亿纬锂能"),
        ("002460", "赣锋锂业"),("601111", "中国国航"),("600029", "南方航空"),
        ("600115", "中国东航"),("000100", "TCL科技"),("002142", "宁波银行"),
        ("600016", "民生银行"),("601328", "交通银行"),("601288", "农业银行"),
        ("601988", "中国银行"),("600000", "浦发银行"),("601229", "上海银行"),
        ("002007", "华兰生物"),("300760", "迈瑞医疗"),("002821", "凯莱英"),
        ("300347", "泰格医药"),("603392", "万泰生物"),("688981", "中芯国际"),
        ("002371", "北方华创"),("603501", "韦尔股份"),("688012", "中微公司"),
        ("002049", "紫光国微"),("600703", "三安光电"),("000063", "中兴通讯"),
        ("002916", "深南电路"),("603986", "兆易创新"),("300782", "卓胜微"),
        ("002428", "云南铜业"),("000630", "铜陵有色"),("601168", "西部矿业"),
        ("600362", "江西铜业"),("000831", "中国稀土"),("600010", "包钢股份"),
        ("002155", "湖南黄金"),("600489", "中金黄金"),
        ("000975", "银泰黄金"),("600547", "山东黄金"),("002352", "顺丰控股"),
        ("601006", "大秦铁路"),("601919", "中远海控"),
        ("600690", "海尔智家"),("000921", "海信家电"),("002032", "苏泊尔"),
        ("603288", "海天味业"),("002557", "洽洽食品"),("603345", "安井食品")
    ]

    for code, name in builtin:
        conn.execute("INSERT OR IGNORE INTO stock_list (code, name) VALUES (?, ?)", (code, name))
    conn.commit()
    cnt = conn.execute("SELECT COUNT(*) as c FROM stock_list").fetchone()["c"]
    conn.close()
    return jsonify({"status": "ok", "count": cnt})

if __name__ == "__main__":
    app.run(debug=True, port=5001)
