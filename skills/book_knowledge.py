"""
Local finance book knowledge search.

This module provides a lightweight keyword/BM25-style retriever over
data/knowledge/books.jsonl. It has no model or GPU dependency.
"""

import json
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parent.parent
KNOWLEDGE_FILE = PROJECT_ROOT / "data" / "knowledge" / "books.jsonl"

STOPWORDS = {
    "the", "and", "for", "with", "from", "this", "that", "are", "was", "were",
    "一个", "一种", "我们", "你们", "他们", "以及", "但是", "因为", "所以",
}


def _tokenize(text: str) -> list[str]:
    """Tokenize mixed Chinese/English finance text for local retrieval."""
    text = text.lower()
    ascii_terms = re.findall(r"[a-z0-9_]{2,}", text)
    chinese = re.findall(r"[\u4e00-\u9fff]", text)

    terms = [term for term in ascii_terms if term not in STOPWORDS]
    terms.extend(chinese)
    terms.extend("".join(pair) for pair in zip(chinese, chinese[1:]))
    return terms


@lru_cache(maxsize=1)
def _load_index() -> dict[str, Any]:
    if not KNOWLEDGE_FILE.exists():
        return {
            "ok": False,
            "error": f"知识库不存在: {KNOWLEDGE_FILE}",
            "records": [],
            "doc_freq": {},
            "avg_len": 0.0,
        }

    records = []
    doc_freq: Counter[str] = Counter()
    total_len = 0

    with KNOWLEDGE_FILE.open("r", encoding="utf-8") as f:
        for line in f:
            if not line.strip():
                continue
            record = json.loads(line)
            tokens = _tokenize(record.get("text", ""))
            record["_tokens"] = tokens
            record["_tf"] = Counter(tokens)
            total_len += len(tokens)
            doc_freq.update(set(tokens))
            records.append(record)

    avg_len = total_len / len(records) if records else 0.0
    return {
        "ok": True,
        "error": None,
        "records": records,
        "doc_freq": dict(doc_freq),
        "avg_len": avg_len,
    }


def _snippet(text: str, query_terms: set[str], max_chars: int = 260) -> str:
    if len(text) <= max_chars:
        return text

    lowered = text.lower()
    hit_positions = []
    for term in query_terms:
        if len(term) < 2:
            continue
        pos = lowered.find(term.lower())
        if pos >= 0:
            hit_positions.append(pos)

    center = min(hit_positions) if hit_positions else 0
    start = max(0, center - max_chars // 3)
    end = min(len(text), start + max_chars)
    start = max(0, end - max_chars)

    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(text) else ""
    return prefix + text[start:end].strip() + suffix


def search_finance_books(query: str, top_k: int = 5) -> dict:
    """
    Search the local finance book knowledge base.

    Args:
        query: User question or topic, such as "趋势线突破" or "交易心理止损".
        top_k: Number of snippets to return, 1-8.
    """
    query = (query or "").strip()
    if not query:
        return {"success": False, "query": query, "results": [], "error": "query 不能为空"}

    try:
        top_k = max(1, min(int(top_k), 8))
    except Exception:
        top_k = 5

    index = _load_index()
    if not index["ok"]:
        return {"success": False, "query": query, "results": [], "error": index["error"]}

    records = index["records"]
    if not records:
        return {"success": False, "query": query, "results": [], "error": "知识库为空"}

    query_terms = _tokenize(query)
    if not query_terms:
        return {"success": False, "query": query, "results": [], "error": "query 没有可检索关键词"}

    query_counter = Counter(query_terms)
    doc_freq = index["doc_freq"]
    avg_len = index["avg_len"] or 1.0
    total_docs = len(records)
    k1 = 1.5
    b = 0.75

    scored = []
    phrase = query.lower()
    for record in records:
        tokens = record["_tokens"]
        tf = record["_tf"]
        doc_len = len(tokens) or 1
        score = 0.0

        for term, qf in query_counter.items():
            freq = tf.get(term, 0)
            if not freq:
                continue
            df = doc_freq.get(term, 0)
            idf = math.log(1 + (total_docs - df + 0.5) / (df + 0.5))
            denom = freq + k1 * (1 - b + b * doc_len / avg_len)
            score += idf * (freq * (k1 + 1) / denom) * min(qf, 3)

        text = record.get("text", "")
        if phrase and len(phrase) >= 2 and phrase in text.lower():
            score += 4.0

        if score > 0:
            scored.append((score, record))

    scored.sort(key=lambda item: item[0], reverse=True)
    results = []
    query_term_set = set(query_terms)
    for score, record in scored[:top_k]:
        results.append({
            "book": record.get("book", ""),
            "source_file": record.get("source_file", ""),
            "page": record.get("page"),
            "chunk": record.get("chunk"),
            "score": round(score, 4),
            "excerpt": _snippet(record.get("text", ""), query_term_set),
        })

    return {
        "success": True,
        "query": query,
        "results": results,
        "count": len(results),
        "error": None,
    }
