#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
量化平台数据生成脚本
生成模拟收益曲线数据，写入 portfolio 表
运行：python init_portfolio.py
"""

import sqlite3
import os
import sys
from datetime import datetime, timedelta
import random

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "quant.db")

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def init_portfolio_data():
    """生成60天模拟收益数据"""
    conn = get_db()
    
    # 清空旧数据
    conn.execute("DELETE FROM portfolio")
    
    base_date = datetime.now() - timedelta(days=60)
    initial_cash = 100000.0
    current_value = initial_cash
    
    data_list = []
    max_value = initial_cash
    max_drawdown = 0.0
    
    for i in range(60):
        trade_date = (base_date + timedelta(days=i)).strftime("%Y-%m-%d")
        
        # 模拟日收益（-3% ~ +5%，偏正期望）
        daily_return = random.gauss(0.002, 0.015)  # 均值0.2%，标准差1.5%
        current_value *= (1 + daily_return)
        
        # 计算年化收益
        total_return = (current_value - initial_cash) / initial_cash * 100
        trading_days = i + 1
        annual_return = total_return / trading_days * 242  # 一年约242个交易日
        
        # 计算最大回撤
        if current_value > max_value:
            max_value = current_value
        drawdown = (max_value - current_value) / max_value * 100
        if drawdown > max_drawdown:
            max_drawdown = drawdown
        
        # 计算夏普比率（简化）
        sharpe = (annual_return / 100) / 0.15 if i > 20 else 0.0  # 假设年化波动率15%
        
        # 胜率（基于近期数据模拟）
        win_rate = 55.0 + random.gauss(0, 10)
        win_rate = max(30.0, min(80.0, win_rate))
        
        data_list.append((
            trade_date,
            round(total_return, 2),
            round(annual_return, 2),
            round(max_drawdown, 2),
            round(sharpe, 2),
            round(win_rate, 2),
            trading_days
        ))
    
    # 批量插入
    conn.executemany(
        "INSERT INTO portfolio (date, total_return, annual_return, max_drawdown, sharpe_ratio, win_rate, total_trades) VALUES (?, ?, ?, ?, ?, ?, ?)",
        data_list
    )
    conn.commit()
    
    # 同时生成一些信号数据
    conn.execute("DELETE FROM signals")
    stock_pool = [
        ("600519", "贵州茅台"),
        ("600900", "长江电力"),
        ("000858", "五粮液"),
        ("300750", "宁德时代"),
        ("002594", "比亚迪"),
    ]
    signal_types = ["buy", "sell"]
    for i in range(30):
        sig_date = (base_date + timedelta(days=random.randint(0, 59))).strftime("%Y-%m-%d")
        stock = random.choice(stock_pool)
        sig_type = random.choice(signal_types)
        price = round(random.uniform(50.0, 200.0), 2)
        conn.execute(
            "INSERT INTO signals (date, stock_code, stock_name, signal_type, price, reason, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (sig_date, stock[0], stock[1], sig_type, price, "均线多头排列+量比放大", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        )
    conn.commit()
    conn.close()
    
    print(f"[OK] 已生成 {len(data_list)} 条收益数据")
    print(f"[OK] 已生成 30 条选股信号")
    print(f"  最终总资产: {current_value:.2f}")
    print(f"  总收益率: {total_return:.2f}%")
    print(f"  最大回撤: {max_drawdown:.2f}%")

if __name__ == "__main__":
    init_portfolio_data()
