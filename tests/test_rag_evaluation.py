from evaluation.rag_eval import evaluate_mode, load_rag_cases, write_reports


def test_rag_case_schema_loads_default_dataset():
    cases = load_rag_cases("evaluation/cases/rag_cases.json")
    assert len(cases) == 5
    assert all(case["relevant_pages"] for case in cases)


def test_rag_scoring_uses_book_and_page_labels(tmp_path):
    cases = [{
        "id": "one",
        "query": "query",
        "book_contains": "Target Book",
        "relevant_pages": [10],
    }]

    def fake_search(_query, top_k, mode):
        assert top_k == 3
        assert mode == "hybrid"
        return {
            "success": True,
            "vector_backend": "numpy-fallback:test",
            "results": [
                {"book": "Other", "page": 1},
                {"book": "Target Book", "page": 10},
            ],
        }

    result = evaluate_mode(cases, "hybrid", top_k=3, search_fn=fake_search)
    assert result["hit_at_k"] == 1
    assert result["mrr"] == 0.5

    write_reports(tmp_path, [result], top_k=3)
    assert (tmp_path / "rag-report.json").exists()
    assert (tmp_path / "rag-report.md").exists()
