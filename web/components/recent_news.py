"""Read-only, independently refreshed view of the homepage HIGH news archive."""
from html import escape

import gradio as gr

from event_trigger.archive import NewsArchive
from event_trigger.news import CHINA_TZ, publication_time


def load_recent_news():
    rows, damaged = NewsArchive().recent()
    note = "近五日 · 按发布时间排序 · 北京时间"
    if damaged:
        note += " · 部分记录暂时无法读取"
    body = [f'<p class="recent-news-note">{note}</p>']
    if not rows:
        body.append('<div class="recent-news-empty">近五日暂无已收录的重要新闻。'
                    '可在首页检查新快讯，后续重要新闻会同步显示在这里。</div>')
        return "".join(body)
    body.append(f'<p class="recent-news-note">共 {len(rows)} 条重要新闻 · 点击标题查看原文</p>')
    body.append('<div class="recent-news-scroll" tabindex="0" role="region" aria-label="近五日重要新闻">')
    last_day = None
    for item in rows:
        local = publication_time(item["published_at"]).astimezone(CHINA_TZ)
        day = local.strftime("%Y-%m-%d")
        if day != last_day:
            body.append(f'<h4 class="recent-news-date">{day}</h4>')
            last_day = day
        body.append(
            '<article class="recent-news-item">'
            f'<time datetime="{escape(item["published_at"], quote=True)}">{local:%H:%M}</time>'
            '<div>'
            f'<a href="{escape(item["url"], quote=True)}" target="_blank" rel="noopener noreferrer">'
            f'{escape(item["title"])}</a>'
            f'<span class="recent-news-source">{escape(item["source"])}</span>'
            '</div></article>'
        )
    body.append('</div>')
    return "".join(body)


def refresh_recent_news(previous):
    rendered = load_recent_news()
    return (gr.skip() if rendered == previous else rendered), rendered


def finance_sites():
    sites = (
        ("财联社", "实时快讯", "https://www.cls.cn/telegraph"),
        ("新浪财经", "行情与资讯", "https://finance.sina.com.cn/"),
        ("Wind", "金融数据与研究", "https://www.wind.com.cn/"),
        ("Quantpedia", "量化策略研究 · 英文", "https://quantpedia.com/"),
    )
    return '<nav class="finance-sites" aria-label="常用财经网站">' + "".join(
        f'<a href="{url}" target="_blank" rel="noopener noreferrer">'
        f'<span>{title}</span><small>{description}</small></a>'
        for title, description, url in sites
    ) + '</nav>'
