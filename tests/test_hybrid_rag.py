from skills.book_knowledge import search_finance_books


def test_hybrid_rag_uses_supported_vector_backend_and_finds_interest_rate_theory():
    payload = search_finance_books("美联储加息对股票市场有什么影响", top_k=5, mode="hybrid")

    assert payload["success"] is True
    # FAISS is preferred when installed; the deterministic NumPy backend is an
    # intentional offline fallback and must not make retrieval fail.
    assert payload["vector_backend"].startswith(("faiss:", "numpy-fallback:"))
    assert payload["retrieval_mode"] == "hybrid"
    assert payload["results"]
    assert all("bm25_score" in item and "vector_score" in item for item in payload["results"])
    assert any(
        item.get("book", "").startswith("金融市场技术分析")
        and any(term in item.get("excerpt", "") for term in ("利率", "债券", "收益率"))
        for item in payload["results"]
    )


def test_original_book_search_call_remains_compatible():
    payload = search_finance_books("趋势线突破", top_k=3)
    assert payload["success"] is True
    assert len(payload["results"]) <= 3
    assert all("book" in item and "page" in item and "excerpt" in item for item in payload["results"])


def test_invalid_retrieval_mode_returns_readable_error():
    payload = search_finance_books("利率", mode="unknown")
    assert payload["success"] is False
    assert "mode" in payload["error"]
