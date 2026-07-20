"""Tests for the LLM recipe gap-fill (atlas #304). call_llm is mocked — no network."""

from app.schemas.run_recipe import RunRecipe
from app.services import recipe_llm


def test_refine_fills_gaps(monkeypatch):
    base = RunRecipe(project_type="other", confidence=0.1, notes=["unknown stack"])
    monkeypatch.setattr(recipe_llm, "call_llm", lambda system, user, model=None, api_key=None: (
        '{"project_type":"python","install":"poetry install",'
        '"dev":"poetry run uvicorn app:app --host 0.0.0.0 --port 8000","port":8000,'
        '"runtimes":["python@3.12"],"env_required":["DATABASE_URL"],'
        '"database":{"needed":true,"migrate":"alembic upgrade head"},"notes":["FastAPI"]}'))
    out = recipe_llm.refine({"pyproject.toml": "x"}, base, api_key="k")
    assert out.project_type == "python"
    assert out.install == "poetry install"
    assert out.port == 8000
    assert out.runtimes == ["python@3.12"]
    assert "DATABASE_URL" in out.env.required
    assert out.database.needed is True and out.database.migrate == "alembic upgrade head"
    assert out.database.provider == "neon"
    assert out.confidence >= 0.7
    assert any("refined by LLM" in n for n in out.notes)


def test_refine_keeps_strong_base_signals(monkeypatch):
    base = RunRecipe(project_type="nextjs", install="npm install", dev="npm run dev", port=3000, confidence=0.4)
    monkeypatch.setattr(recipe_llm, "call_llm", lambda *a, **k: '{"project_type":"node","notes":["hi"]}')
    out = recipe_llm.refine({}, base, api_key="k")
    assert out.project_type == "nextjs"   # base's non-"other" type wins
    assert out.install == "npm install"   # LLM gave none → base kept
    assert out.dev == "npm run dev"


def test_refine_unparseable_keeps_base(monkeypatch):
    base = RunRecipe(project_type="other", confidence=0.1)
    monkeypatch.setattr(recipe_llm, "call_llm", lambda *a, **k: "sorry, not json")
    assert recipe_llm.refine({}, base, api_key="k") is base


def test_refine_llm_exception_keeps_base(monkeypatch):
    base = RunRecipe(project_type="other", confidence=0.1)

    def boom(*a, **k):
        raise RuntimeError("llm down")
    monkeypatch.setattr(recipe_llm, "call_llm", boom)
    assert recipe_llm.refine({}, base, api_key="k") is base
