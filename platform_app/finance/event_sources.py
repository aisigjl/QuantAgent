"""Public document fetcher and news adapters."""
from datetime import datetime
from email.utils import parsedate_to_datetime
import ipaddress
import json
import re
import socket
import subprocess
import sys
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree
import urllib3
import requests
from bs4 import BeautifulSoup
from fastapi import HTTPException
from .article import parse_article, verified_date


def public_host(url):
    try:
        p = urlsplit(url)
        if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password or p.port == 0:
            raise ValueError()
        host = p.hostname.encode("idna").decode()
        if host.rstrip(".").lower() == "localhost":
            raise ValueError()
        try:
            ips = [ipaddress.ip_address(host)]
        except ValueError:
            ips = [ipaddress.ip_address(r[4][0]) for r in socket.getaddrinfo(host, p.port or 443, type=socket.SOCK_STREAM)]
        if not ips or any(not ip.is_global or ip.is_multicast for ip in ips):
            raise ValueError()
        return p, host, str(ips[0])
    except (ValueError, UnicodeError):
        raise HTTPException(400, "仅支持公网 HTTP/HTTPS 文章链接，请检查地址") from None


def fetch_article(url):
    for _ in range(5):
        p, host, addr = public_host(url)
        # Pin the validated address on each hop while keeping TLS hostname verification.
        pool = (urllib3.HTTPSConnectionPool(addr, p.port or 443, server_hostname=host, assert_hostname=host)
                if p.scheme == "https" else urllib3.HTTPConnectionPool(addr, p.port or 80))
        try:
            from requests.utils import requote_uri
            path = requote_uri((p.path or "/") + ("?" + p.query if p.query else ""))
            r = pool.urlopen("GET", path, headers={"Host":p.netloc,"User-Agent":"Mozilla/5.0","Accept-Encoding":"identity"},
                             retries=False, redirect=False, preload_content=False, timeout=8)
            try:
                if r.status in (301,302,303,307,308) and r.headers.get("Location"):
                    url = urljoin(url,r.headers["Location"])
                    continue
                if r.status != 200:
                    raise OSError("文章来源暂不可用")
                raw = r.read(2_000_001,decode_content=False)
                if len(raw)>2_000_000:
                    raise OSError("文章超过大小上限")
                soup = BeautifulSoup(raw, "html.parser")
                body, _, stamp = parse_article(str(soup), structured=True)
                if not body:
                    raise OSError("正文不可解析")
                title = soup.title.get_text(strip=True) if soup.title else body[:60]
                if not precise(stamp):
                    published = soup.select_one('meta[name="firstpublishedtime" i]')
                    if published:
                        stamp = re.sub(r"^(\d{4}-\d\d-\d\d)-",r"\1 ",published.get("content",""))
                if not precise(stamp):
                    for script in soup.select('script[type="application/ld+json"]'):
                        m = re.search(r'"datePublished"\s*:\s*"([^"]+)"',script.get_text())
                        if m and precise(m[1]):
                            stamp = m[1]
                            break
                if not precise(stamp):
                    m = re.search(r"(?:发布时间|发布于|发布日期)\s*[：:]?\s*(\d{4}-\d\d-\d\d[ T]\d\d:\d\d(?::\d\d)?)", soup.get_text(" ",strip=True))
                    stamp = m[1] if m else None
                return dict(title=title,url=url,source=host,snippet=body,published_at=precise(stamp))
            finally:
                r.close()
        finally:
            pool.close()
    raise OSError("跳转次数超过上限")


def precise(value):
    if not isinstance(value,str) or not re.search(r"[ T]\d{2}:\d{2}",value):
        return None
    return verified_date(value)


def search_public(query):
    try:
        result = subprocess.run([sys.executable,"-m",__name__,query],capture_output=True,timeout=8,check=True)
        rows = json.loads(result.stdout)
        if rows:
            return rows
    except (OSError, ValueError, subprocess.SubprocessError):
        pass
    try:
        topic = "cmsArticleWebOld"
        criteria = dict(keyword=query, type=[topic], client="web", clientType="web", clientVersion="curr",
                        param={topic:dict(searchScope="default",sort="default",pageIndex=1,pageSize=20,preTag="",postTag="")})
        response = requests.get("https://search-api-web.eastmoney.com/search/jsonp",
                                params={"cb":"search","param":json.dumps(criteria,ensure_ascii=False)},
                                headers={"Referer":"https://so.eastmoney.com/","User-Agent":"Mozilla/5.0"}, timeout=8)
        response.raise_for_status()
        articles = json.loads(response.text.split("(",1)[1].rsplit(")",1)[0])["result"][topic]
        rows = [dict(title=BeautifulSoup(r["title"],"html.parser").get_text(),url="https://finance.eastmoney.com/a/"+str(r["code"])+".html",
                     source=r.get("mediaName") or "东方财富",snippet=BeautifulSoup(r.get("content") or r["title"],"html.parser").get_text(),
                     published_at=r.get("date")) for r in articles]
        if rows:
            return rows
    except (requests.RequestException, KeyError, IndexError, ValueError):
        pass
    r = requests.get("https://news.google.com/rss/search", params={"q":query,"hl":"zh-CN","gl":"CN","ceid":"CN:zh-Hans"},
                     timeout=8)
    r.raise_for_status()
    rows = []
    for item in ElementTree.fromstring(r.content).findall(".//item")[:40]:
        title = item.findtext("title") or ""
        stamp = item.findtext("pubDate")
        rows.append(dict(title=title,source=item.findtext("source") or "Google 新闻",
                         url=item.findtext("link"),snippet=title,published_at=parsedate_to_datetime(stamp).isoformat() if stamp else None))
    return rows

if __name__ == "__main__":
    from akshare.stock.research.stock_news_stock import stock_news_em
    frame = stock_news_em(sys.argv[1])
    print(json.dumps([dict(title=r["新闻标题"],snippet=r["新闻内容"],source=r["文章来源"] or "东方财富",
                           published_at=r["发布时间"],url=r["新闻链接"]) for r in frame.to_dict("records")], default=str))
