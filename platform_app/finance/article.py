"""Extract readable public articles while retaining their source snapshots."""
import re
from html.parser import HTMLParser
from datetime import datetime

from .evidence import SHANGHAI

VOID = {'area','base','br','col','embed','hr','img','input','link','meta','param','source','track','wbr'}
IGNORE = {'script','style','nav','footer','header','aside','noscript','template','svg','iframe','form'}


class ArticleParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.stack = []
        self.main = []
        self.paragraphs = []
        self.timestamp = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'meta':
            key = (attrs.get('property') or attrs.get('name') or '').lower()
            if key in ('article:published_time','pubdate','publishdate','datepublished'):
                self.timestamp = attrs.get('content')
        if tag not in VOID:
            marker = (attrs.get('id') or '').lower()
            self.stack.append((tag, tag in IGNORE or bool(re.search(r'(?:^|[-_])(recommend|advert|related|sidebar)(?:$|[-_])', marker)),
                               tag in ('article','main') or marker in ('artibody','article','article-content')))
            if tag in ('p','div','section','li','h1','h2','h3'):
                self.handle_data(' ')

    def handle_endtag(self, tag):
        if tag in ('p','div','section','li','h1','h2','h3'):
            self.handle_data(' ')
        for index in range(len(self.stack)-1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        if any(block for _,block,_ in self.stack):
            return
        if any(main for _,_,main in self.stack):
            self.main.append(data)
        if any(tag == 'p' for tag,_,_ in self.stack):
            self.paragraphs.append(data)


def parse_article(raw, structured=False):
    parser = ArticleParser()
    parser.feed(raw)
    candidates = [parser.main, parser.paragraphs]
    for values in candidates:
        text = re.sub(r'\s+', ' ', ''.join(values)).strip()
        if len(text) >= (8 if structured else 60) and text.count('\ufffd') <= 1 and len(re.findall(r'[\w\u4e00-\u9fff]', text)) >= (6 if structured else 30):
            return text[:30000], bool(values is parser.main and len(text) <= 30000), verified_date(parser.timestamp)
    return '', False, verified_date(parser.timestamp)


def verified_date(value):
    if not value:
        return None
    try:
        timestamp = datetime.fromisoformat(value.replace('Z','+00:00'))
    except ValueError:
        return None
    if len(value) == 10:
        return value
    return (timestamp if timestamp.tzinfo else timestamp.replace(tzinfo=SHANGHAI)).isoformat()
