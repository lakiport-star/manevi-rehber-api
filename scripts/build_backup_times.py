"""data/backup_prayer_times.json dosyasını üretir (Aladhan çökerse kullanılan yedek vakitler).

Kaynak: https://github.com/karademirmustafa/ezanvakti-imsakiyem-api (MIT, Diyanet verisi).
Yeni yılın dosyası yayımlanınca (genelde aralıkta) yedeği yenilemek için:

  1. Releases sayfasından prayer-times.YYYY.json dosyalarını indirin (her biri ~200 MB, repoya eklemeyin).
  2. Depodaki open-data/prayer-times/tr-kktc/ içinden states ve districts dosyalarını indirin.
  3. python scripts/build_backup_times.py --states prayer-times.states.json \\
         --districts prayer-times.districts.json --start 2027-12-01 prayer-times.2027.json prayer-times.2028.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from cities import CITIES  # noqa: E402
from prayer_times import TIMING_MAP, resolve_city_name_key  # noqa: E402

OUT = ROOT / "data" / "backup_prayer_times.json"
SOURCE_NAMES = {"afyonkarahisar": "afyon"}  # Kaynakta farklı yazılan iller
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def center_ids(states: list[dict], districts: list[dict]) -> dict[str, str]:
    """İl kısa adı -> il merkezinin ilçe numarası."""
    state_ids = {resolve_city_name_key(s["name"]): s["_id"] for s in states}
    out = {}
    for slug in CITIES:
        names = {slug, SOURCE_NAMES.get(slug, slug)}
        state = next((state_ids[n] for n in names if n in state_ids), None)
        found = [d["_id"] for d in districts if d["state_id"] == state and resolve_city_name_key(d["name"]) in names]
        if state is None or len(found) != 1:
            raise SystemExit(f"{slug}: il merkezi tek olarak bulunamadı ({found})")
        out[slug] = found[0]
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--states", required=True)
    ap.add_argument("--districts", required=True)
    ap.add_argument("--start", required=True, help="YYYY-MM-01; bundan önceki günler atlanır")
    ap.add_argument("years", nargs="+")
    args = ap.parse_args()

    def load(path: str):
        return json.loads(Path(path).read_text(encoding="utf-8"))

    slugs = {v: k for k, v in center_ids(load(args.states), load(args.districts)).items()}
    hijri: dict[str, str] = {}
    times: dict[str, dict[str, str]] = {slug: {} for slug in CITIES}
    for path in args.years:
        for r in load(path)["data"]:
            day, slug = r["date"][:10], slugs.get(r["district_id"])
            if slug is None or day < args.start:
                continue
            values = [r["times"][k] for k in TIMING_MAP]
            if not all(TIME_RE.match(v or "") for v in values) or values != sorted(values):
                raise SystemExit(f"{slug} {day}: geçersiz vakit {values}")
            h = r["hijri_date"]
            h_value = f"{h['day']}-{h['month']}-{h['year']}"
            if hijri.setdefault(day, h_value) != h_value:
                raise SystemExit(f"{day}: hicri tarih iller arasında farklı")
            times[slug][day] = " ".join(values)

    days = sorted(hijri)
    for slug, by_day in times.items():
        if sorted(by_day) != days:
            raise SystemExit(f"{slug}: eksik gün var ({len(by_day)}/{len(days)})")
    # Her il bir satır: dosya küçük kalır, git farkları okunur.
    lines = ['{"days":' + json.dumps(days, separators=(",", ":")),
             '"hijri":' + json.dumps([hijri[d] for d in days], separators=(",", ":"))]
    rows = [json.dumps(s) + ":" + json.dumps([times[s][d] for d in days], separators=(",", ":")) for s in CITIES]
    lines.append('"times":{\n' + ",\n".join(rows) + "}}")
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(",\n".join(lines) + "\n", encoding="utf-8")
    print(f"{OUT}: {len(CITIES)} il, {days[0]} - {days[-1]} ({len(days)} gün)")


if __name__ == "__main__":
    main()
