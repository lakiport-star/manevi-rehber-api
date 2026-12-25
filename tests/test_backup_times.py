"""Aladhan çöktüğünde yedek vakitlerin devreye girdiğini sınar. Çalıştırma: python -m pytest"""
import asyncio
import sys
import time
from datetime import date, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import prayer_times as pt  # noqa: E402
from cities import CITIES  # noqa: E402

app = FastAPI()
app.include_router(pt.router)
client = TestClient(app)


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setattr(pt, "_cache", {})
    monkeypatch.setattr(pt, "_locks", {})


@pytest.fixture
def aladhan_down(monkeypatch):
    calls = []

    async def fail(*args):
        calls.append(args)
        raise ValueError("Aladhan kapalı")

    monkeypatch.setattr(pt, "_fetch_month_calendar", fail)
    monkeypatch.setattr(pt, "_fetch_month_day_by_day", fail)
    return calls


def get(city="İzmir", start="2026-12-26", days=30):
    return client.get("/api/v1/prayer-times", params={"city": city, "start": start, "days": days})


def test_backup_spans_new_year(aladhan_down):
    days = get().json()["days"]
    assert [d["date"] for d in days] == [(date(2026, 12, 26) + timedelta(days=i)).isoformat() for i in range(30)]
    jan15 = days[20]
    assert jan15["date_tr"] == "15.01.2027"
    assert jan15["hijri_month_name"] in pt.HIJRI_MONTHS_TR.values()
    assert all(jan15[k] for k in pt.TIMING_MAP)


@pytest.mark.parametrize("city", CITIES)
def test_backup_covers_every_city_and_month(city):
    for month in range(1, 13):
        assert pt._backup_month(city, 2027, month)


def test_aladhan_is_retried_after_a_while(aladhan_down):
    get(start="2027-02-01", days=5)
    get(start="2027-02-01", days=5)
    assert len(aladhan_down) == 1  # Her istekte çökmüş servise gidilmiyor
    fetched_at, _ = pt._cache[("izmir", 2027, 2)]
    assert fetched_at + pt.CACHE_TTL_SECONDS - time.time() == pytest.approx(pt.RETRY_AFTER_SECONDS, abs=5)


def test_slow_aladhan_does_not_block(monkeypatch):
    async def hang(*args):
        await asyncio.sleep(60)

    monkeypatch.setattr(pt, "_fetch_month_calendar", hang)
    monkeypatch.setattr(pt, "PRIMARY_TIMEOUT_SECONDS", 0.05)
    assert get(start="2027-02-01", days=5).status_code == 200


def test_aladhan_is_preferred(monkeypatch):
    async def ok(city, year, month):
        return {"2027-02-01": {"date": "2027-02-01", "imsak": "00:01"}}

    monkeypatch.setattr(pt, "_fetch_month_calendar", ok)
    assert get(start="2027-02-01", days=1).json()["days"][0]["imsak"] == "00:01"


def test_no_backup_and_no_aladhan_is_503(aladhan_down):
    assert get(start="2028-06-01", days=5).status_code == 503


def test_broken_backup_file_does_not_break_aladhan(monkeypatch):
    def broken(*args):
        raise OSError("dosya yok")

    async def ok(city, year, month):
        return {"2027-02-01": {"date": "2027-02-01"}}

    monkeypatch.setattr(pt.backup_times, "month", broken)
    monkeypatch.setattr(pt, "_fetch_month_calendar", ok)
    assert get(start="2027-02-01", days=1).status_code == 200
