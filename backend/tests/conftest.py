import pytest

from app import db


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    """Every test gets a freshly seeded database and no model provider."""
    monkeypatch.setenv("NUTRITRACK_DB", str(tmp_path / "test.db"))
    for name in ("LLM_BASE_URL", "LLM_MODEL", "LLM_API_KEY"):
        monkeypatch.setenv(name, "")
    db.init()
