"""Türkiye'nin 81 ili.

Anahtar: URL'de kullanılan sade kısa ad (slug, Türkçe karakter yok).
Değer: (ekranda gösterilecek ad, Aladhan'a gönderilecek ad).

VARSAYIM: Aladhan, şehir adını kendi coğrafi kodlama servisinde arıyor.
İl merkezlerinin çoğu sorunsuz bulunur, ama yayından önce check_cities.py
ile 81 ilin hepsinin doğru konuma (ve UTC+3 saat dilimine) düştüğü bir kez
kontrol edilmeli. Yanlış düşen olursa o il için `COORD_OVERRIDES` içine
enlem/boylam eklenir.
"""

CITIES: dict[str, tuple[str, str]] = {
    "adana": ("Adana", "Adana"),
    "adiyaman": ("Adıyaman", "Adiyaman"),
    "afyonkarahisar": ("Afyonkarahisar", "Afyonkarahisar"),
    "agri": ("Ağrı", "Agri"),
    "aksaray": ("Aksaray", "Aksaray"),
    "amasya": ("Amasya", "Amasya"),
    "ankara": ("Ankara", "Ankara"),
    "antalya": ("Antalya", "Antalya"),
    "ardahan": ("Ardahan", "Ardahan"),
    "artvin": ("Artvin", "Artvin"),
    "aydin": ("Aydın", "Aydin"),
    "balikesir": ("Balıkesir", "Balikesir"),
    "bartin": ("Bartın", "Bartin"),
    "batman": ("Batman", "Batman"),
    "bayburt": ("Bayburt", "Bayburt"),
    "bilecik": ("Bilecik", "Bilecik"),
    "bingol": ("Bingöl", "Bingol"),
    "bitlis": ("Bitlis", "Bitlis"),
    "bolu": ("Bolu", "Bolu"),
    "burdur": ("Burdur", "Burdur"),
    "bursa": ("Bursa", "Bursa"),
    "canakkale": ("Çanakkale", "Canakkale"),
    "cankiri": ("Çankırı", "Cankiri"),
    "corum": ("Çorum", "Corum"),
    "denizli": ("Denizli", "Denizli"),
    "diyarbakir": ("Diyarbakır", "Diyarbakir"),
    "duzce": ("Düzce", "Duzce"),
    "edirne": ("Edirne", "Edirne"),
    "elazig": ("Elazığ", "Elazig"),
    "erzincan": ("Erzincan", "Erzincan"),
    "erzurum": ("Erzurum", "Erzurum"),
    "eskisehir": ("Eskişehir", "Eskisehir"),
    "gaziantep": ("Gaziantep", "Gaziantep"),
    "giresun": ("Giresun", "Giresun"),
    "gumushane": ("Gümüşhane", "Gumushane"),
    "hakkari": ("Hakkâri", "Hakkari"),
    "hatay": ("Hatay", "Antakya"),
    "igdir": ("Iğdır", "Igdir"),
    "isparta": ("Isparta", "Isparta"),
    "istanbul": ("İstanbul", "Istanbul"),
    "izmir": ("İzmir", "Izmir"),
    "kahramanmaras": ("Kahramanmaraş", "Kahramanmaras"),
    "karabuk": ("Karabük", "Karabuk"),
    "karaman": ("Karaman", "Karaman"),
    "kars": ("Kars", "Kars"),
    "kastamonu": ("Kastamonu", "Kastamonu"),
    "kayseri": ("Kayseri", "Kayseri"),
    "kilis": ("Kilis", "Kilis"),
    "kirikkale": ("Kırıkkale", "Kirikkale"),
    "kirklareli": ("Kırklareli", "Kirklareli"),
    "kirsehir": ("Kırşehir", "Kirsehir"),
    "kocaeli": ("Kocaeli", "Izmit"),
    "konya": ("Konya", "Konya"),
    "kutahya": ("Kütahya", "Kutahya"),
    "malatya": ("Malatya", "Malatya"),
    "manisa": ("Manisa", "Manisa"),
    "mardin": ("Mardin", "Mardin"),
    "mersin": ("Mersin", "Mersin"),
    "mugla": ("Muğla", "Mugla"),
    "mus": ("Muş", "Mus"),
    "nevsehir": ("Nevşehir", "Nevsehir"),
    "nigde": ("Niğde", "Nigde"),
    "ordu": ("Ordu", "Ordu"),
    "osmaniye": ("Osmaniye", "Osmaniye"),
    "rize": ("Rize", "Rize"),
    "sakarya": ("Sakarya", "Adapazari"),
    "samsun": ("Samsun", "Samsun"),
    "sanliurfa": ("Şanlıurfa", "Sanliurfa"),
    "siirt": ("Siirt", "Siirt"),
    "sinop": ("Sinop", "Sinop"),
    "sirnak": ("Şırnak", "Sirnak"),
    "sivas": ("Sivas", "Sivas"),
    "tekirdag": ("Tekirdağ", "Tekirdag"),
    "tokat": ("Tokat", "Tokat"),
    "trabzon": ("Trabzon", "Trabzon"),
    "tunceli": ("Tunceli", "Tunceli"),
    "usak": ("Uşak", "Usak"),
    "van": ("Van", "Van"),
    "yalova": ("Yalova", "Yalova"),
    "yozgat": ("Yozgat", "Yozgat"),
    "zonguldak": ("Zonguldak", "Zonguldak"),
}

# Coğrafi kodlamada yanlış yere düşen il olursa buraya (enlem, boylam) eklenir.
# Bu durumda Aladhan'ın şehir adıyla değil koordinatla çalışan uç noktası kullanılır.
COORD_OVERRIDES: dict[str, tuple[float, float]] = {
    # Aladhan "Aksaray" adını ilin dışında bir yere yerleştiriyor; vakitler Diyanet
    # takviminden 4-6 dk erken çıkıyordu (24.12.2026). İl merkezi koordinatıyla birebir tutuyor.
    "aksaray": (38.3687, 34.0370),
}

assert len(CITIES) == 81, len(CITIES)
