"""Manevi Rehber / Takvim Yaprağı API — yayın takvimli sürüm (v2.0.0).

v1.3.0'dan farkı: günlük içerik artık `day_number % total_count` ile hesaplanmıyor;
Supabase'deki `content_schedule` / `culture_schedule` tablolarından okunuyor.
Takvimde satır yoksa veritabanı fonksiyonu eski yönteme düşer, kart boş kalmaz.

UYUMLULUK: /api/v1/daily ve /api/v1/categories, v1.3.0 ile AYNI parametreleri
(category, target_date) ve AYNI JSON şeklini döndürür. FlutterFlow'da JSON yolu
değiştirmeye gerek yoktur.

Uç noktalar:
  GET  /                                     durum (v1.3.0 ile aynı)
  GET  /health                               Render uyanık mı? (uptime izleyici için)
  GET  /api/v1/categories                    v1.3.0 ile aynı
  GET  /api/v1/daily?category=...&target_date=YYYY-MM-DD           v1.3.0 ile aynı yanıt
  GET  /api/v1/daily/range?category=...&start=YYYY-MM-DD&days=30   YENİ: cihazda önbellek için
  POST /api/v1/admin/fill-schedule?days=400  (X-Admin-Key başlığı ile)
  GET  /api/v1/prayer-times?city=izmir&start=YYYY-MM-DD&days=30    YENİ: Diyanet vakitleri
  GET  /api/v1/prayer-times/cities                                  YENİ: 81 il listesi
"""
from __future__ import annotations

import logging
import os
import secrets
import threading
import time
from datetime import date, datetime, timedelta
from functools import lru_cache
from typing import Any, Optional
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware

from db import Repo
from prayer_times import router as prayer_router

log = logging.getLogger("manevi_rehber")

TZ = ZoneInfo("Europe/Istanbul")
MAX_RANGE_DAYS = 62
DEFAULT_CATEGORY = "sabir_metanet"
DB_ERROR_MSG = "Veri tabanı bağlantı hatası."

# /admin uç noktası için kaba kuvvet koruması: pencere içinde bu kadar hatalı
# denemeden sonra pencere bitene kadar tüm admin istekleri reddedilir.
ADMIN_MAX_FAILURES = 10
ADMIN_WINDOW_SECONDS = 600

app = FastAPI(title="Manevi Rehber API", version="2.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

app.include_router(prayer_router)  # /api/v1/prayer-times ve /api/v1/prayer-times/cities

CATEGORIES = [
    {"id": "huzur_sekinet", "title": "İç Huzur ve Sekinet"},
    {"id": "sabir_metanet", "title": "Sabır ve Metanet"},
    {"id": "sukur_kanaat", "title": "Şükür ve Kanaat"},
    {"id": "tevekkul_umit", "title": "Tevekkül ve Ümit"},
    {"id": "rizik_bereket", "title": "Rızık, Emek ve Bereket"},
    {"id": "aile_muhabbet", "title": "Aile, Eş ve Muhabbet"},
    {"id": "ahlak_edep", "title": "Güzel Ahlak ve Edep"},
    {"id": "tovbe_arinma", "title": "Tövbe ve Kalp Arınması"},
    {"id": "ilim_tefekkur", "title": "İlim ve Tefekkür"},
    {"id": "dua_yakaris", "title": "Sığınma ve Yakarış"},
]

CATEGORY_IDS = frozenset(c["id"] for c in CATEGORIES)


@lru_cache
def _default_repo() -> Repo:
    from db import SupabaseRepo

    return SupabaseRepo()


def get_repo() -> Repo:
    return _default_repo()


def today_tr() -> date:
    return datetime.now(TZ).date()


def parse_target_date(value: Optional[str]) -> date:
    """v1.3.0 ile aynı davranış: boş veya hatalı tarih → bugün (İstanbul)."""
    if not value:
        return today_tr()
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d").date()
    except ValueError:
        return today_tr()


def _card(item: Optional[dict]) -> dict:
    item = item or {}
    return {"text": item.get("text") or "", "source": item.get("source") or ""}


def to_v1(pkg: dict, category: str, fallback_date: Optional[date] = None) -> dict:
    """Veritabanı paketini v1.3.0 yanıt şekline çevirir (FlutterFlow JSON yolları aynı kalır)."""
    culture = pkg.get("culture") or {}
    return {
        "date": str(pkg.get("date") or fallback_date or ""),
        "category_id": category,
        "content": {
            "verse": _card(pkg.get("ayet")),
            "hadith": _card(pkg.get("hadis")),
            "prayer": _card(pkg.get("dua")),
            "wisdom_quote": _card(pkg.get("soz")),
            "culture": {
                "history_event": culture.get("history_event") or "",
                "baby_name": culture.get("baby_name") or "",
                "boy_name": culture.get("boy_name") or "",
                "girl_name": culture.get("girl_name") or "",
                "daily_menu": culture.get("daily_menu") or "",
            },
        },
    }


def _has_content(pkg: dict) -> bool:
    return any(pkg.get(k) for k in ("ayet", "hadis", "dua", "soz"))


def _check_category(category: str) -> None:
    # Bilinmeyen kategori için veritabanına gitmeden, v1.3.0 ile aynı 404 mesajı.
    if category not in CATEGORY_IDS:
        raise HTTPException(404, f"'{category}' kategorisinde içerik bulunamadı.")


def _rpc(repo: Repo, fn: str, params: dict) -> Any:
    """Hata ayrıntısı loga yazılır; istemciye sabit mesaj döner (iç bilgi sızmasın)."""
    try:
        return repo.rpc(fn, params)
    except Exception:  # noqa: BLE001
        log.exception("RPC %s başarısız", fn)
        raise HTTPException(500, DB_ERROR_MSG) from None


class _FailureLimiter:
    def __init__(self, max_failures: int, window: float) -> None:
        self.max_failures = max_failures
        self.window = window
        self._failures: list[float] = []
        self._lock = threading.Lock()

    def _prune(self, now: float) -> None:
        self._failures = [t for t in self._failures if now - t < self.window]

    def blocked(self) -> bool:
        with self._lock:
            self._prune(time.monotonic())
            return len(self._failures) >= self.max_failures

    def record_failure(self) -> None:
        with self._lock:
            now = time.monotonic()
            self._prune(now)
            self._failures.append(now)


admin_limiter = _FailureLimiter(ADMIN_MAX_FAILURES, ADMIN_WINDOW_SECONDS)


def _cache_headers(response: Response, last_day: date) -> None:
    # Geçmiş günler değişmez; bugün ve gelecek elle düzenlenebilir.
    response.headers["Cache-Control"] = (
        "public, max-age=86400" if last_day < today_tr() else "public, max-age=1800"
    )


@app.get("/")
def home() -> dict:
    return {"status": "online", "message": "Manevi Rehber API aktif!", "version": app.version}


@app.get("/health")
def health() -> dict:
    return {"ok": True, "version": app.version, "today": today_tr().isoformat()}


@app.get("/api/v1/categories")
def get_categories() -> dict:
    return {"status": "success", "data": CATEGORIES}


@app.get("/api/v1/daily")
def get_daily_package(
    response: Response,
    category: str = Query(DEFAULT_CATEGORY, max_length=64, description="Kategori ID"),
    target_date: Optional[str] = Query(None, description="Tarih (YYYY-MM-DD)"),
    repo: Repo = Depends(get_repo),
) -> dict:
    _check_category(category)
    d = parse_target_date(target_date)
    pkg = _rpc(repo, "get_daily_package", {"p_date": d.isoformat(), "p_category": category})
    if not pkg or not _has_content(pkg):
        raise HTTPException(404, f"'{category}' kategorisinde içerik bulunamadı.")
    _cache_headers(response, d)
    return to_v1(pkg, category, d)


@app.get("/api/v1/daily/range")
def get_daily_range(
    response: Response,
    category: str = Query(DEFAULT_CATEGORY, max_length=64),
    start: Optional[str] = Query(None, description="YYYY-MM-DD; boşsa bugün (İstanbul)"),
    days: int = Query(30, ge=1, le=MAX_RANGE_DAYS),
    repo: Repo = Depends(get_repo),
) -> dict:
    _check_category(category)
    s = parse_target_date(start)
    items: list[dict[str, Any]] = _rpc(
        repo, "get_daily_range", {"p_start": s.isoformat(), "p_days": days, "p_category": category}
    ) or []
    # Tek bir günün boş olması tüm aralığı düşürmesin; hiç içerik yoksa 404.
    if not any(_has_content(p) for p in items):
        raise HTTPException(404, f"'{category}' kategorisinde içerik bulunamadı.")
    _cache_headers(response, s + timedelta(days=days - 1))
    return {
        "start": s.isoformat(),
        "days": days,
        "category_id": category,
        "items": [to_v1(p, category, s + timedelta(days=i)) for i, p in enumerate(items)],
    }


@app.post("/api/v1/admin/fill-schedule")
def fill_schedule(
    days: int = Query(400, ge=1, le=1000),
    x_admin_key: Optional[str] = Header(None),
    repo: Repo = Depends(get_repo),
) -> dict:
    if admin_limiter.blocked():
        raise HTTPException(429, "Çok fazla hatalı deneme. Daha sonra tekrar deneyin.")
    expected = os.environ.get("ADMIN_KEY")
    if not expected or not x_admin_key or not secrets.compare_digest(x_admin_key, expected):
        admin_limiter.record_failure()
        raise HTTPException(401, "Yetkisiz.")
    try:
        return repo.admin_rpc("fill_schedule_ahead", {"p_days": days})
    except Exception:  # noqa: BLE001
        log.exception("fill_schedule_ahead başarısız")
        raise HTTPException(
            500, "Takvim doldurulamadı. SUPABASE_SERVICE_KEY tanımlı mı? Ayrıntı sunucu logunda."
        ) from None
