"""Aladhan'a ulaşılamadığında kullanılan yedek vakitler (81 il merkezi, dosyadan okunur).

Veri Diyanet kaynaklıdır; data/backup_prayer_times.json dosyasını
scripts/build_backup_times.py üretir. Dosya her yıl yenilenmelidir.
"""
from __future__ import annotations

import calendar
import json
from functools import lru_cache
from pathlib import Path

PATH = Path(__file__).resolve().parent / "data" / "backup_prayer_times.json"


@lru_cache
def _load() -> dict:
    return json.loads(PATH.read_text(encoding="utf-8"))


def month(city: str, year: int, month_no: int) -> list[tuple[str, tuple[int, int, int], list[str]]] | None:
    """[(YYYY-MM-DD, (hicri gün, ay, yıl), altı vakit)]; ay yedekte eksiksiz yoksa None."""
    data = _load()
    prefix = f"{year:04d}-{month_no:02d}-"
    rows = [
        (day, tuple(int(x) for x in hijri.split("-")), times.split())
        for day, hijri, times in zip(data["days"], data["hijri"], data["times"][city])
        if day.startswith(prefix)
    ]
    return rows if len(rows) == calendar.monthrange(year, month_no)[1] else None
