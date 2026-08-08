"""Cross-encoder reranker (atlas #263): provider-agnostic via LiteLLM, gated + fail-open."""

from app.services import reranker


def test_rerank_disabled_without_key(monkeypatch):
    monkeypatch.setattr(reranker.settings, "RERANK_ENABLED", True)
    monkeypatch.setattr(reranker.settings, "RERANK_API_KEY", None)
    assert reranker.is_enabled() is False
    assert reranker.rerank("q", ["a", "b"]) is None          # fail-open → caller keeps its order


def test_rerank_parses_litellm_results(monkeypatch):
    monkeypatch.setattr(reranker.settings, "RERANK_ENABLED", True)
    monkeypatch.setattr(reranker.settings, "RERANK_API_KEY", "test-key")

    captured = {}

    def fake_rerank(*, model, query, documents, top_n, api_key):
        captured.update(model=model, query=query, n=len(documents), top_n=top_n)
        # LiteLLM/Cohere return results out of input order, tagged with the original index.
        return {"results": [{"index": 2, "relevance_score": 0.9},
                            {"index": 0, "relevance_score": 0.4},
                            {"index": 1, "relevance_score": 0.1}]}

    import litellm
    monkeypatch.setattr(litellm, "rerank", fake_rerank)

    out = reranker.rerank("find refunds", ["a", "b", "c"], top_n=3)
    assert out == [(2, 0.9), (0, 0.4), (1, 0.1)]             # indices map back into the input list
    assert captured["model"] == reranker.settings.RERANK_MODEL
    assert captured["top_n"] == 3


def test_rerank_fails_open_on_provider_error(monkeypatch):
    monkeypatch.setattr(reranker.settings, "RERANK_ENABLED", True)
    monkeypatch.setattr(reranker.settings, "RERANK_API_KEY", "test-key")

    import litellm

    def boom(**k):
        raise RuntimeError("provider down")

    monkeypatch.setattr(litellm, "rerank", boom)
    assert reranker.rerank("q", ["a", "b"]) is None          # error → None, not a crash
