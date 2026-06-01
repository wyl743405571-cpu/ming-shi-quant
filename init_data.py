#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
初始化模拟数据（用于本地验证）
运行：python init_data.py
"""

import sqlite3
import os
from datetime import datetime, timedelta
import random
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# 先导入并运行建表逻辑
from app import init_db, DB_PATH

def init_data():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()

    # 清空已有数据（仅开发用）
    c.execute("DELETE FROM portfolio")
    c.execute("DELETE FROM signals")
    conn.commit()

    # --- 1. 模拟盘收益数据（近60天）---
    base_return = 0.0
    base_annual = 0.0
    base_dd = 0.0
    for i in range(60):
        d = (datetime.now() - timedelta(days=60-i)).strftime("%Y-%m-%d")
        # 模拟收益曲线（震荡向上）
        daily_return = random.uniform(-0.03, 0.05)
        base_return += daily_return
        base_annual = base_return * (252 / (i+1))
        base_dd = min(base_dd, -abs(random.uniform(0.02, 0.08)))

        c.execute(
            "INSERT INTO portfolio (date, total_return, annual_return, max_drawdown, sharpe_ratio, win_rate, total_trades, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (d, round(base_return*100, 2), round(base_annual*100, 2),
             round(base_dd*100, 2), round(random.uniform(1.5, 3.0), 2),
             round(random.uniform(55, 70), 1), random.randint(5, 20),
             datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        )

    # --- 2. 选股信号数据（近30天）---
    stock_pool = [
        ("600519", "贵州茅台"), ("300750", "宁德时代"), ("000858", "五粮液"),
        ("601318", "中国平安"), ("600036", "招商银行"), ("000333", "美的集团"),
        ("002594", "比亚迪"), ("600900", "长江电力"), ("601012", "隆基绿能"),
    ]
    for i in range(30):
        d = (datetime.now() - timedelta(days=30-i)).strftime("%Y-%m-%d")
        # 每天随机选1-3只股票
        n = random.randint(1, 3)
        selected = random.sample(stock_pool, n)
        for code, name in selected:
            vol_ratio = round(random.uniform(1.5, 3.5), 1)
            price = round(random.uniform(50, 300), 2)
            reason = "5MA>10MA>20MA，量比%.1f" % vol_ratio
            c.execute(
                "INSERT INTO signals (date, stock_code, stock_name, signal_type, price, ma5, ma10, ma20, vol_ratio, reason, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (d, code, name, "buy", price,
                 round(price*1.02, 2), round(price*1.01, 2), price,
                 vol_ratio, reason,
                 datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
            )

    conn.commit()
    conn.close()
    print("[OK] 模拟数据初始化完成")
    print("   - 收益数据：60天")
    print("   - 选股信号：30天")

if __name__ == "__main__":
    init_data()
