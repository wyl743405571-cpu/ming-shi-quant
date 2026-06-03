#!/usr/bin/env python3
"""
news_fetcher.py - 财经新闻抓取模块
为量化策略提供事件驱动维度的信息标签

数据源（免费，无需API Key）：
1. 东方财富个股新闻：https://so.eastmoney.com/news/s?keyword=股票名
2. 新浪财经个股新闻：https://vip.stock.finance.sina.com.cn/corp/go.php/vCB_AllNewsStock/symbol/股票代码.phtml

用法：
    from news_fetcher import fetch_news_for_stock
    news = fetch_news_for_stock("中国平安", "601318")
    # → [{"title": "...", "sentiment": "利好/利空/中性", "date": "..."}]
"""
import urllib.request
import json
import re
import datetime

# ============ 关键词规则 ============

POSITIVE_KW = [
    '中标', '增持', '回购', '突破', '获批', '投产', '签约',
    '战略合作', '业绩预增', '扭亏', '创新高', '订单',
    '利好', '上涨', '涨停', '放量', '突破', '获准',
    '补贴', '减免', '授信', '注资', '合并', '收购',
    '专利', '研发突破', '评级上调', '买入', '推荐',
]

NEGATIVE_KW = [
    '减持', '立案', '亏损', '处罚', '跌停', '违约',
    'ST', '退市', '预警', '下调', '利空', '下跌',
    '暴跌', '崩盘', '调查', '监管', '问询', '冻结',
    '诉讼', '仲裁', '停产', '裁员', '降级', '卖出',
]

def analyze_sentiment(title):
    """分析新闻标题的情感倾向"""
    title_lower = title.lower()
    pos_score = sum(1 for kw in POSITIVE_KW if kw in title)
    neg_score = sum(1 for kw in NEGATIVE_KW if kw in title)
    if pos_score > neg_score:
        return '利好'
    elif neg_score > pos_score:
        return '利空'
    return '中性'

def fetch_news_eastmoney(stock_name, stock_code):
    """从东方财富接口获取个股新闻"""
    news_list = []
    try:
        url = f'https://search-api-web.eastmoney.com/search/jsonp?cb=jQuery&param=%7B%22uid%22%3A%22%22%2C%22keyword%22%3A%22{urllib.request.quote(stock_name)}%22%2C%22type%22%3A%5B%22cmsArticleWebOld%22%5D%2C%22client%22%3A%22web%22%2C%22clientType%22%3A%22web%22%2C%22clientVersion%22%3A%22curr%22%2C%22param%22%3A%7B%22cmsArticleWebOld%22%3A%7B%22searchScope%22%3A%22default%22%2C%22sort%22%3A%22default%22%2C%22pageIndex%22%3A1%2C%22pageSize%22%3A10%7D%7D%7D'
        req = urllib.request.Request(url, headers={
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            'Referer': 'https://so.eastmoney.com/'
        })
        resp = urllib.request.urlopen(req, timeout=8).read().decode('utf-8', errors='replace')
        json_str = re.search(r'jQuery\((.+)\)', resp)
        if json_str:
            data = json.loads(json_str.group(1))
            articles = data.get('data', {}).get('list', data.get('result', {}).get('list', []))
            for art in (articles or [])[:5]:
                title = art.get('title', art.get('articleTitle', '')).strip()
                date = art.get('date', art.get('showDate', ''))[:10]
                art_id = art.get('id', art.get('articleId', ''))
                art_url = f'https://finance.eastmoney.com/a/{art_id}.html' if art_id else f'https://so.eastmoney.com/news/s?keyword={urllib.request.quote(stock_name)}'
                if title and len(title) > 5:
                    news_list.append({
                        'title': re.sub(r'<[^>]+>', '', title),
                        'date': date,
                        'source': '东方财富',
                        'url': art_url,
                        'sentiment': analyze_sentiment(title)
                    })
    except:
        pass
    return news_list


def fetch_news_sina(stock_code):
    """从新浪财经获取个股新闻（备用）"""
    news_list = []
    try:
        prefix = 'sh' if stock_code.startswith('6') else 'sz'
        page_url = f'https://vip.stock.finance.sina.com.cn/corp/go.php/vCB_AllNewsStock/symbol/{prefix}{stock_code}.phtml'
        req = urllib.request.Request(page_url, headers={'User-Agent': 'Mozilla/5.0'})
        resp = urllib.request.urlopen(req, timeout=8).read().decode('gbk', errors='replace')
        # 提取新闻标题和链接
        links = re.findall(r'<a href="(.*?)".*?target="_blank".*?>(.*?)</a>', resp)
        dates = re.findall(r'(\d{4}-\d{2}-\d{2})', resp)
        for i, (href, title) in enumerate(links[:5]):
            title = title.strip()
            if len(title) > 5:
                full_url = f'https://vip.stock.finance.sina.com.cn{href}' if href.startswith('/') else href
                d = dates[i] if i < len(dates) else ''
                news_list.append({
                    'title': title,
                    'date': d,
                    'source': '新浪财经',
                    'url': full_url,
                    'sentiment': analyze_sentiment(title)
                })
    except:
        pass
    return news_list


def fetch_news_10jqka(stock_code):
    """从同花顺获取个股新闻（最可靠免费源）"""
    news_list = []
    try:
        page_url = f'https://stockpage.10jqka.com.cn/{stock_code}/'
        req = urllib.request.Request(f'https://basic.10jqka.com.cn/api/stock/comment/{stock_code}/news.shtml', headers={
            'User-Agent': 'Mozilla/5.0',
            'Referer': page_url
        })
        resp = urllib.request.urlopen(req, timeout=8).read().decode('utf-8', errors='replace')
        news_data = re.findall(r'"title":"(.*?)".*?"ctime":"(.*?)"', resp)
        for title, ts in news_data[:5]:
            title = title.replace('\\', '').strip()
            if len(title) > 5:
                date = datetime.datetime.fromtimestamp(int(ts)).strftime('%Y-%m-%d') if ts.isdigit() else ''
                news_list.append({
                    'title': title,
                    'date': date,
                    'source': '同花顺',
                    'url': page_url,
                    'sentiment': analyze_sentiment(title)
                })
    except:
        pass
    return news_list


def fetch_news_for_stock(stock_name, stock_code, max_days=3):
    """
    获取个股近期新闻（依次尝试多个数据源）
    
    参数:
        stock_name: 股票名称（如"中国平安"）
        stock_code: 股票代码（如"601318"）
        max_days: 只返回最近N天的新闻
    
    返回:
        [{"title": "...", "date": "...", "source": "...", "sentiment": "利好/利空/中性"}, ...]
    """
    # 依次尝试多个数据源
    news = fetch_news_eastmoney(stock_name, stock_code)
    if not news:
        news = fetch_news_sina(stock_code)
    if not news:
        news = fetch_news_10jqka(stock_code)
    if not news:
        return []
    
    # 过滤有效新闻并按日期排序
    cutoff = datetime.date.today() - datetime.timedelta(days=max_days)
    valid = []
    seen = set()
    for n in news:
        key = n['title'][:40]
        if key in seen:
            continue
        seen.add(key)
        try:
            nd = datetime.datetime.strptime(n['date'], '%Y-%m-%d').date()
            if nd >= cutoff:
                valid.append(n)
        except:
            valid.append(n)
    
    return valid[:5]  # 最多5条


def has_positive_news(news_list):
    """判断是否有显著的利好消息"""
    positive = [n for n in news_list if n['sentiment'] == '利好']
    return len(positive) >= 1


def get_best_news_title(news_list):
    """获取最重要的利好消息标题（用于展示）"""
    for n in news_list:
        if n['sentiment'] == '利好':
            return n['title'][:40], n.get('url', '')
    if news_list:
        return news_list[0]['title'][:40], news_list[0].get('url', '')
    return '', ''


def fetch_market_overview():
    """
    获取隔夜市场概况（用于盘前早报）
    抓取美股三大指数行情
    """
    result = {}
    indices = {
        '道琼斯': 'djia',  # will use: qt.gtimg.cn/q=usDJI
        '纳斯达克': 'ixic',
        '标普500': 'spx',
    }
    try:
        url = 'https://qt.gtimg.cn/q=usDJI,usIXIC,usSPX'
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        resp = urllib.request.urlopen(req, timeout=5).read().decode('gbk', errors='replace')
        lines = resp.strip().split(';')
        for line in lines:
            if '~' not in line:
                continue
            parts = line.split('~')
            name_map = {'DJI': '道琼斯', 'IXIC': '纳斯达克', 'SPX': '标普500'}
            key = parts[2] if len(parts) > 2 else ''
            price = parts[3] if len(parts) > 3 else '0'
            change_pct = parts[32] if len(parts) > 32 else '0.00'
            
            for code, cname in name_map.items():
                if code in line:
                    try:
                        p = float(price)
                        ch = float(change_pct)
                        arrow = '📈' if ch > 0 else '📉'
                        result[cname] = f'{arrow} {cname} {p:.0f} ({ch:+.2f}%)'
                    except:
                        pass
    except:
        pass
    return result


def fetch_market_calendar(days=1):
    """
    获取今日财经日历（重要经济数据发布等）
    简化版：从公开日历抓取标题
    """
    events = []
    try:
        today = datetime.date.today().strftime('%Y-%m-%d')
        url = f'https://finance.eastmoney.com/a/czqyw.html'
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        resp = urllib.request.urlopen(req, timeout=8).read().decode('utf-8', errors='replace')
        titles = re.findall(r'<a[^>]*title="([^"]*财经[^"]*)"', resp)
        for t in titles[:3]:
            if len(t) > 5:
                events.append(t)
    except:
        pass
    return events


if __name__ == '__main__':
    # 测试
    import sys
    code = sys.argv[1] if len(sys.argv) > 1 else '601318'
    name = sys.argv[2] if len(sys.argv) > 2 else '中国平安'
    print(f"=== 测试新闻抓取: {name}({code}) ===")
    news = fetch_news_for_stock(name, code)
    if news:
        for n in news:
            print(f"  [{n['sentiment']}] {n['date']} {n['title'][:50]}")
    else:
        print("  无结果")
    
    print("\n=== 隔夜市场行情 ===")
    market = fetch_market_overview()
    for k, v in market.items():
        print(f"  {v}")
