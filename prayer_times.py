"""Namaz vakitleri uç noktası (Diyanet yöntemi, Aladhan method=13).

Mevcut main.py'ye eklemek için:

    from prayer_times import router as prayer_router
    app.include_router(prayer_router)

Uç noktalar:
    GET /api/v1/prayer-times?city=izmir&start=2026-12-12&days=30
    GET /api/v1/prayer-times/cities

Neden uygulama Aladhan'ı doğrudan çağırmıyor?
  * Hesap yöntemi (Diyanet), saat formatı ve alan adları tek yerden yönetilir;
    yarın kaynak değişirse (örn. Diyanet'in resmî verisi) uygulamayı
    güncellemeden yalnızca bu dosya değişir.
  * Sunucu ayı bir kez çeker ve bellekte saklar; binlerce kullanıcı Aladhan'a
    binlerce istek atmaz.
  * Uygulama tek istekte 30 günlük veriyi alır ve cihazda saklar; sunucu uyurken
    veya internet yokken de vakitler gösterilir.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import date, datetime, timedelta, timezone

import httpx
from fastapi import APIRouter, HTTPException, Query, Response

import backup_times
from cities import CITIES, COORD_OVERRIDES

log = logging.getLogger("prayer_times")

ALADHAN_BASE = "https://api.aladhan.com/v1"
METHOD = 13  # Diyanet İşleri Başkanlığı
TURKEY_TZ = "Europe/Istanbul"
CACHE_TTL_SECONDS = 7 * 24 * 3600  # Bir ayın vakitleri değişmez; haftada bir tazelemek yeterli.
MAX_DAYS = 31
# Yedek hazırsa Aladhan en çok bu kadar beklenir; telefon zaman aşımına düşmesin.
PRIMARY_TIMEOUT_SECONDS = 10
# Aladhan çöktükten sonra yedek/eski veri bu süre kullanılır, sonra Aladhan yeniden denenir.
RETRY_AFTER_SECONDS = 15 * 60

# Aladhan anahtarı -> bizim alan adımız.
# VARSAYIM: Diyanet'in "İmsak" vakti, sabah namazı vaktinin girişidir ve
# Aladhan'daki "Fajr" alanına karşılık gelir. Aladhan'ın "Imsak" alanı ise
# Fajr'dan 10 dk önceki ihtiyat vaktidir; bu yüzden kullanmıyoruz.
# Yayından önce Diyanet'in sitesindeki İzmir takvimiyle 7 gün karşılaştırılmalı.
TIMING_MAP = {
    "imsak": "Fajr",
    "gunes": "Sunrise",
    "ogle": "Dhuhr",
    "ikindi": "Asr",
    "aksam": "Maghrib",
    "yatsi": "Isha",
}

HIJRI_MONTHS_TR = {
    1: "Muharrem", 2: "Safer", 3: "Rebiülevvel", 4: "Rebiülahir",
    5: "Cemaziyelevvel", 6: "Cemaziyelahir", 7: "Recep", 8: "Şaban",
    9: "Ramazan", 10: "Şevval", 11: "Zilkade", 12: "Zilhicce",
}

router = APIRouter()

# (şehir, yıl, ay) -> (çekildiği an, {"YYYY-MM-DD": gün_kaydı})
_cache: dict[tuple[str, int, int], tuple[float, dict[str, dict]]] = {}
_locks: dict[tuple[str, int, int], asyncio.Lock] = {}
_client: httpx.AsyncClient | None = None


def _http() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=httpx.Timeout(15.0), headers={"User-Agent": "takvim-yapragi-api"})
    return _client


def _clean_time(value: str) -> str:
    """'06:23 (+03)' -> '06:23'."""
    return value.split(" ")[0].strip()


def _parse_day(item: dict) -> dict:
    greg = item["date"]["gregorian"]["date"]  # DD-MM-YYYY
    d = datetime.strptime(greg, "%d-%m-%Y").date()
    hijri = item["date"]["hijri"]
    timings = item["timings"]
    return _day_record(
        d,
        (int(hijri["day"]), int(hijri["month"]["number"]), int(hijri["year"])),
        [_clean_time(timings[theirs]) for theirs in TIMING_MAP.values()],
    )


def _day_record(d: date, hijri: tuple[int, int, int], times: list[str]) -> dict:
    """Aladhan ve yedek veri için ortak gün kaydı; times sırası TIMING_MAP ile aynıdır."""
    h_day, h_month, h_year = hijri
    h_month_tr = HIJRI_MONTHS_TR[h_month]
    day = {
        "date": d.isoformat(),               # 2026-12-12 (kendi API'mizin formatı)
        "date_tr": d.strftime("%d.%m.%Y"),  # 12.12.2026 (ekranda göstermek için)
        "hijri": f"{h_day} {h_month_tr} {h_year}",
        "hijri_day": h_day,
        "hijri_month": h_month,
        "hijri_month_name": h_month_tr,
        "hijri_year": h_year,
    }
    day.update(zip(TIMING_MAP, times))
    return day


async def _fetch_month_calendar(city: str, year: int, month: int) -> dict[str, dict]:
    params: dict[str, str | int] = {"method": METHOD, "calendarMethod": "DIYANET"}
    if city in COORD_OVERRIDES:
        lat, lon = COORD_OVERRIDES[city]
        url = f"{ALADHAN_BASE}/calendar/{year}/{month}"
        params.update(latitude=lat, longitude=lon, timezonestring=TURKEY_TZ)
    else:
        url = f"{ALADHAN_BASE}/calendarByCity/{year}/{month}"
        params.update(city=CITIES[city][1], country="Turkey")

    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            resp = await _http().get(url, params=params)
            resp.raise_for_status()
            payload = resp.json()
            if payload.get("code") != 200 or not isinstance(payload.get("data"), list):
                raise ValueError(f"Beklenmeyen Aladhan cevabı: {str(payload)[:200]}")
            items = payload["data"]
            tz = items[0].get("meta", {}).get("timezone") if items else None
            if tz and tz != TURKEY_TZ:
                # Şehir yanlış ülkede bulunduysa vakitler tamamen yanlış olur.
                log.error("Şehir %s için saat dilimi %s döndü (beklenen %s)", city, tz, TURKEY_TZ)
                raise ValueError(f"{city} yanlış konuma düştü (saat dilimi {tz})")
            return {day["date"]: day for day in map(_parse_day, items)}
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            last_exc = exc
            log.warning("Aladhan isteği başarısız (%s/%s %s, deneme %d): %s", year, month, city, attempt + 1, exc)
            await asyncio.sleep(0.5 * (attempt + 1))
    assert last_exc is not None
    raise last_exc


DAY_CONCURRENCY = 8


def _base_params(city: str) -> dict[str, str | int]:
    params: dict[str, str | int] = {"method": METHOD, "calendarMethod": "DIYANET"}
    if city in COORD_OVERRIDES:
        lat, lon = COORD_OVERRIDES[city]
        params.update(latitude=lat, longitude=lon, timezonestring=TURKEY_TZ)
    else:
        params.update(city=CITIES[city][1], country="Turkey")
    return params


async def _fetch_one_day(city: str, d: date, sem: asyncio.Semaphore) -> dict:
    path = "timings" if city in COORD_OVERRIDES else "timingsByCity"
    url = f"{ALADHAN_BASE}/{path}/{d:%d-%m-%Y}"
    last_exc: Exception | None = None
    async with sem:
        for attempt in range(3):
            try:
                resp = await _http().get(url, params=_base_params(city))
                resp.raise_for_status()
                payload = resp.json()
                item = payload.get("data")
                if payload.get("code") != 200 or not isinstance(item, dict):
                    raise ValueError(f"Beklenmeyen Aladhan cevabı: {str(payload)[:200]}")
                tz = item.get("meta", {}).get("timezone")
                if tz and tz != TURKEY_TZ:
                    raise ValueError(f"{city} yanlış konuma düştü (saat dilimi {tz})")
                return _parse_day(item)
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                last_exc = exc
                await asyncio.sleep(0.5 * (attempt + 1))
    assert last_exc is not None
    raise last_exc


async def _fetch_month_day_by_day(city: str, year: int, month: int) -> dict[str, dict]:
    """Aladhan'ın aylık takvim ucu çöktüğünde (Aralık 2026'da yaşandı) günlük uçtan tek tek çeker."""
    import calendar as _calendar

    sem = asyncio.Semaphore(DAY_CONCURRENCY)
    n = _calendar.monthrange(year, month)[1]
    days = await asyncio.gather(*(_fetch_one_day(city, date(year, month, i), sem) for i in range(1, n + 1)))
    return {day["date"]: day for day in days}


def _backup_month(city: str, year: int, month: int) -> dict[str, dict] | None:
    try:
        rows = backup_times.month(city, year, month)
        return {d: _day_record(date.fromisoformat(d), h, t) for d, h, t in rows} if rows else None
    except Exception:  # noqa: BLE001 — yedek dosyadaki sorun, çalışan Aladhan'ı etkilemesin.
        log.exception("Yedek vakit dosyası okunamadı")
        return None


async def _fetch_month(city: str, year: int, month: int, fallback: dict[str, dict] | None) -> tuple[dict[str, dict], bool]:
    """(vakitler, Aladhan'dan mı) döndürür. fallback varsa Aladhan kısa süre denenir."""
    try:
        # timeout=None: elde başka veri yoksa denemelerin hepsi beklenir.
        timeout = PRIMARY_TIMEOUT_SECONDS if fallback else None
        return await asyncio.wait_for(_fetch_month_calendar(city, year, month), timeout), True
    except Exception as exc:  # noqa: BLE001
        if fallback:
            log.warning("Aladhan başarısız (%s %s/%s): %r; yedek veri kullanılıyor", city, year, month, exc)
            return fallback, False
        log.warning("Aylık takvim ucu başarısız (%s %s/%s): %s; günlük uca geçiliyor", city, year, month, exc)
        return await _fetch_month_day_by_day(city, year, month), True


async def get_month(city: str, year: int, month: int) -> dict[str, dict]:
    key = (city, year, month)
    cached = _cache.get(key)
    if cached and time.time() - cached[0] < CACHE_TTL_SECONDS:
        return cached[1]
    lock = _locks.setdefault(key, asyncio.Lock())
    async with lock:
        cached = _cache.get(key)
        if cached and time.time() - cached[0] < CACHE_TTL_SECONDS:
            return cached[1]
        # Eski önbellek (vakitler değişmez) yoksa dosyadaki yedek; ikisi de yoksa Aladhan'ın günlük ucu.
        fallback = cached[1] if cached else _backup_month(city, year, month)
        days, fresh = await _fetch_month(city, year, month, fallback)
        fetched_at = time.time()
        if not fresh:
            fetched_at -= CACHE_TTL_SECONDS - RETRY_AFTER_SECONDS
        _cache[key] = (fetched_at, days)
        return days


def _months_between(start: date, end: date) -> list[tuple[int, int]]:
    months, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        months.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return months


_TR_FOLD = str.maketrans({"ç": "c", "ğ": "g", "ı": "i", "ö": "o", "ş": "s", "ü": "u", "â": "a", "î": "i", "û": "u"})


def resolve_city(raw: str) -> str | None:
    """'İzmir', 'izmir', ' Şanlıurfa ', 'sanliurfa' -> sabit kısa ad. Bulunamazsa None.

    Uygulamadaki açılır liste Türkçe il adlarını doğrudan gönderebilsin diye.
    """
    text = (raw or "").strip().replace("İ", "i").replace("I", "ı").lower().translate(_TR_FOLD)
    key = "".join(ch for ch in text if ch.isalnum())
    if key in CITIES:
        return key
    for slug, (name, _) in CITIES.items():
        if resolve_city_name_key(name) == key:
            return slug
    return None


def resolve_city_name_key(name: str) -> str:
    text = name.replace("İ", "i").replace("I", "ı").lower().translate(_TR_FOLD)
    return "".join(ch for ch in text if ch.isalnum())


def _today_tr() -> date:
    return (datetime.now(timezone.utc) + timedelta(hours=3)).date()  # Türkiye UTC+3, yaz saati yok.


@router.get("/api/v1/prayer-times")
async def prayer_times(
    response: Response,
    city: str = Query("izmir", description="İl adı: 'İzmir' ya da kısa ad 'izmir' (Türkçe karakterli ad da olur)"),
    start: date | None = Query(None, description="YYYY-MM-DD; boşsa bugün (Türkiye saati)"),
    days: int = Query(30, ge=1, le=MAX_DAYS),
):
    slug = resolve_city(city)
    if slug is None:
        raise HTTPException(404, detail=f"Bilinmeyen il: {city}. Liste için /api/v1/prayer-times/cities")
    city = slug
    start = start or _today_tr()
    end = start + timedelta(days=days - 1)

    try:
        month_data = await asyncio.gather(*(get_month(city, y, m) for y, m in _months_between(start, end)))
    except Exception:
        log.exception("Namaz vakitleri alınamadı")
        raise HTTPException(503, detail="Namaz vakitleri şu an alınamıyor, lütfen sonra tekrar deneyin.")

    merged: dict[str, dict] = {}
    for md in month_data:
        merged.update(md)
    result = []
    for i in range(days):
        key = (start + timedelta(days=i)).isoformat()
        if key in merged:
            result.append(merged[key])

    # Telefon ve aradaki önbellekler 6 saat boyunca aynı cevabı tekrar kullanabilir.
    response.headers["Cache-Control"] = "public, max-age=21600"
    return {
        "city": city,
        "city_name": CITIES[city][0],
        "method": METHOD,
        "method_name": "Diyanet İşleri Başkanlığı",
        "start": start.isoformat(),
        "end": end.isoformat(),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "days": result,
    }


_TR_ALPHABET = "abcçdefgğhıijklmnoöprsştuüvyz"


def _tr_key(name: str) -> list[int]:
    """Türk alfabesine göre sıralama (Çorum, Ç harfinde; İzmir, I'dan sonra)."""
    lower = name.replace("I", "ı").replace("İ", "i").lower().replace("â", "a")
    return [_TR_ALPHABET.index(ch) if ch in _TR_ALPHABET else 99 for ch in lower]


@router.get("/api/v1/prayer-times/cities")
async def prayer_cities(response: Response):
    response.headers["Cache-Control"] = "public, max-age=604800"
    return [{"slug": slug, "name": name} for slug, (name, _) in sorted(CITIES.items(), key=lambda kv: _tr_key(kv[1][0]))]
