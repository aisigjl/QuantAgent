"""Hybrid local finance-book retrieval.

The public ``search_finance_books`` API remains backward compatible while adding
BM25 + dense-vector rank fusion.  The default vectorizer is deterministic and
fully local, so the knowledge base is useful without a model download or an
embedding API.  If all ``EMBEDDING_*`` variables are configured, an
OpenAI-compatible embedding endpoint is used instead.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np

try:  # FAISS is the preferred index, but import failure must not break the app.
    import faiss  # type: ignore
except Exception:  # pragma: no cover - exercised only on unsupported platforms
    faiss = None


PROJECT_ROOT = Path(__file__).resolve().parent.parent
KNOWLEDGE_FILE = PROJECT_ROOT / "data" / "knowledge" / "books.jsonl"
CACHE_DIR = PROJECT_ROOT / "data" / "cache"
FAISS_INDEX_FILE = CACHE_DIR / "finance_books.faiss"
FAISS_META_FILE = CACHE_DIR / "finance_books.faiss.json"
LOCAL_VECTOR_DIM = 2048

STOPWORDS = {
    "the", "and", "for", "with", "from", "this", "that", "are", "was", "were",
    "一个", "一种", "我们", "你们", "他们", "以及", "但是", "因为", "所以",
}

RATE_QUERY_TERMS = (
    "美联储", "联储", "fed", "fomc", "加息", "降息", "利率", "interest rate",
)
RATE_QUERY_EXPANSION = "利率 贴现率 债券收益率 资金成本 股票估值 股债关系 货币政策"

_VECTOR_CACHE: dict[str, Any] = {}


def _tokenize(text: str) -> list[str]:
    """Tokenize mixed Chinese/English finance text for BM25 retrieval."""
    text = (text or "").lower()
    ascii_terms = re.findall(r"[a-z0-9_]{2,}", text)
    chinese = re.findall(r"[\u4e00-\u9fff]", text)

    terms = [term for term in ascii_terms if term not in STOPWORDS]
    terms.extend(chinese)
    terms.extend("".join(pair) for pair in zip(chinese, chinese[1:]))
    return terms


def _expand_query(query: str) -> str:
    lowered = query.lower()
    if any(term in lowered for term in RATE_QUERY_TERMS):
        return f"{query} {RATE_QUERY_EXPANSION}"
    return query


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

    records: list[dict[str, Any]] = []
    doc_freq: Counter[str] = Counter()
    total_len = 0

    with KNOWLEDGE_FILE.open("r", encoding="utf-8") as file_obj:
        for row_id, line in enumerate(file_obj):
            if not line.strip():
                continue
            record = json.loads(line)
            tokens = _tokenize(record.get("text", ""))
            record["_row_id"] = row_id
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


def clear_knowledge_cache() -> None:
    """Clear in-process caches; useful after rebuilding the JSONL knowledge base."""
    _load_index.cache_clear()
    _VECTOR_CACHE.clear()


def _source_fingerprint() -> str:
    if not KNOWLEDGE_FILE.exists():
        return "missing"
    digest = hashlib.sha256()
    with KNOWLEDGE_FILE.open("rb") as file_obj:
        for chunk in iter(lambda: file_obj.read(1024 * 1024), b""):
            digest.update(chunk)
    stat = KNOWLEDGE_FILE.stat()
    return f"{stat.st_size}:{stat.st_mtime_ns}:{digest.hexdigest()}"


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
    return (
        ("..." if start > 0 else "")
        + text[start:end].strip()
        + ("..." if end < len(text) else "")
    )


def _bm25_rank(query: str, index: dict[str, Any], limit: int) -> list[tuple[int, float]]:
    records = index["records"]
    query_terms = _tokenize(query)
    if not query_terms:
        return []

    query_counter = Counter(query_terms)
    doc_freq = index["doc_freq"]
    avg_len = index["avg_len"] or 1.0
    total_docs = len(records)
    k1 = 1.5
    b = 0.75
    phrase = query.lower()
    scored: list[tuple[int, float]] = []

    for row_index, record in enumerate(records):
        tokens = record["_tokens"]
        tf = record["_tf"]
        doc_len = len(tokens) or 1
        score = 0.0
        for term, query_frequency in query_counter.items():
            frequency = tf.get(term, 0)
            if not frequency:
                continue
            frequency_docs = doc_freq.get(term, 0)
            inverse_doc_frequency = math.log(
                1 + (total_docs - frequency_docs + 0.5) / (frequency_docs + 0.5)
            )
            denominator = frequency + k1 * (1 - b + b * doc_len / avg_len)
            score += (
                inverse_doc_frequency
                * (frequency * (k1 + 1) / denominator)
                * min(query_frequency, 3)
            )

        text = record.get("text", "")
        if phrase and len(phrase) >= 2 and phrase in text.lower():
            score += 4.0
        if score > 0:
            scored.append((row_index, float(score)))

    scored.sort(key=lambda item: item[1], reverse=True)
    return scored[:limit]


def _local_features(text: str) -> list[tuple[str, float]]:
    normalized = re.sub(r"\s+", "", (text or "").lower())
    chinese_runs = re.findall(r"[\u4e00-\u9fff]+", normalized)
    features: list[tuple[str, float]] = []
    weights = {1: 0.45, 2: 1.0, 3: 1.2}
    for run in chinese_runs:
        for size, weight in weights.items():
            for index in range(max(0, len(run) - size + 1)):
                features.append((run[index:index + size], weight))
    for term in re.findall(r"[a-z0-9_]{2,}", normalized):
        if term not in STOPWORDS:
            features.append((term, 1.1))
    return features


def _local_embedding(text: str, dimension: int = LOCAL_VECTOR_DIM) -> np.ndarray:
    vector = np.zeros(dimension, dtype="float32")
    for feature, weight in _local_features(text):
        digest = hashlib.blake2b(feature.encode("utf-8"), digest_size=8).digest()
        slot = int.from_bytes(digest[:4], "little") % dimension
        sign = 1.0 if digest[4] & 1 else -1.0
        vector[slot] += sign * weight
    norm = float(np.linalg.norm(vector))
    if norm > 0:
        vector /= norm
    return vector


def _remote_config() -> tuple[str, str, str] | None:
    base_url = os.getenv("EMBEDDING_BASE_URL", "").strip()
    api_key = os.getenv("EMBEDDING_API_KEY", "").strip()
    model = os.getenv("EMBEDDING_MODEL", "").strip()
    if base_url and api_key and model:
        return base_url, api_key, model
    return None


def _backend_signature(force_local: bool = False) -> str:
    config = None if force_local else _remote_config()
    if not config:
        return f"local-hash-v1:{LOCAL_VECTOR_DIM}"
    base_url, _api_key, model = config
    return f"remote:{base_url.rstrip('/')}:{model}"


def _remote_embeddings(texts: list[str]) -> np.ndarray:
    config = _remote_config()
    if not config:
        raise RuntimeError("远程 Embedding 配置不完整")
    from openai import OpenAI

    base_url, api_key, model = config
    client = OpenAI(base_url=base_url, api_key=api_key, timeout=60.0)
    rows: list[list[float]] = []
    for start in range(0, len(texts), 64):
        response = client.embeddings.create(model=model, input=texts[start:start + 64])
        rows.extend(item.embedding for item in response.data)
    matrix = np.asarray(rows, dtype="float32")
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    matrix /= np.where(norms == 0, 1.0, norms)
    return matrix


def _embed_texts(texts: list[str], backend: str) -> np.ndarray:
    if backend.startswith("remote:"):
        return _remote_embeddings(texts)
    return np.vstack([_local_embedding(text) for text in texts]).astype("float32")


def _load_cached_faiss(metadata: dict[str, Any]) -> Any | None:
    if faiss is None or not FAISS_INDEX_FILE.exists() or not FAISS_META_FILE.exists():
        return None
    try:
        disk_metadata = json.loads(FAISS_META_FILE.read_text(encoding="utf-8"))
        expected = {
            "fingerprint": metadata["fingerprint"],
            "embedding_backend": metadata["embedding_backend"],
            "count": metadata["count"],
        }
        if any(disk_metadata.get(key) != value for key, value in expected.items()):
            return None
        return faiss.read_index(str(FAISS_INDEX_FILE))
    except Exception:
        return None


def _vector_index(records: list[dict[str, Any]], force_local: bool = False) -> dict[str, Any]:
    fingerprint = _source_fingerprint()
    backend = _backend_signature(force_local=force_local)
    cache_key = f"{fingerprint}|{backend}|{len(records)}"
    if _VECTOR_CACHE.get("cache_key") == cache_key:
        return _VECTOR_CACHE

    metadata = {
        "fingerprint": fingerprint,
        "embedding_backend": backend,
        "count": len(records),
    }
    cached_index = _load_cached_faiss(metadata)
    if cached_index is not None:
        result = {
            "cache_key": cache_key,
            "backend": backend,
            "engine": "faiss",
            "index": cached_index,
            "matrix": None,
        }
        _VECTOR_CACHE.clear()
        _VECTOR_CACHE.update(result)
        return result

    texts = [record.get("text", "") for record in records]
    matrix = _embed_texts(texts, backend)
    if faiss is not None:
        vector_index = faiss.IndexFlatIP(int(matrix.shape[1]))
        vector_index.add(matrix)
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        faiss.write_index(vector_index, str(FAISS_INDEX_FILE))
        FAISS_META_FILE.write_text(
            json.dumps({**metadata, "dimension": int(matrix.shape[1])}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        engine = "faiss"
    else:
        vector_index = None
        engine = "numpy-fallback"

    result = {
        "cache_key": cache_key,
        "backend": backend,
        "engine": engine,
        "index": vector_index,
        "matrix": None if vector_index is not None else matrix,
    }
    _VECTOR_CACHE.clear()
    _VECTOR_CACHE.update(result)
    return result


def _vector_rank(
    query: str,
    records: list[dict[str, Any]],
    limit: int,
) -> tuple[list[tuple[int, float]], str]:
    try:
        vector_state = _vector_index(records)
        query_vector = _embed_texts([query], vector_state["backend"])[0]
    except Exception:
        # A configured remote endpoint may not implement embeddings. Rebuild and
        # continue locally instead of breaking all RAG calls.
        vector_state = _vector_index(records, force_local=True)
        query_vector = _local_embedding(query)

    if vector_state["engine"] == "faiss":
        scores, indices = vector_state["index"].search(
            query_vector.reshape(1, -1).astype("float32"), min(limit, len(records))
        )
        ranked = [
            (int(row_index), float(score))
            for row_index, score in zip(indices[0], scores[0])
            if row_index >= 0
        ]
    else:
        scores = vector_state["matrix"] @ query_vector
        indices = np.argsort(scores)[::-1][:limit]
        ranked = [(int(row_index), float(scores[row_index])) for row_index in indices]

    backend_label = f"{vector_state['engine']}:{vector_state['backend']}"
    return ranked, backend_label


def _format_result(
    record: dict[str, Any],
    query_terms: set[str],
    *,
    bm25_score: float | None,
    vector_score: float | None,
    fused_score: float,
    retrieval_mode: str,
) -> dict[str, Any]:
    return {
        "book": record.get("book", ""),
        "source_file": record.get("source_file", ""),
        "page": record.get("page"),
        "chunk": record.get("chunk"),
        "score": round(fused_score, 6),
        "bm25_score": round(bm25_score, 6) if bm25_score is not None else None,
        "vector_score": round(vector_score, 6) if vector_score is not None else None,
        "fused_score": round(fused_score, 6),
        "retrieval_mode": retrieval_mode,
        "excerpt": _snippet(record.get("text", ""), query_terms),
    }


def search_finance_books(query: str, top_k: int = 5, mode: str = "hybrid") -> dict:
    """Search the finance-book knowledge base using BM25, vectors, or both.

    Args:
        query: User question or topic, such as ``美联储加息对股票的影响``.
        top_k: Number of snippets to return, 1-8.
        mode: ``hybrid`` (default), ``bm25``, or ``vector``.
    """
    query = (query or "").strip()
    if not query:
        return {"success": False, "query": query, "results": [], "error": "query 不能为空"}

    try:
        top_k = max(1, min(int(top_k), 8))
    except Exception:
        top_k = 5
    mode = str(mode or "hybrid").lower().strip()
    if mode not in {"hybrid", "bm25", "vector"}:
        return {
            "success": False,
            "query": query,
            "results": [],
            "error": "mode 必须是 hybrid、bm25 或 vector",
        }

    index = _load_index()
    if not index["ok"]:
        return {"success": False, "query": query, "results": [], "error": index["error"]}
    records = index["records"]
    if not records:
        return {"success": False, "query": query, "results": [], "error": "知识库为空"}

    expanded_query = _expand_query(query)
    query_terms = set(_tokenize(expanded_query))
    if not query_terms:
        return {"success": False, "query": query, "results": [], "error": "query 没有可检索关键词"}

    candidate_count = min(len(records), max(20, top_k * 4))
    bm25_ranked = _bm25_rank(expanded_query, index, candidate_count) if mode != "vector" else []
    vector_backend = None
    vector_ranked: list[tuple[int, float]] = []
    if mode != "bm25":
        vector_ranked, vector_backend = _vector_rank(expanded_query, records, candidate_count)

    bm25_scores = dict(bm25_ranked)
    vector_scores = dict(vector_ranked)
    fused: Counter[int] = Counter()
    if mode == "bm25":
        for rank, (row_index, _score) in enumerate(bm25_ranked, 1):
            fused[row_index] += 1.0 / (60 + rank)
    elif mode == "vector":
        for rank, (row_index, _score) in enumerate(vector_ranked, 1):
            fused[row_index] += 1.0 / (60 + rank)
    else:
        for rank, (row_index, _score) in enumerate(bm25_ranked, 1):
            fused[row_index] += 1.0 / (60 + rank)
        for rank, (row_index, _score) in enumerate(vector_ranked, 1):
            fused[row_index] += 1.0 / (60 + rank)

    ranked_rows = sorted(fused.items(), key=lambda item: item[1], reverse=True)[:top_k]
    results = [
        _format_result(
            records[row_index],
            query_terms,
            bm25_score=bm25_scores.get(row_index),
            vector_score=vector_scores.get(row_index),
            fused_score=fused_score,
            retrieval_mode=mode,
        )
        for row_index, fused_score in ranked_rows
    ]

    return {
        "success": True,
        "query": query,
        "expanded_query": expanded_query,
        "retrieval_mode": mode,
        "vector_backend": vector_backend,
        "results": results,
        "count": len(results),
        "error": None,
    }
