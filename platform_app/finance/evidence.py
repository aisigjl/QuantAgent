"""Public market/news acquisition with immutable raw snapshots and explicit quality."""
import hashlib
import json
import re
from datetime import datetime, timedelta
from urllib.parse import urlsplit, urlunsplit
from zoneinfo import ZoneInfo

import httpx

from ..store import now
from .rules import instrument, validate_quote

SHANGHAI = ZoneInfo('Asia/Shanghai')


def expected_market_date(at=None, store=None):
    if store is not None:
        from .quality import latest_calendar, market_date, REFERENCE_DATA
        frozen=REFERENCE_DATA.get()
        return market_date(frozen.get("calendar") if frozen is not None else latest_calendar(store), at)
    local = at or datetime.now(SHANGHAI)
    # Conservative daily-close policy: no actionable intraday estimates.
    day = local.date() if local.hour >= 16 else local.date() - timedelta(days=1)
    while day.weekday() >= 5:
        day -= timedelta(days=1)
    return day.isoformat()


def save_evidence(store, kind, source, url, raw, normalized, quality, market_date=None, published_at=None, errors=None):
    serialized = json.dumps(raw, ensure_ascii=False, sort_keys=True)
    return store.save('evidence', {'kind': kind, 'source': source, 'url': url, 'raw': raw,
        'normalized': normalized, 'quality': quality, 'market_date': market_date, 'published_at': published_at,
        'fetched_at': now(), 'content_hash': hashlib.sha256(serialized.encode()).hexdigest(),
        'errors': errors or [], 'normalizer_version': 'finance-evidence-v1'})


def request(url, **kwargs):
    with httpx.Client(timeout=12, follow_redirects=False) as client:
        response = client.get(url, **kwargs)
    response.raise_for_status()
    if len(response.content) > 5_000_000:
        raise ValueError('来源响应超过读取上限')
    return response


def market_code(ticker):
    if not re.fullmatch(r'\d{6}', ticker):
        raise ValueError('标的代码需要六位数字')
    return ('sh' if ticker.startswith(('5', '6')) else 'sz') + ticker


def parse_tencent_quote(text, ticker):
    match = re.search(r'v_' + market_code(ticker) + r'="([^"]*)"', text)
    if not match:
        raise ValueError('行情响应缺少目标标的')
    fields = match.group(1).split('~')
    if len(fields) < 49 or fields[2] != ticker:
        raise ValueError('行情字段或标的代码不完整')
    timestamp = datetime.strptime(fields[30], '%Y%m%d%H%M%S').replace(tzinfo=SHANGHAI)
    quote = {'ticker': ticker, 'name': fields[1], 'price': float(fields[3]), 'prev_close': float(fields[4]),
        'volume': float(fields[6]), 'market_date': timestamp.date().isoformat(), 'market_time': timestamp.isoformat(),
        'limit_up': float(fields[47]), 'limit_down': float(fields[48]), 'suspended': float(fields[6]) <= 0,
        'quality': 'verified'}
    rule = instrument(ticker, quote['name'])
    # No-limit IPO days and special statuses cannot silently inherit ordinary rules.
    expected_ratio = rule['limit_pct'] / 100
    if abs(quote['limit_up'] / quote['prev_close'] - (1 + expected_ratio)) > .015 or abs(quote['limit_down'] / quote['prev_close'] - (1 - expected_ratio)) > .015:
        raise ValueError('涨跌停幅度与已适配普通品种规则不一致')
    validate_quote({**quote, 'evidence_id': 'pending'})
    return quote


def collect_quotes(store, tickers):
    if not isinstance(tickers, list) or not 1 <= len(tickers) <= 100:
        raise ValueError('每次行情查询需要 1—100 个标的')
    tickers = list(dict.fromkeys(tickers))
    codes = [market_code(t) for t in tickers]
    try:
        expected = expected_market_date(store=store)
    except ValueError as exc:
        return {'quotes':{}, 'evidence_ids':[], 'errors':[str(exc)], 'expected_market_date':None}
    url = 'https://qt.gtimg.cn/q=' + ','.join(codes)
    try:
        response = request(url)
        raw = response.content.decode('gb18030')
    except (httpx.HTTPError, UnicodeError, ValueError):
        evidence = save_evidence(store, 'quotes', '腾讯公开行情', url, None, {}, 'unavailable', errors=['公开行情请求失败'])
        return {'quotes': {}, 'evidence_ids': [evidence['id']], 'errors': ['公开行情请求失败'], 'expected_market_date': expected}
    quotes, errors = {}, []
    for ticker in tickers:
        try:
            quote = parse_tencent_quote(raw, ticker)
            if quote['market_date'] != expected:
                quote['quality'] = 'stale'
                errors.append(ticker + ' 行情不是预期盘后交易日')
            quotes[ticker] = quote
        except (ValueError, IndexError, KeyError) as exc:
            errors.append(ticker + ': ' + str(exc))
    evidence = save_evidence(store, 'quotes', '腾讯公开行情', url, raw, quotes,
        'verified' if len(quotes) == len(tickers) and not errors else 'incomplete', market_date=expected, errors=errors)
    for quote in quotes.values():
        quote['evidence_id'] = evidence['id']
    return {'quotes': quotes, 'evidence_ids': [evidence['id']], 'errors': errors, 'expected_market_date': expected}


def get_quotes(store, evidence_ids):
    quotes = {}
    for evidence_id in evidence_ids:
        evidence = store.get('evidence', evidence_id)
        if evidence['kind'] != 'quotes':
            raise ValueError('风险计算需要行情证据')
        for ticker, quote in evidence['normalized'].items():
            if ticker in quotes and quotes[ticker]['price'] != quote['price']:
                raise ValueError('多个行情证据价格冲突，请重新采集')
            quotes[ticker] = {**quote, 'evidence_id': evidence['id']}
    return quotes


def validate_bars(bars):
    if not isinstance(bars, list) or len(bars) < 2:
        raise ValueError('历史行情不足')
    previous = ''
    for bar in bars:
        if not isinstance(bar, dict) or not {'date', 'open', 'close', 'high', 'low', 'volume'} <= bar.keys():
            raise ValueError('历史行情缺少日期或 OHLCV 字段')
        if not isinstance(bar['date'], str):
            raise ValueError('历史行情日期应采用 YYYY-MM-DD 格式')
        stamp = datetime.strptime(bar['date'], '%Y-%m-%d').date().isoformat()
        if stamp <= previous:
            raise ValueError('行情日期必须唯一并升序')
        previous = stamp
        for key in ('open', 'close', 'high', 'low', 'volume'):
            value = bar[key]
            if type(value) not in (int, float) or not __import__('math').isfinite(value) or value < 0 or (key != 'volume' and value == 0):
                raise ValueError('历史行情价格或成交量非法')
        if bar['low'] > min(bar['open'], bar['close']) or bar['high'] < max(bar['open'], bar['close']):
            raise ValueError('历史行情 OHLC 不一致')
    return bars


def collect_history(store, ticker, start, end):
    instrument(ticker)
    first, last = datetime.strptime(start, '%Y-%m-%d').date(), datetime.strptime(end, '%Y-%m-%d').date()
    if first >= last or (last-first).days > 730 or last > datetime.now(SHANGHAI).date():
        raise ValueError('历史区间需为过去不超过两年的有效区间')
    code = market_code(ticker)
    url = 'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get'
    raw = None
    try:
        response = request(url, params={'param': f'{code},day,{start},{end},640,'})
        raw = response.json()
        data = raw['data'][code]
        # Only the unadjusted `day` series is accepted for execution prices.
        rows = data['day']
        bars = [{'date': r[0], 'open': float(r[1]), 'close': float(r[2]), 'high': float(r[3]),
                 'low': float(r[4]), 'volume': float(r[5])} for r in rows if start <= r[0] <= end]
        validate_bars(bars)
        from .quality import REFERENCE_DATA
        frozen=REFERENCE_DATA.get()
        action_records=frozen['corporate_actions'] if frozen is not None else store.list('corporate_actions')
        normalized = {'corporate_actions':[a for a in action_records if a['ticker']==ticker], 'action_coverage':'imported_records_only', 'ticker': ticker, 'bars': bars, 'adjustment': 'none', 'requested_start': start, 'requested_end': end}
        evidence = save_evidence(store, 'history', '腾讯公开日线', str(response.url), raw, normalized, 'verified', market_date=bars[-1]['date'])
        return {'evidence_id': evidence['id'], **normalized, 'quality': 'verified'}
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
        evidence = save_evidence(store, 'history', '腾讯公开日线', url, raw, {'ticker': ticker}, 'unavailable', errors=['历史行情缺失或格式校验失败'])
        return {'evidence_id': evidence['id'], 'quality': 'unavailable', 'ticker': ticker, 'bars': []}


def collect_news(store, query, tickers=()):
    from skills.web_sources import search_financial_web, _fetch_text, _validate_allowed_url
    from .article import parse_article, verified_date
    discovery = search_financial_web(query, sources=['cls', 'sina'], top_k=6)
    articles, seen = [], set()
    errors = list(discovery.get('errors', []))
    for hit in discovery.get('results', [])[:6]:
        try:
            url = _validate_allowed_url(hit['url'])
            parts = urlsplit(url)
            canonical = urlunsplit((parts.scheme, parts.netloc, parts.path, parts.query, ''))
            if canonical in seen:
                continue
            seen.add(canonical)
            raw = _fetch_text(url, timeout=8)
            # Keep original material, not a model-created summary masquerading as a source.
            excerpt, text_complete, published = parse_article(raw)
            title = hit.get('title', '')
            structured = re.search(r'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', raw, re.S)
            if structured and parts.netloc in ('cls.cn', 'www.cls.cn'):
                try:
                    article = json.loads(structured.group(1))['props']['pageProps']['articleDetail']
                    excerpt, text_complete, _ = parse_article('<article>'+article['content']+'</article>', structured=True)
                    title = article['title']
                    published = datetime.fromtimestamp(article['ctime'], SHANGHAI).isoformat()
                except (ValueError, TypeError, KeyError, OverflowError):
                    pass
            if not excerpt.strip():
                save_evidence(store, 'news', hit.get('source', parts.netloc), canonical, raw,
                              {'title':title,'text':'','text_complete':False}, 'parse_failed', published_at=published)
                errors.append('一条资料无法可靠提取正文，已保留原始快照')
                continue
            normalized = {'title': title, 'text': excerpt, 'text_complete':text_complete, 'tickers': [t for t in tickers if t in excerpt]}
            stamp = re.search(r'(?:publishdate|pubdate|article:published_time)["\s][^>]*?content=["\']([^"\']+)', raw, re.I)
            published = published or verified_date(stamp.group(1) if stamp else None)
            evidence = save_evidence(store, 'news', hit.get('source', parts.netloc), canonical, raw, normalized, 'collected', published_at=published)
            articles.append({'evidence_id': evidence['id'], 'title': title,
                             'excerpt': excerpt[:2500], 'url': canonical, 'published_at': published, 'tickers': normalized['tickers']})
        except Exception:
            errors.append('一条公开资料获取失败，未用于报告')
    return {'articles': articles, 'errors': errors, 'query': query, 'fetched_at': now(),
            'limitations': ['缺少发布时间的资料不能被认定为今日新事件。', '采集仅保存来源，事实摘录与归并由下一阶段处理。']}
