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
       ...&city=İzmir  eklenirse aynı yanıtta prayer_times (o günün vakitleri) da gelir
  GET  /api/v1/daily/range?category=...&start=YYYY-MM-DD&days=30   YENİ: cihazda önbellek için
  POST /api/v1/admin/fill-schedule?days=400  (X-Admin-Key başlığı ile)
  GET  /api/v1/prayer-times?city=izmir&start=YYYY-MM-DD&days=30    YENİ: Diyanet vakitleri
  GET  /api/v1/prayer-times/cities                                  YENİ: 81 il listesi
"""
from __future__ import annotations

import asyncio
import logging
import os
import secrets
from datetime import date, datetime, timedelta
from functools import lru_cache
from typing import Any, Optional
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from db import Repo
import prayer_times
from prayer_times import router as prayer_router

log = logging.getLogger("manevi_rehber")

TZ = ZoneInfo("Europe/Istanbul")
MAX_RANGE_DAYS = 62
DEFAULT_CATEGORY = "sabir_metanet"

app = FastAPI(title="Manevi Rehber API", version="2.1.0")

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


def to_v1(pkg: dict, category: str) -> dict:
    """Veritabanı paketini v1.3.0 yanıt şekline çevirir (FlutterFlow JSON yolları aynı kalır)."""
    culture = pkg.get("culture") or {}
    return {
        "date": str(pkg.get("date")),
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


PRAYER_KEYS = ("date_tr", "hijri", "imsak", "gunes", "ogle", "ikindi", "aksam", "yatsi")


async def prayer_days(city: Optional[str], start: date, days: int) -> Optional[dict[str, dict]]:
    """İl verilmişse {"YYYY-MM-DD": vakitler}; il yoksa ya da vakit servisi yanıt vermezse None.

    Vakitler alınamasa bile günün içeriği yine döner (uygulama boş kalmaz).
    """
    if not city:
        return None
    slug = prayer_times.resolve_city(city)
    if slug is None:
        raise HTTPException(404, f"Bilinmeyen il: {city}")
    end = start + timedelta(days=days - 1)
    months = await asyncio.gather(
        *(prayer_times.get_month(slug, y, m) for y, m in prayer_times._months_between(start, end)),
        return_exceptions=True,
    )
    merged: dict[str, dict] = {}
    for md in months:
        if isinstance(md, Exception):  # Bir ay alınamazsa diğer ayın vakitleri yine gösterilir.
            prayer_times.log.error("Birleşik uçta namaz vakitleri alınamadı", exc_info=md)
        else:
            merged.update(md)
    if not merged:
        return None
    return {"_city": slug, **merged}


def _prayer_for(pdays: Optional[dict], d: date) -> Optional[dict]:
    if pdays is None:
        return None
    day = pdays.get(d.isoformat())
    if not day:
        return None
    city = pdays["_city"]
    return {"city": city, "city_name": prayer_times.CITIES[city][0], **{k: day[k] for k in PRAYER_KEYS}}


def _has_content(pkg: dict) -> bool:
    return any(pkg.get(k) for k in ("ayet", "hadis", "dua", "soz"))


def _db_error(exc: Exception) -> HTTPException:
    """Ayrıntı yalnızca sunucu kaydına yazılır; iç bilgi istemciye sızmaz."""
    log.error("Veri tabanı çağrısı başarısız", exc_info=exc)
    return HTTPException(500, "Veri tabanı bağlantı hatası.")


def _cache_headers(response: Response, last_day: date, complete: bool = True) -> None:
    if not complete:
        # Vakitleri eksik yanıt saklanırsa kullanıcı yenilese de yarım saat eksik görürdü.
        response.headers["Cache-Control"] = "no-store"
        return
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
async def get_daily_package(
    response: Response,
    category: str = Query(DEFAULT_CATEGORY, max_length=64, description="Kategori ID"),
    target_date: Optional[str] = Query(None, description="Tarih (YYYY-MM-DD)"),
    city: Optional[str] = Query(None, max_length=40, description="İl (örn. İzmir). Verilirse yanıtta prayer_times da gelir."),
    repo: Repo = Depends(get_repo),
) -> dict:
    d = parse_target_date(target_date)
    try:
        pkg = await run_in_threadpool(
            repo.rpc, "get_daily_package", {"p_date": d.isoformat(), "p_category": category}
        )
    except Exception as e:  # noqa: BLE001
        raise _db_error(e) from None
    if not pkg or not _has_content(pkg):
        raise HTTPException(404, f"'{category}' kategorisinde içerik bulunamadı.")
    body = to_v1(pkg, category)
    if city:
        body["prayer_times"] = _prayer_for(await prayer_days(city, d, 1), d)
    _cache_headers(response, d, not city or body["prayer_times"] is not None)
    return body


@app.get("/api/v1/daily/range")
async def get_daily_range(
    response: Response,
    category: str = Query(DEFAULT_CATEGORY, max_length=64),
    start: Optional[str] = Query(None, description="YYYY-MM-DD; boşsa bugün (İstanbul)"),
    days: int = Query(30, ge=1, le=MAX_RANGE_DAYS),
    city: Optional[str] = Query(None, max_length=40, description="İl; verilirse her güne vakitler eklenir"),
    repo: Repo = Depends(get_repo),
) -> dict:
    s = parse_target_date(start)
    try:
        items: list[dict[str, Any]] = await run_in_threadpool(
            repo.rpc, "get_daily_range", {"p_start": s.isoformat(), "p_days": days, "p_category": category}
        ) or []
    except Exception as e:  # noqa: BLE001
        raise _db_error(e) from None
    if not items or not _has_content(items[0]):
        raise HTTPException(404, f"'{category}' kategorisinde içerik bulunamadı.")
    pdays = await prayer_days(city, s, days) if city else None
    out = []
    for i, p in enumerate(items):
        body = to_v1(p, category)
        if city:
            body["prayer_times"] = _prayer_for(pdays, s + timedelta(days=i))
        out.append(body)
    complete = not city or all(b["prayer_times"] for b in out)
    _cache_headers(response, s + timedelta(days=days - 1), complete)
    return {"start": s.isoformat(), "days": days, "category_id": category, "items": out}


@app.post("/api/v1/admin/fill-schedule")
def fill_schedule(
    days: int = Query(400, ge=1, le=1000),
    x_admin_key: Optional[str] = Header(None),
    repo: Repo = Depends(get_repo),
) -> dict:
    expected = os.environ.get("ADMIN_KEY")
    if not expected or not x_admin_key or not secrets.compare_digest(x_admin_key, expected):
        raise HTTPException(401, "Yetkisiz.")
    return repo.rpc("fill_schedule_ahead", {"p_days": days})
