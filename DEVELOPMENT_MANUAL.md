# 明势量化 · 开发手册

> 版本：v2.3 | 最后更新：2026-06-03
> 目标用户：15万元以下小额投资者的A股中线量化平台

---

## 一、产品定位

| 维度 | 定位 |
|------|------|
| 用户 | 15万元以下本金、没时间盯盘的上班族/小散户 |
| 策略 | 均线多头排列 + 事件驱动辅助（中低频动量） |
| 调仓 | 动态10~30天，评分驱动，Top5等权 |
| 回测 | 2024-01 ~ 2026-05（29个月），+46.8%，回撤8.34% |
| 形态 | Web平台（Flask）+ 推送（飞书/企业微信） |
| 开源 | GitHub 全代码开源，数据可复现 |

---

## 二、架构总览

### 2.1 三层架构

```
┌──────────────────────────────────────┐
│          Presentation Layer          │
│  Flask Templates (Jinja2)           │
│  /  /whitepaper /signals /portfolio  │
│  /dashboard /push /settings /admin   │
└──────────────────┬───────────────────┘
                   │
┌──────────────────▼───────────────────┐
│          Strategy Layer              │
│  daily_screening.py   → 选股+新闻标签  │
│  realtime_monitor.py  → 盘中每分钟盯盘  │
│  daily_monitor.py     → 盘后止盈止损+复盘│
│  rebalance_daily.py   → 动态10~30天调仓 │
│  news_fetcher.py      → 新闻事件扫描    │
└──────────────────┬───────────────────┘
                   │
┌──────────────────▼───────────────────┐
│          Data Layer                  │
│  SQLite (quant.db)                  │
│  signal_pool / strategy_positions    │
│  watch_pool / news_cache             │
│  trade_records / strategy_log        │
│  users / user_push_settings          │
│  page_views                          │
└──────────────────────────────────────┘
```

### 2.2 部署架构

```
用户 → Cloudflare DNS → Nginx (443 SSL)
       → Gunicorn (127.0.0.1:5002)
       → Flask App → SQLite
定时任务 (cron) → Python 脚本 → 飞书/企微 Webhook
```

**服务器**：168.144.39.53（DigitalOcean 新加坡）
**域名**：quant.aicreditsapi.com
**进程**：Gunicorn 4 workers，systemd 托管（quant-platform.service）

---

## 三、数据模型

### 3.1 核心表

| 表名 | 用途 | 写入方 | 读取方 |
|------|------|--------|--------|
| `signal_pool` | 每日选股信号池（含新闻标签） | daily_screening | signals.html, push_manager |
| `strategy_positions` | 策略模拟持仓 | rebalance_daily / daily_monitor | portfolio.html, realtime_monitor |
| `trade_records` | 历史交易记录 | daily_monitor / rebalance_daily | dashboard.html, whitepaper |
| `watch_pool` | 事件关注池（有利好未达标） | daily_screening | signals.html, push_manager |
| `news_cache` | 新闻缓存（防重复抓取） | news_fetcher | daily_screening |
| `strategy_log` | 策略决策日志（PDCA数据源） | 各脚本 | 策略分析 |
| `users` | 用户账户 | register | 全部页面 |
| `user_push_settings` | 推送配置 | push页面 | push_manager, realtime_monitor |

### 3.2 signal_pool 关键字段

| 字段 | 类型 | 说明 |
|------|------|------|
| date | TEXT | 选股日期 |
| stock_code | TEXT | 股票代码 |
| stock_name | TEXT | 股票名称 |
| score | REAL | 综合评分 |
| news_tag | TEXT | 🔥双重确认 / 📊纯量化 / 空 |
| news_title | TEXT | 触发标签的新闻标题 |

### 3.3 watch_pool 关键字段

| 字段 | 类型 | 说明 |
|------|------|------|
| date | TEXT | 日期 |
| news_title | TEXT | 利好新闻标题 |
| ma_status | TEXT | 距离MA突破的差距描述 |
| stage | TEXT | 观察/关注/升级/失效 |
| upgraded_at | TEXT | 升级为正式信号的时间 |

### 3.4 strategy_log 关键字段

| 字段 | 类型 | 说明 |
|------|------|------|
| log_type | TEXT | screening/recap/rebalance/alert/tuning |
| content | TEXT | 日志内容 |
| extra_data | TEXT | JSON结构化数据 |

---

## 四、策略流程

### 4.1 交易日时间线

```
08:30 ─── 盘前早报推送（隔夜美股+事件关注+持仓预警+信号摘要）
         push_manager.py morning

09:30-11:30 ─── 盘中盯盘（每分钟）
13:00-15:00     realtime_monitor.py
                → 每分钟腾讯API拉实时价
                → 接近止盈/止损→推送到手机

15:35 ─── 收盘选股 + 动态调仓 + 盘后处理
         daily_screening.py + rebalance_daily.py + daily_monitor.py
         → 105只标的 → MA5>10>20+量增+涨幅约束
         → 候选股票检查新闻 → 🔥双重确认/📊纯量化标签
         → 非候选有利好 → 写入watch_pool
         → 动态调仓：评估持仓vs信号池，10~30天评分驱动
         → 自动执行模拟盘（加仓/换股/减仓/持有）
         → 生成 trade_orders.json（供QMT读取）
         → 止盈≥20%卖出 | 止损破MA20卖出 | 超时>30天卖出
         → 用户跟随模式：同步操作到用户仓
         → 生成复盘报告 + 推送决策报告 + 写strategy_log

15:40 ─── 信号推送
         push_manager.py signal

每周五 ─── 信号健康检查（人肉 + 查询strategy_log）
每10~30天 ─── 动态调仓+参数调优（数据驱动）
```

### 4.2 PDCA循环

```
P（计划）→ 策略规则定义（MA因子+新闻因子）
  ↓
D（执行）→ 选股+新闻扫描+关注池+持仓操作（每日）
  ↓
C（检查）→ strategy_log留存 + 复盘推送（每日）
  ↓
A（改进）→ 对比 🔥vs📊 胜率 → 调参（动态10~30天）
```

---

## 五、页面结构

### 5.1 路由表

| 路由 | 模板 | 访问 | 说明 |
|------|------|------|------|
| `/` | index.html | 公开 | 首页，回测数据+卖点 |
| `/whitepaper` | whitepaper.html | 公开 | 策略白皮书 |
| `/register` | register.html | 公开 | 注册（含用户协议） |
| `/login` | login.html | 公开 | 登录 |
| `/feedback` | feedback.html | 公开 | 建议反馈 |
| `/dashboard` | dashboard.html | 登录 | 回测数据面板 |
| `/signals` | signals.html | 登录 | 信号池（全部/🔥/📡 Tab） |
| `/portfolio` | portfolio.html | 登录 | 持仓对比 |
| `/push` | push.html | 登录 | 推送配置 |
| `/settings` | settings.html | 登录 | 个人设置 |
| `/admin/stats` | admin_stats.html | 管理员 | 管理统计 |
| `/sitemap.xml` | — | 公开 | SEO提交 |
| `/robots.txt` | — | 公开 | SEO提交 |

### 5.2 导航顺序

登录后导航栏：**信号池 → 模拟持仓 → 回测数据 → 信号推送**

### 5.3 信号池页Tab

| Tab | 内容 | 数据源 |
|-----|------|--------|
| 📋 全部信号 | signal_pool当日全部候选 | signal_pool |
| 🔥 双重确认 | news_tag='🔥'的候选 | signal_pool |
| 📡 事件关注 | 有利好但未达标的股票 | watch_pool |

---

## 六、推送体系

### 6.1 推送时间与内容

| 时间 | 类型 | 内容 |
|------|------|------|
| 08:30 | 盘前早报 | 🌙隔夜美股 + 📡事件关注 + 🔥策略信号 + ⚠️持仓预警 |
| 交易时段 | 盘中预警 | ⚠️接近止盈/止损线即时提醒 |
| 15:35 | 盘后处理 | ✅今日操作（止盈/止损） + 📊持仓详情 + 📡信号分类 |
| 15:40 | 信号推送 | 📡今日信号池Top5 |
| 周五20:00 | 周报 | 本周盈亏总结 |

### 6.2 推送渠道

- **飞书 Webhook**（默认）
- **企业微信 Webhook**（如果配置，优先使用）
- 自动识别：`push_manager.py` 检测 wecom_webhook 非空则走企微

### 6.3 用户配置项

- 推送方式：飞书/企业微信
- 早报推送（push_morning）
- 信号推送（push_signal）
- 盘中预警（push_alert）
- 周报推送（push_weekly）

### 6.4 用户跟随（策略同步）

用户可在推送页开启「同步策略操作」，开启后：

- 模拟盘调仓 → 用户仓自动同比例操作
- 模拟盘止盈止损 → 用户仓同步卖出
- 用户开启后无需手动操作持仓
- 开关保存在 `user_push_settings.follow_strategy`

### 6.5 交易指令文件

每次调仓同步生成 `trade_orders.json`，结构如：

```json
{
  "date": "2026-06-03",
  "orders": [
    {"action": "sell", "stock_code": "601318", "shares": 500, "reason": "评分差5分换股"},
    {"action": "buy", "stock_code": "600519", "price": 1680, "shares": 200, "reason": "新候选评分18.2"}
  ]
}
```

此文件供未来QMT对接读取，当前仅生成不执行。

---

## 七、新闻扫描模块

### 7.1 数据源

| 源 | 方式 | 优先级 |
|----|------|--------|
| 东方财富搜索API | JSONP | 1（首选） |
| 新浪财经个股新闻 | HTML解析 | 2（备用） |
| 同花顺个股新闻 | JSON解析 | 3（备用） |

### 7.2 关键词规则

```
利好词：中标、增持、回购、突破、获批、投产、签约、战略合作...
利空词：减持、立案、亏损、处罚、跌停、违约、ST、退市...
```

评分方式：命中利好词数 > 利空词数 → 利好；反之 → 利空；相等 → 中性。

### 7.3 隔夜美股

腾讯美股指数API（qt.gtimg.cn/q=usDJI,usIXIC,usSPX）
→ 获取道琼斯、纳斯达克、标普500收盘价与涨跌幅

---

## 八、自动化任务

### 8.1 Crontab

```
# 盘中实时盯盘（每分钟，交易时段由脚本内is_trading_hours过滤）
* 9,10,11 * * 1-5 cd /var/www/quant_platform && python3 realtime_monitor.py
* 13,14 * * 1-5 cd /var/www/quant_platform && python3 realtime_monitor.py

# 收盘后执行（15:35三条并行）
30 15 * * 1-5 daily_screening.py   # 选股+新闻扫描+关注池
35 15 * * 1-5 rebalance_daily.py   # 动态调仓（10~30天评分驱动）
35 15 * * 1-5 daily_monitor.py     # 止盈止损+复盘

# 推送
30 8 * * 1-5 push_manager.py morning   # 盘前早报
40 15 * * 1-5 push_manager.py signal   # 信号推送
```

---

## 九、迭代历史

| 版本 | 日期 | 核心变更 |
|------|------|---------|
| **v2.3** | 2026-06-03 | 动态调仓10~30天、用户跟随、交易指令文件、首页4卖点、admin运营看板、page_views统计 |
| **v2.2** | 2026-06-03 | 事件驱动维度、watch_pool、PDCA闭环、全站一致性 |
| **v2.1** | 2026-06-01 | 模块化重构、实时盯盘、WeCom双推送、合规修复 |
| **v2.0** | 2026-06-01 | 20天调仓、Top5持仓、59笔回测、46.8%收益 |
| **v1.3** | 2026-05-31 | MA60大盘过滤、综合评分算法、24笔回测 |
| **v1.2** | 2026-04 | Top5等权替代单股满仓、超时30天平仓 |
| **v1.0** | 2025-07 | 初始MA5>10>20策略、单股满仓、调仓替换 |

### 9.1 v2.1 模块化重构要点

| 改动 | 文件 | 说明 |
|------|------|------|
| 信号池分离 | daily_screening → signal_pool | 不再直接写strategy_positions |
| 盘中盯盘 | realtime_monitor.py 🆕 | 每分钟拉腾讯实时价 |
| 盘后处理 | daily_monitor.py | 止盈/止损/超时执行 |
| 动态调仓 | rebalance_daily.py 🆕 | 10~30天动态，评分驱动，加/减/换/等 |
| 双推送 | push.py | 飞书+企业微信并行 |

### 9.2 v2.2 事件驱动要点

| 改动 | 文件 | 说明 |
|------|------|------|
| 新闻抓取 | news_fetcher.py 🆕 | 三源串联，关键词判断 |
| 关注池 | watch_pool 🆕 | 有利好未达标提前关注 |
| 双重确认 | signal_pool.news_tag | 🔥/📊 标签分类 |
| PDCA日志 | strategy_log 🆕 | 每日决策全记录 |
| 复盘丰富 | daily_monitor.recap | 明细+分类+大盘状态 |
| 盘前早报 | push_manager.morning | 隔夜美股+事件关注+预警 |

### 9.3 v2.3 动态调仓+运营体系要点

| 改动 | 文件 | 说明 |
|------|------|------|
| 动态调仓 | rebalance_daily.py 🆕 | 10~30天评分驱动，替代固定20天 |
| 用户跟随 | follow_strategy | 模拟盘操作自动映射用户仓 |
| 交易指令 | trade_orders.json | 供QMT对接的标准格式 |
| 首页卖点 | index.html | 4张卡片（预警/双重确认/动态调仓/数据迭代） |
| 运营看板 | admin_stats.html | 5行统计+流量+热门页面 |
| 页面统计 | page_views | 自动记录每次访问 |
| 新闻溯源 | news_fetcher | 新闻推送带🔍原文链接 |

---

## 十、产品形态

### 10.1 用户体系

| 类型 | 权限 | 期限 |
|------|------|------|
| 未注册 | 查看首页+白皮书 | — |
| 试用用户 | 查看全部数据+推送 | 90天 |
| 付费用户 | 全部功能 | 永久 |
| 管理员 | 管理后台 | — |

### 10.2 商业模式

当前阶段（日均访客<50）：**免费试用 + 捐赠支持**
触发付费转型条件：
- 日均访客 > 50 或 主动询问付费 > 5人
- 可选：打赏、知识星球、一对一咨询、券商导流

### 10.3 收入潜力分析

| 模式 | 预估转化率 | 月收入（1000访客） |
|------|-----------|------------------|
| 打赏（¥19.9起） | 2% | ¥398 |
| 知识星球（¥99/年） | 1% | ¥990 |
| 券商导流 | CPA ¥50-100/户 | ¥500-1000 |
| 一对一咨询（¥299/次） | 0.5% | ¥1495 |

---

## 十一、SEO与合规

### 11.1 关键词策略

| 关键词 | 位置 | 意图 |
|--------|------|------|
| 量化策略平台 | 首页title | 品牌 |
| 均线多头排列 | 首页、白皮书 | 策略 |
| A股量化工具 | 首页meta | 功能 |
| 回测数据 | 首页、白皮书 | 证据 |
| 选股信号 | 信号页 | 价值 |

### 11.2 合规要点

- ❌ 禁止："推荐股票"、"买入/卖出"、"保证收益"
- ✅ 使用："策略信号"、"入选/调出"、"仅供参考"
- 首页底部完整免责声明（4条）
- 注册含用户协议
- 所有数据标注"模拟盘"，加风险提示

---

## 十二、本地开发

```bash
# 克隆
git clone https://github.com/wyl743405571-cpu/ming-shi-quant
cd ming-shi-quant

# 依赖
pip install flask werkzeug gunicorn

# 运行
python app.py
# → http://localhost:5001

# 管理员
账号: admin / admin123456
```

### 关键路径

```
开发:   C:\Users\74340\WorkBuddy\2026-05-31-09-58-00\quant_repo\
服务器: /var/www/quant_platform/
部署:   SFTP上传 + systemctl restart quant-platform
域名:   quant.aicreditsapi.com → 127.0.0.1:5002
```
