# 明势量化 - Mingshi Quant Platform

A股量化策略平台，针对 15 万元以下本金小散户。基于趋势跟踪策略，通过 MA 多头排列筛选与量价因子评分实现选股。

## 策略概览 (v2.0)

- **核心策略**：MA5 > MA10 > MA20 均线多头排列 + 量增 > 7% + 涨幅 0~10%
- **大盘过滤**：CSI300 MA60 趋势过滤
- **调仓频率**：每 20 个交易日
- **持仓数量**：Top 5（等权）
- **回测表现**：+46.8% 净收益, 8.3% 最大回撤, 54.2% 胜率, 59 笔交易
- **回测周期**：2024-01 至 2026-05（覆盖弱市与强市）

## 项目结构

```
├── app.py                  # Flask 主应用
├── backtest_engine.py      # 回测引擎（v2.0 生产版本）
├── daily_screening.py      # 每日选股脚本
├── daily_refresh.py        # 每日数据刷新
├── push.py                 # 飞书推送
├── push_manager.py         # 推送管理器
├── wsgi.py                 # Gunicorn WSGI 入口
├── init_data.py            # 数据初始化
├── init_portfolio.py       # 持仓初始化
├── validate_local.py       # 本地策略验证
└── templates/              # Jinja2 模板
    ├── index.html          # 首页
    ├── whitepaper.html     # 策略白皮书（含全透明回测数据）
    ├── dashboard.html      # 用户仪表盘
    ├── signals.html        # 信号池
    ├── portfolio.html      # 投资组合
    ├── register.html       # 注册（含用户协议）
    ├── login.html          # 登录
    ├── feedback.html       # 反馈系统
    ├── settings.html       # 用户设置
    ├── base.html           # 基础模板
    └── admin_stats.html    # 管理后台
```

## 部署

- 服务器：168.144.39.53:22222 (root)
- 域名：quant.aicreditsapi.com
- 架构：Flask + SQLite + Gunicorn + Nginx
