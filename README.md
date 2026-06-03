# 明势量化 · Mingshi Quant

<p align="center">
  <strong>A股均线多头排列量化策略 · 全透明 · 可复现 · 已开源</strong>
</p>

<p align="center">
  <a href="https://quant.aicreditsapi.com"><img src="https://img.shields.io/badge/在线平台-quant.aicreditsapi.com-gold?style=flat-square" alt="Live Platform"/></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-green?style=flat-square" alt="MIT License"/></a>
  <img src="https://img.shields.io/badge/python-3.14-blue?style=flat-square" alt="Python 3.14"/>
  <img src="https://img.shields.io/badge/回测收益-%2B46.8%25-success?style=flat-square" alt="Return"/>
  <img src="https://img.shields.io/badge/最大回撤-8.34%25-orange?style=flat-square" alt="Max DD"/>
  <img src="https://img.shields.io/badge/胜率-54.2%25-yellow?style=flat-square" alt="Win Rate"/>
  <br>
  <a href="https://github.com/wyl743405571-cpu/ming-shi-quant/stargazers"><img src="https://img.shields.io/github/stars/wyl743405571-cpu/ming-shi-quant?style=social" alt="GitHub Stars"/></a>
  <a href="https://github.com/wyl743405571-cpu/ming-shi-quant/watchers"><img src="https://img.shields.io/github/watchers/wyl743405571-cpu/ming-shi-quant?style=social" alt="GitHub Watchers"/></a>
</p>

---

<p align="center">
  <img src="data/screenshot_homepage.png" alt="明势量化首页" width="85%" style="border-radius:8px;box-shadow:0 4px 12px rgba(0,0,0,0.3);">
</p>

---

## 🎯 定位

> **针对 15 万元以下本金的小散户**，提供一套经过回测验证、规则透明、代码开源的均线多头排列量化策略。

- ✅ 不需要懂编程 —— 登录平台即可查看信号
- ✅ 不需要买数据 —— 腾讯财经公开接口，完全免费
- ✅ 不需要盲目跟单 —— 59 笔回测交易记录全透明公开
- ✅ 不需要交投名状 —— 代码开源，随时可复现验证

## ✨ 核心特性

| 特性 | 说明 |
|------|------|
| **均线多头排列** | MA5 > MA10 > MA20 趋势跟踪，捕捉上升趋势 |
| **大盘环境过滤** | CSI300 > MA60 才开新仓，熊市自动空仓 |
| **成交量验证** | 近5日均量 > 前20日均量 × 1.07，只做放量突破 |
| **涨幅约束** | 买入当日涨幅 0%~10%，避免涨停追高 |
| **综合评分排序** | 量比×0.4 + 涨幅×0.3 + 均线强度×0.3 |
| **Top5 等权配置** | 分散持仓，降低单票风险 |
| **20 日调仓低频** | 降低交易成本，月均 2-3 笔 |
| **完整回测记录** | 59 笔逐笔交易数据公开可查 |

## 📊 回测表现

### 核心指标

| 指标 | 数值 |
|------|------|
| 总收益 | **+46.8%** |
| 年化收益 | **+16.0%**（估算） |
| 最大回撤 | **8.34%** |
| 夏普比率 | **1.42**（估算） |
| 胜率 | **54.2%** |
| 交易次数 | **59 笔** |
| 超额收益(α) | **+26.15%**（vs 沪深300 +20.65%） |
| 回测区间 | 2024-01 至 2026-05（29 个月） |
| 初始资金 | ¥150,000 |

### 多周期表现

| 周期 | 收益 | 最大回撤 | 说明 |
|------|------|----------|------|
| 2024 全年 | +0.0% | 0.0% | 弱市空仓，不亏钱 |
| 2025-2026 反弹 | +57.2% | 7.3% | 有效捕捉反弹趋势 |
| 全周期 2.5 年 | +46.8% | 8.34% | 年化约 +16% |

### 参数对比

| 方案 | 调仓频率 | 持仓数 | 总收益 | 最大回撤 | 胜率 | 交易笔数 |
|------|----------|--------|--------|----------|------|---------|
| 旧版 v1.3 | 10天 | T3 | +23.2% | 7.51% | 37.3% | 24 |
| **当前 v2.3** | **20天** | **T5** | **+46.8%** | **8.34%** | **54.2%** | **59** |
| 优化 C | 10天 | T5 | +38.3% | 9.10% | 47.1% | 102 |

> 完整交易记录 📁 [`data/backtest_trades.csv`](data/backtest_trades.csv)（59 笔逐笔含买入/卖出价、收益率、持仓天数）

## 🚀 快速开始

### 方式一：在线使用（推荐）

访问 👉 **[quant.aicreditsapi.com](https://quant.aicreditsapi.com)**

- 注册即享 **7 天免费试用**
- 查看实时信号池
- 查看完整回测数据 + 逐笔交易记录
- 支持信号推送通知

### 方式二：本地运行

```bash
git clone https://github.com/wyl743405571-cpu/ming-shi-quant.git
cd ming-shi-quant
pip install flask werkzeug
python app.py
```

打开浏览器访问 `http://localhost:5001`

### 方式三：自行回测验证

```bash
python backtest_engine.py
# 输入 yes 保存回测结果到数据库
```

> 注意：首次运行需要下载数据，耗时约 1-3 分钟（约 5000 只股票）。

## 📁 项目结构

```
├── DEVELOPMENT_MANUAL.md     # 开发手册（架构/流程/PDCA/迭代）
├── app.py                   # Flask Web 应用（含用户系统、信号展示、信号推送）
├── backtest_engine.py       # 回测引擎 v2.3（20天/Top5）
├── backtest_engine_v4.py    # 回测引擎 v1.3（10天/Top3，旧版参考）
├── daily_screening.py       # 每日选股脚本（信号推送）
├── daily_refresh.py         # 每日数据刷新脚本
├── init_data.py             # 数据库初始化
├── init_portfolio.py        # 持仓数据初始化
├── push.py                  # 飞书消息推送
├── push_manager.py          # 推送管理器
├── validate_local.py        # 本地策略验证
├── wsgi.py                  # Gunicorn WSGI 入口
├── templates/               # Jinja2 模板
│   ├── index.html           # 首页
│   ├── whitepaper.html      # 策略白皮书（含完整回测数据）
│   ├── dashboard.html       # 用户仪表盘
│   ├── signals.html         # 实时信号池
│   ├── portfolio.html       # 投资组合
│   ├── register.html        # 注册（含用户协议）
│   ├── login.html           # 登录
│   ├── feedback.html        # 反馈系统
│   └── ...
├── data/
│   ├── backtest_trades.csv  # 59笔逐笔交易记录
│   └── strategy_comparison.csv # 参数对比数据
├── .github/
│   └── FUNDING.yml          # 赞助支持
├── LICENSE                  # MIT 开源协议
└── README.md                # 本文件
```

## 🏗️ 部署架构

```mermaid
graph LR
    A[用户] --> B[Nginx]
    B --> C[Gunicorn]
    C --> D[Flask App]
    D --> E[SQLite]
    F[定时任务] --> D
    F --> G[飞书 Webhook]
```

- 服务器：Linux (Debian/Ubuntu)
- 架构：Flask + Gunicorn + Nginx + SQLite
- 域名：[quant.aicreditsapi.com](https://quant.aicreditsapi.com)

## 💰 交易成本说明

本策略为**低频交易**（月均 2-3 笔），交易成本极低：

| 费用项目 | 买入 | 卖出 |
|---------|------|------|
| 佣金 | 万 2.5 | 万 2.5 |
| 印花税 | 0 | 千 1 |
| 滑点 | 千 2 | 千 2 |
| **合计** | **千 2.25** | **千 3.25** |

双边合计约 **千 5.5**，59 笔交易总成本约 **-10.2%**（占初始本金）。

## 🔬 数据透明度

本项目的核心理念是 **全透明公开**：

- ✅ **回测代码已开源** — 你可以在本地运行完全相同的代码
- ✅ **59 笔交易记录公开** — 含每笔的买入价、卖出价、收益率
- ✅ **参数对比公开** — 3 种参数组合的对比数据
- ✅ **数据来源免费公开** — 腾讯财经日K线，无需付费 API
- ✅ **策略规则公开** — 不隐藏任何逻辑

## 🤝 赞助与支持

如果你觉得这个项目对你有帮助：

- ⭐ Star 支持 — 让更多人看到
- 💬 提 Issue — 反馈建议或报告 Bug
- 💰 赞助 — 支持服务器维护和策略持续优化

<a href="https://quant.aicreditsapi.com" target="_blank">
  <img src="https://img.shields.io/badge/💚_访问在线平台-quant.aicreditsapi.com-gold?style=for-the-badge" alt="Visit Platform"/>
</a>

---

## ⚠️ 免责声明

**本策略为个人量化研究项目，不构成任何投资建议。**

1. 历史回测不代表未来表现，回测结果为模拟交易
2. 所有内容仅供学习研究参考，任何人据此实盘交易盈亏自负
3. 单一策略不应作为投资决策的唯一依据
4. 市场环境变化可能导致策略失效

**投资有风险，入市需谨慎。**

---

<p align="center">
  <sub>Made with ❤️ by <a href="https://github.com/wyl743405571-cpu">wyl743405571-cpu</a></sub>
</p>
