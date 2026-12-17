"""Veritabanı gerektirmeyen API testleri: sahte Repo ile çalışır.

Çalıştırma: pip install -r requirements-dev.txt && pytest
"""
from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import main

CARD = {"text": "metin", "source": "kaynak"}


class FakeRepo:
    def __init__(self, result: Any = None, error: Exception | None = None) -> None:
        self.result = result
        self.error = error
        self.calls: list[tuple[str, dict, bool]] = []

    def rpc(self, fn: str, params: dict) -> Any:
        self.calls.append((fn, params, False))
        if self.error:
            raise self.error
        return self.result

    def admin_rpc(self, fn: str, params: dict) -> Any:
        self.calls.append((fn, params, True))
        if self.error:
            raise self.error
        return self.result


@pytest.fixture
def client():
    main.admin_limiter._failures.clear()
    yield TestClient(main.app, raise_server_exceptions=False)
    main.app.dependency_overrides.clear()


def use(repo: FakeRepo) -> FakeRepo:
    main.app.dependency_overrides[main.get_repo] = lambda: repo
    return repo


def test_daily_v1_shape(client):
    use(FakeRepo({"date": "2026-12-16", "ayet": CARD}))
    r = client.get("/api/v1/daily", params={"category": "sabir_metanet", "target_date": "2026-12-16"})
    assert r.status_code == 200
    body = r.json()
    assert body["date"] == "2026-12-16"
    assert body["content"]["verse"] == CARD
    assert body["content"]["hadith"] == {"text": "", "source": ""}
    assert set(body["content"]["culture"]) == {
        "history_event", "baby_name", "boy_name", "girl_name", "daily_menu"
    }


def test_daily_missing_date_uses_requested_date(client):
    use(FakeRepo({"ayet": CARD}))
    r = client.get("/api/v1/daily", params={"target_date": "2026-01-02"})
    assert r.json()["date"] == "2026-01-02"


def test_db_error_does_not_leak_details(client):
    use(FakeRepo(error=RuntimeError("password=gizli host=db.internal")))
    r = client.get("/api/v1/daily")
    assert r.status_code == 500
    assert "gizli" not in r.text and "db.internal" not in r.text


def test_unknown_category_skips_db(client):
    repo = use(FakeRepo({"ayet": CARD}))
    r = client.get("/api/v1/daily", params={"category": "yok_boyle"})
    assert r.status_code == 404
    assert repo.calls == []


def test_range_first_day_empty_still_returns(client):
    use(FakeRepo([{"date": "2026-12-16"}, {"date": "2026-12-17", "ayet": CARD}]))
    r = client.get("/api/v1/daily/range", params={"start": "2026-12-16", "days": 2})
    assert r.status_code == 200
    assert len(r.json()["items"]) == 2


def test_range_all_empty_is_404(client):
    use(FakeRepo([{"date": "2026-12-16"}, {"date": "2026-12-17"}]))
    r = client.get("/api/v1/daily/range", params={"start": "2026-12-16", "days": 2})
    assert r.status_code == 404


def test_range_db_error_does_not_leak(client):
    use(FakeRepo(error=RuntimeError("gizli")))
    r = client.get("/api/v1/daily/range")
    assert r.status_code == 500 and "gizli" not in r.text


def test_admin_requires_key(client, monkeypatch):
    monkeypatch.setenv("ADMIN_KEY", "dogru")
    repo = use(FakeRepo({"ok": True}))
    assert client.post("/api/v1/admin/fill-schedule").status_code == 401
    assert client.post("/api/v1/admin/fill-schedule", headers={"X-Admin-Key": "yanlis"}).status_code == 401
    r = client.post("/api/v1/admin/fill-schedule?days=5", headers={"X-Admin-Key": "dogru"})
    assert r.status_code == 200
    assert repo.calls == [("fill_schedule_ahead", {"p_days": 5}, True)]


def test_admin_error_is_handled(client, monkeypatch):
    monkeypatch.setenv("ADMIN_KEY", "dogru")
    use(FakeRepo(error=RuntimeError("gizli")))
    r = client.post("/api/v1/admin/fill-schedule", headers={"X-Admin-Key": "dogru"})
    assert r.status_code == 500 and "gizli" not in r.text


def test_admin_locks_after_repeated_failures(client, monkeypatch):
    monkeypatch.setenv("ADMIN_KEY", "dogru")
    use(FakeRepo({"ok": True}))
    for _ in range(main.ADMIN_MAX_FAILURES):
        client.post("/api/v1/admin/fill-schedule", headers={"X-Admin-Key": "yanlis"})
    r = client.post("/api/v1/admin/fill-schedule", headers={"X-Admin-Key": "dogru"})
    assert r.status_code == 429
