"""Public implemented distributions, cached separately from user-reviewed overrides.

Never infer cash payments or payment dates from adjusted price ratios. When a
source omits the payment date, cash remains a disclosed dividend receivable.
"""
from datetime import date
from io import StringIO
from math import isfinite
from time import time

import pandas as pd
import requests

from .rules import ETF_RULES
from .distributions import attach_payment_dates

STOCK_URL = 'https://datacenter-web.eastmoney.com/api/data/v1/get'


def stamp(value):
    try:
        return date.fromisoformat(str(value)[:10]).isoformat()
    except (ValueError, TypeError):
        return None


def amount(value, default=0):
    if value in (None, '', '--', '-'):
        return default
    result = float(value)
    if not isfinite(result) or result < 0:
        raise ValueError('公司行动金额或送转比例无效')
    return result


def stock_actions(symbol, rows):
    actions = {}
    seen = set()
    for row in rows:
        if row.get('SECURITY_CODE') != symbol or row.get('ASSIGN_PROGRESS') != '实施分配':
            continue
        day = stamp(row.get('EX_DIVIDEND_DATE'))
        announced = stamp(row.get('NOTICE_DATE'))
        if not day or not announced or announced > day:
            continue
        key = (day, row.get('REPORT_DATE'), row.get('IMPL_PLAN_PROFILE'))
        if key in seen:
            continue
        seen.add(key)
        cash = amount(row.get('PRETAX_BONUS_RMB')) / 10
        bonus = amount(row.get('BONUS_IT_RATIO'), None)
        if bonus is None:
            bonus = amount(row.get('BONUS_RATIO')) + amount(row.get('IT_RATIO'))
        if not cash and not bonus:
            continue
        action = actions.setdefault(day, dict(ticker=symbol, kind='distribution',
            announced_at=announced, effective_date=day, pay_date=None,
            cash_per_share=0., share_multiplier=1., source='东方财富 · 已实施分红送配',
            source_url=f'https://data.eastmoney.com/yjfp/detail/{symbol}.html',
            payment_basis='公开表未提供到账日；计应收股利，未确认前不用于再投资',
            provenance='public_implemented_distribution'))
        action['cash_per_share'] += cash
        action['share_multiplier'] += bonus / 10
        action['announced_at'] = max(action['announced_at'], announced)
    return list(actions.values())


def fetch(symbol):
    if symbol in ETF_RULES:
        url = f'https://fundf10.eastmoney.com/fhsp_{symbol}.html'
        response = requests.get(url, timeout=(3, 10))
        response.raise_for_status()
        tables = pd.read_html(StringIO(response.text))
        result = []
        for table in tables:
            unit = 10 if '每10份分红' in table.columns else 1
            column = '每10份分红' if unit == 10 else '每份分红'
            if not {'除息日', column, '分红发放日'} <= set(table.columns):
                continue
            for row in table.to_dict('records'):
                day = stamp(row.get('除息日'))
                paid = stamp(row.get('分红发放日'))
                if not day:
                    continue
                text = str(row[column]).replace('每10份派现金', '').replace('每份派现金', '').replace('元', '').strip()
                result.append(dict(ticker=symbol,kind='distribution', effective_date=day,
                    announced_at=day, pay_date=paid if paid and paid>=day else None,
                    cash_per_share=amount(text)/unit,share_multiplier=1.,source='天天基金 · 分红记录',
                    source_url=url,provenance='public_implemented_distribution'))
        if not result and '暂无分红' not in response.text:
            raise ValueError('基金分红数据格式已变化')
        return result
    rows = []
    for page in range(1, 6):
        response = requests.get(STOCK_URL, params=dict(reportName='RPT_SHAREBONUS_DET',
            columns='ALL',filter=f'(SECURITY_CODE="{symbol}")',pageSize=500,pageNumber=page),timeout=(3,10))
        response.raise_for_status()
        body = response.json()
        if body.get('code') == 9201:
            return []
        result = body.get('result')
        if not result or not isinstance(result.get('data'), list):
            raise ValueError('公开分红源未返回有效数据')
        rows.extend(result['data'])
        if page >= int(result.get('pages', 1)):
            return stock_actions(symbol, rows)
    raise ValueError('公司行动分页超出上限')


def sync(store, symbol):
    try:
        cached = store.get('market_corporate_actions', symbol)
    except KeyError:
        cached = None
    if cached and time() - cached['fetched_at'] < 21600:
        return dict(status='cached', count=len(cached['actions']))
    try:
        actions = fetch(symbol)
    except (requests.RequestException, ValueError, KeyError, TypeError, ImportError):
        return dict(status='cached' if cached else 'unavailable', count=len(cached['actions']) if cached else 0,
                    warning=f'{symbol} 公司行动源暂不可用，已保留本地记录；尚未核实的除权事件仍会拦截')
    primary_dates = {a['effective_date'] for a in actions}
    if cached:
        actions += [a for a in cached['actions'] if a.get('source') == '新浪财经 · 已实施分红补充' and a['effective_date'] not in primary_dates]
    if symbol not in ETF_RULES:
        attach_payment_dates(store, symbol, actions)
    store.save('market_corporate_actions',dict(actions=actions,fetched_at=time()),symbol)
    return dict(status='synced', count=len(actions))


def records(store, symbols):
    merged = {}
    for symbol in symbols:
        try:
            rows = store.get('market_corporate_actions', symbol)['actions']
        except KeyError:
            rows = []
        for row in rows:
            merged[(symbol,row['kind'],row['effective_date'])] = row
    # Explicitly reviewed records take priority, including verified payment dates.
    for row in store.list('corporate_actions'):
        if row['ticker'] in symbols:
            merged[(row['ticker'],row['kind'],row['effective_date'])] = row
    return sorted(merged.values(), key=lambda a:(a['effective_date'],a['ticker']))


def adjustment_breaks(raw, adjusted):
    """Detect changes in affine adjustment, not changes in close-price ratios.

    Tencent dividend adjustments can include an additive offset. A constant
    affine transformation changes hfq/raw every day as the stock price moves.
    Check whether one day's OHLC transformation still fits the adjacent day.
    """
    previous = None
    result = []
    columns = ('open','high','low','close')
    for bar in raw:
        other = adjusted.get(bar['date'])
        if other is None:
            previous = None
            continue
        current = (bar, other)
        if previous:
            # Use the wider day's range to reduce rounding amplification.
            anchor, target = sorted((previous, current), key=lambda pair:pair[0]['high']-pair[0]['low'], reverse=True)
            span = anchor[0]['high']-anchor[0]['low']
            if span > 0:
                scale = (anchor[1]['high']-anchor[1]['low']) / span
                if scale > 0:
                    offset = anchor[1]['close']-scale*anchor[0]['close']
                    error = max(abs((target[1][k]-offset)/scale-target[0][k]) for k in columns)
                    # Includes both feeds' cent rounding and extrapolation error.
                    distance = max(abs(target[0][k]-anchor[0]['close']) for k in columns)
                    tolerance = .025 * (1 + 1/scale) * (1 + distance/span)
                    if error > tolerance:
                        result.append(dict(date=bar['date'], previous_date=previous[0]['date'], price_gap=error))
        previous = current
    return result


def supplement(store, symbol):
    """Fill dates missing from the primary source, without replacing reviewed data."""
    url = f'https://vip.stock.finance.sina.com.cn/corp/go.php/vISSUE_ShareBonus/stockid/{symbol}.phtml'
    try:
        response = requests.get(url, timeout=(3, 10))
        response.raise_for_status()
        response.encoding = 'gbk'
        rows = []
        for table in pd.read_html(StringIO(response.text)):
            if not isinstance(table.columns, pd.MultiIndex):
                continue
            table.columns = table.columns.get_level_values(-1)
            if not {'公告日期', '除权除息日', '派息(税前)(元)', '进度'} <= set(table.columns):
                continue
            for row in table.to_dict('records'):
                if row['进度'] != '实施':
                    continue
                day, announced = stamp(row['除权除息日']), stamp(row['公告日期'])
                if not day or not announced or announced > day:
                    continue
                rows.append(dict(ticker=symbol,kind='distribution',effective_date=day,
                    announced_at=announced,pay_date=None,
                    cash_per_share=amount(row['派息(税前)(元)'])/10,
                    share_multiplier=1+(amount(row.get('送股(股)'))+amount(row.get('转增(股)')))/10,
                    source='新浪财经 · 已实施分红补充',source_url=url,
                    provenance='public_implemented_distribution',
                    payment_basis='公开表未提供到账日；计应收股利，未确认前不用于再投资'))
        try:
            cached = store.get('market_corporate_actions',symbol)
        except KeyError:
            cached = dict(actions=[],fetched_at=0)
        known = {a['effective_date'] for a in records(store,[symbol])}
        additions = [a for a in rows if a['effective_date'] not in known]
        if additions:
            store.save('market_corporate_actions',{**cached,'actions':cached['actions']+additions},symbol)
        return len(additions)
    except (requests.RequestException, ValueError, KeyError, TypeError, ImportError):
        return 0
