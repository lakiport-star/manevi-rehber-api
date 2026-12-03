from datetime import date, datetime, timedelta, timezone
import os
from typing import Optional
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from supabase import create_client

app = FastAPI(title="Manevi Rehber API", version="1.3.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

SUPABASE_URL = os.getenv("SUPABASE_URL", "")
SUPABASE_KEY = os.getenv("SUPABASE_KEY", "")
supabase = create_client(SUPABASE_URL, SUPABASE_KEY)

BASE_DATE = date(2025, 1, 1)


def parse_target_date(target_date: Optional[str]) -> date:
    tr_today = datetime.now(timezone(timedelta(hours=3))).date()
    if not target_date:
        return tr_today
    try:
        return datetime.strptime(target_date.strip(), "%Y-%m-%d").date()
    except ValueError:
        return tr_today


def get_daily_index(selected_date: date, total_count: int) -> int:
    if total_count <= 0:
        return 0
    day_number = (selected_date - BASE_DATE).days
    return day_number % total_count


@app.get("/")
def home():
    return {"status": "online", "message": "Manevi Rehber API aktif!"}


@app.get("/api/v1/categories")
def get_categories():
    categories = [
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
    return {"status": "success", "data": categories}


@app.get("/api/v1/daily")
def get_daily_package(
    category: str = Query("sabir_metanet", description="Kategori ID"),
    target_date: Optional[str] = Query(None, description="Tarih (YYYY-MM-DD)"),
):
    parsed_date = parse_target_date(target_date)
    selected_date_str = parsed_date.strftime("%Y-%m-%d")

    try:
        response = (
            supabase.table("contents")
            .select("*")
            .eq("category_tag", category)
            .order("id")
            .execute()
        )
        rows = response.data or []

        culture_response = (
            supabase.table("daily_culture")
            .select("*")
            .order("id")
            .execute()
        )
        culture_rows = culture_response.data or []
    except Exception as e:
        raise HTTPException(
            status_code=500, detail=f"Veri tabanı bağlantı hatası: {str(e)}"
        )

    if not rows:
        raise HTTPException(
            status_code=404, detail=f"'{category}' kategorisinde içerik bulunamadı."
        )

    verses = [r for r in rows if r.get("type") == "verse"]
    hadiths = [r for r in rows if r.get("type") == "hadith"]
    prayers = [r for r in rows if r.get("type") == "prayer"]
    wisdoms = [r for r in rows if r.get("type") == "wisdom"]

    selected_verse = verses[get_daily_index(parsed_date, len(verses))] if verses else None
    selected_hadith = hadiths[get_daily_index(parsed_date, len(hadiths))] if hadiths else None
    selected_prayer = prayers[get_daily_index(parsed_date, len(prayers))] if prayers else None
    selected_wisdom = wisdoms[get_daily_index(parsed_date, len(wisdoms))] if wisdoms else None
    selected_culture = (
        culture_rows[get_daily_index(parsed_date, len(culture_rows))]
        if culture_rows
        else None
    )

    return {
        "date": selected_date_str,
        "category_id": category,
        "content": {
            "verse": {
                "text": (selected_verse.get("text") or "") if selected_verse else "",
                "source": (selected_verse.get("source") or "") if selected_verse else "",
            },
            "hadith": {
                "text": (selected_hadith.get("text") or "") if selected_hadith else "",
                "source": (selected_hadith.get("source") or "") if selected_hadith else "",
            },
            "prayer": {
                "text": (selected_prayer.get("text") or "") if selected_prayer else "",
                "source": (selected_prayer.get("source") or "") if selected_prayer else "",
            },
            "wisdom_quote": {
                "text": (selected_wisdom.get("text") or "") if selected_wisdom else "",
                "source": (selected_wisdom.get("source") or "") if selected_wisdom else "",
            },
            "culture": {
                "history_event": (selected_culture.get("history_event") or "") if selected_culture else "",
                "baby_name": (selected_culture.get("baby_name") or "") if selected_culture else "",
                "boy_name": (selected_culture.get("boy_name") or "") if selected_culture else "",
                "girl_name": (selected_culture.get("girl_name") or "") if selected_culture else "",
                "daily_menu": (selected_culture.get("daily_menu") or "") if selected_culture else "",
            },
        },
    }
