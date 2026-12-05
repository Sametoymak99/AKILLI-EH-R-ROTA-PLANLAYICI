from datetime import datetime, timedelta
import json
import math
import os

import pandas as pd
import requests
import streamlit as st
import streamlit.components.v1 as components

from r_planlayici_app import (
    Graf,
    baglantilari_kur,
    durak_ara,
    durak_arama_indeksi_olustur,
    rota_ara,
    secenekleri_olustur,
    unpack_edge,
    veri_oku,
)


# ====================================================================
# TARİFE VE ULAŞIM SABİTLERİ
# ====================================================================

FRONTEND_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "frontend")
STOPS_JS_PATH = os.path.join(FRONTEND_DIR, "stops_index.js")

_rotam_component = components.declare_component("rotam_istanbul", path=FRONTEND_DIR)

YOLCU_TARIFELERI = {
    "Tam": {
        "tam_ad": "Tam İstanbulkart",
        "ilk": 27.00,
        "aktarma": [19.33, 14.67, 9.68],
        "metrobus": 40.08,
        "marmaray": 44.27,
    },
    "Öğrenci": {
        "tam_ad": "Öğrenci İstanbulkart",
        "ilk": 13.18,
        "aktarma": [5.78, 5.46, 4.62],
        "metrobus": 13.18,
        "marmaray": 13.18,
    },
    "Öğretmen / 60+": {
        "tam_ad": "Sosyal İstanbulkart",
        "ilk": 19.33,
        "aktarma": [11.60, 8.80, 5.80],
        "metrobus": 21.98,
        "marmaray": 24.50,
    },
    "65+ Ücretsiz": {
        "tam_ad": "Ücretsiz Kart",
        "ilk": 0.0,
        "aktarma": [0.0, 0.0, 0.0],
        "metrobus": 0.0,
        "marmaray": 0.0,
    },
}

HAVA_KODU_ACIKLAMA = {
    0: ("☀️", "Açık"),
    1: ("🌤️", "Az Bulutlu"),
    2: ("⛅", "Parçalı"),
    3: ("☁️", "Kapalı"),
    45: ("🌫️", "Sisli"),
    48: ("🌫️", "Puslu"),
    51: ("🌦️", "Çisenti"),
    61: ("🌧️", "Yağmurlu"),
    63: ("🌧️", "Yağmurlu"),
    71: ("🌨️", "Karlı"),
    80: ("🌦️", "Sağanak"),
    95: ("⛈️", "Fırtına"),
}


# ====================================================================
# HAVA DURUMU, MESAFE VE ÜCRET MOTORU
# ====================================================================

@st.cache_data(ttl=900, show_spinner=False)
def get_weather():
    try:
        url = (
            "https://api.open-meteo.com/v1/forecast"
            "?latitude=41.0082&longitude=28.9784&current_weather=true"
        )
        response = requests.get(url, timeout=2.5)
        if response.status_code == 200:
            cw = response.json().get("current_weather", {})
            sicaklik = cw.get("temperature")
            kod = int(cw.get("weathercode", 1))
            ikon, durum = HAVA_KODU_ACIKLAMA.get(kod, ("🌤️", "İstanbul"))
            if sicaklik is not None:
                return f"{ikon} {sicaklik:.0f}°C · {durum}"
    except Exception:
        pass
    return "🌤️ İstanbul"


def haversine(lat1, lon1, lat2, lon2):
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (
        math.sin(dlat / 2) ** 2
        + math.cos(math.radians(lat1))
        * math.cos(math.radians(lat2))
        * math.sin(dlon / 2) ** 2
    )
    return R * (2 * math.atan2(math.sqrt(a), math.sqrt(1 - a)))


def _polyline_uzunlugu_km(coords):
    if not coords or len(coords) < 2:
        return 0.0
    return sum(haversine(a[0], a[1], b[0], b[1]) for a, b in zip(coords, coords[1:]))


def _hat_turu_duzelt(transport_type, line_name):
    ust = str(line_name or "").upper().strip()
    if ust.startswith("34") and (len(ust) == 2 or ust[2:].isalpha()):
        return "metrobus"
    if ust == "MARMARAY":
        return "metro"
    return transport_type


def get_transport_meta(t_type, line_name=""):
    line_name = str(line_name or "").upper().strip()
    t_type = _hat_turu_duzelt(t_type, line_name)

    if t_type == "ferry":
        kod = line_name if line_name and line_name != "FERRY" else "ŞH"
        etiket = f"Şehir Hatları ({line_name})" if line_name and line_name != "FERRY" else "Şehir Hatları Vapuru"
        return "⛴️", "#0284c7", etiket, kod

    if t_type == "metro":
        renk_tablosu = {
            "M1A": "#dc2626",
            "M1B": "#dc2626",
            "M2": "#16a34a",
            "M3": "#2563eb",
            "M4": "#db2777",
            "M5": "#7c3aed",
            "M6": "#b45309",
            "M7": "#ea580c",
            "M8": "#0d9488",
            "M9": "#e11d48",
        }
        if "MARMARAY" in line_name:
            return "🚆", "#1e293b", "Marmaray Banliyö", "MARMARAY"
        for kod, renk in renk_tablosu.items():
            if kod in line_name:
                return "🚇", renk, f"{line_name} Metro Hattı", line_name
        kod = line_name if line_name and line_name != "METRO" else "METRO"
        return "🚇", "#e11d48", f"Raylı Sistem ({kod})" if kod != "METRO" else "Metro / Raylı Sistem", kod

    if t_type == "walking":
        return "🚶", "#64748b", "Yürüyüş Bağlantısı", "YÜRÜYÜŞ"

    if t_type == "metrobus":
        kod = line_name if line_name and line_name != "METROBUS" else "34"
        return "🚍", "#d97706", f"Metrobüs ({kod})", kod

    kod = line_name if line_name and line_name != "BUS" else "İETT"
    etiket = f"İETT {line_name} Otobüsü" if kod != "İETT" else "İETT Otobüs"
    return "🚌", "#2563eb", etiket, kod


def _hat_oncelik_puani(hat):
    h = str(hat).upper()
    if h.startswith("34") and (len(h) == 2 or h[2:].isalpha()):
        return (0, len(h), h)
    if h == "MARMARAY" or (h.startswith("M") and len(h) <= 3):
        return (1, len(h), h)
    return (2, len(h), h)


def _tarife_coz(tarife_adi):
    if tarife_adi in YOLCU_TARIFELERI:
        return YOLCU_TARIFELERI[tarife_adi]
    for v in YOLCU_TARIFELERI.values():
        if v["tam_ad"] == tarife_adi:
            return v
    return YOLCU_TARIFELERI["Tam"]


def calculate_price_and_details(path_ids, duraklar, tarife_adi="Tam", kalkis_saati=None):
    if not path_ids or len(path_ids) < 2:
        return 0.0, [], 0.0, 0.0

    tarife = _tarife_coz(tarife_adi)

    ham_kenarlar = []
    for u, v in zip(path_ids, path_ids[1:]):
        node_u, node_v = duraklar[u], duraklar[v]
        edge = node_u.komsular.get(v)
        if not edge:
            continue
        sure, yogunluk, _, tur, hat_listesi, seg_coords = unpack_edge(edge)
        if tur == "walking":
            hat_kumesi = frozenset(["walking"])
        elif isinstance(hat_listesi, list) and hat_listesi:
            hat_kumesi = frozenset(str(x) for x in hat_listesi)
        elif hat_listesi:
            hat_kumesi = frozenset([str(hat_listesi)])
        else:
            hat_kumesi = frozenset([tur.upper()])

        coords = (
            [(node_u.lat, node_u.lon)] + list(seg_coords) + [(node_v.lat, node_v.lon)]
            if seg_coords
            else [(node_u.lat, node_u.lon), (node_v.lat, node_v.lon)]
        )
        mesafe_km = _polyline_uzunlugu_km(coords)
        if mesafe_km <= 0.001:
            mesafe_km = haversine(node_u.lat, node_u.lon, node_v.lat, node_v.lon) * 1.12

        ham_kenarlar.append(
            {
                "u": node_u,
                "v": node_v,
                "time": sure * yogunluk,
                "dist": mesafe_km,
                "tur": tur,
                "hat_kumesi": hat_kumesi,
                "coords": coords,
            }
        )

    if not ham_kenarlar:
        return 0.0, [], 0.0, 0.0

    ham_gruplar = []
    for k in ham_kenarlar:
        if k["tur"] == "walking":
            if ham_gruplar and ham_gruplar[-1]["tur"] == "walking":
                son = ham_gruplar[-1]
                son["v"] = k["v"]
                son["time"] += k["time"]
                son["dist"] += k["dist"]
                son["stops_count"] += 1
                if "Bilinmeyen" not in k["v"].ad:
                    son["passed_stops"].append(k["v"].ad)
                son["coords"].extend(k["coords"][1:])
            else:
                durak_list = [x.ad for x in (k["u"], k["v"]) if "Bilinmeyen" not in x.ad]
                ham_gruplar.append(
                    {
                        "u": k["u"],
                        "v": k["v"],
                        "tur": "walking",
                        "ortak_hatlar": frozenset(["walking"]),
                        "time": k["time"],
                        "dist": k["dist"],
                        "stops_count": 1,
                        "passed_stops": durak_list,
                        "coords": list(k["coords"]),
                    }
                )
        else:
            kesisim = (
                ham_gruplar[-1]["ortak_hatlar"] & k["hat_kumesi"]
                if (ham_gruplar and ham_gruplar[-1]["tur"] != "walking")
                else frozenset()
            )
            if kesisim:
                son = ham_gruplar[-1]
                son["v"] = k["v"]
                son["ortak_hatlar"] = kesisim
                son["time"] += k["time"]
                son["dist"] += k["dist"]
                son["stops_count"] += 1
                if "Bilinmeyen" not in k["v"].ad and (not son["passed_stops"] or son["passed_stops"][-1] != k["v"].ad):
                    son["passed_stops"].append(k["v"].ad)
                son["coords"].extend(k["coords"][1:])
            else:
                durak_list = [x.ad for x in (k["u"], k["v"]) if "Bilinmeyen" not in x.ad]
                ham_gruplar.append(
                    {
                        "u": k["u"],
                        "v": k["v"],
                        "tur": k["tur"],
                        "ortak_hatlar": k["hat_kumesi"],
                        "time": k["time"],
                        "dist": k["dist"],
                        "stops_count": 1,
                        "passed_stops": durak_list,
                        "coords": list(k["coords"]),
                    }
                )

    toplam_ucret = 0.0
    binilen_arac_sayisi = 0
    gecen_dk = 0.0
    bas_dt = kalkis_saati or datetime.now()
    grouped_steps = []

    for g in ham_gruplar:
        adim_bas = bas_dt + timedelta(minutes=gecen_dk)
        gecen_dk += g["time"]
        adim_bit = bas_dt + timedelta(minutes=gecen_dk)

        if g["tur"] == "walking":
            secilen_hat = "walking"
            gercek_tur = "walking"
            alternatif_hatlar = []
            ucret_etiketi = "Ücretsiz"
            adim_ucreti = 0.0
        else:
            sirali_hatlar = sorted(g["ortak_hatlar"], key=_hat_oncelik_puani)
            secilen_hat = sirali_hatlar[0]
            alternatif_hatlar = [h for h in sirali_hatlar[1:5] if h not in ("BUS", "METRO", "FERRY", "METROBUS")]
            gercek_tur = _hat_turu_duzelt(g["tur"], secilen_hat)

            if gercek_tur == "metrobus":
                adim_ucreti = tarife["metrobus"] if binilen_arac_sayisi == 0 else tarife["aktarma"][0]
                ucret_etiketi = "Ücretsiz" if adim_ucreti == 0 else (
                    f"{adim_ucreti:.2f} ₺" if binilen_arac_sayisi == 0 else f"{adim_ucreti:.2f} ₺ · Aktarma"
                )
            elif str(secilen_hat).upper() == "MARMARAY":
                adim_ucreti = tarife["marmaray"] if binilen_arac_sayisi == 0 else tarife["aktarma"][0]
                ucret_etiketi = "Ücretsiz" if adim_ucreti == 0 else (
                    f"{adim_ucreti:.2f} ₺" if binilen_arac_sayisi == 0 else f"{adim_ucreti:.2f} ₺ · Aktarma"
                )
            elif binilen_arac_sayisi == 0:
                adim_ucreti = tarife["ilk"]
                ucret_etiketi = "Ücretsiz" if adim_ucreti == 0 else f"{adim_ucreti:.2f} ₺"
            else:
                kademe = min(binilen_arac_sayisi - 1, len(tarife["aktarma"]) - 1)
                adim_ucreti = tarife["aktarma"][kademe]
                ucret_etiketi = "Ücretsiz" if adim_ucreti == 0 else f"{adim_ucreti:.2f} ₺ · {binilen_arac_sayisi}. Aktarma"

            toplam_ucret += adim_ucreti
            binilen_arac_sayisi += 1

        icon, color, tr_name, hat_kodu = get_transport_meta(gercek_tur, secilen_hat)

        # Koordinatları hafiflet (JSON serileştirme hızı için 5 ondalık basamak)
        hafif_coords = [[round(c[0], 5), round(c[1], 5)] for c in g["coords"]]

        grouped_steps.append(
            {
                "from": g["u"].ad,
                "to": g["v"].ad,
                "type_name": tr_name,
                "badge": hat_kodu,
                "raw_type": gercek_tur,
                "line": secilen_hat,
                "alt_lines": alternatif_hatlar,
                "icon": icon,
                "color": color,
                "time": round(g["time"], 2),
                "dist": round(g["dist"], 2),
                "price": round(adim_ucreti, 2),
                "price_label": ucret_etiketi,
                "stops_count": g["stops_count"],
                "passed_stops": g["passed_stops"],
                "path_coords": hafif_coords,
                "start_clock": adim_bas.strftime("%H:%M"),
                "end_clock": adim_bit.strftime("%H:%M"),
            }
        )

    return (
        round(toplam_ucret, 2),
        grouped_steps,
        round(sum(s["time"] for s in grouped_steps), 2),
        round(sum(s["dist"] for s in grouped_steps), 2),
    )


# ====================================================================
# ÖNBELLEK VE FRONTEND DURAK DİZİNİ ÜRETİCİ
# ====================================================================

def _stops_js_yaz(arama_indeksi):
    os.makedirs(FRONTEND_DIR, exist_ok=True)
    # Kompakt dizi formatı: [etiket, semt, lat, lon, ikon, hat_ozet, hat_tum_asc, hub_puani]
    kompakt = [
        [
            k["etiket"],
            k["semt"],
            k["lat"],
            k["lon"],
            k["kisa_ikon"],
            k["hat_ornekleri"],
            k["hat_tum_asc"],
            k["hub_puani"],
        ]
        for k in arama_indeksi
    ]
    icerik = "window.ROTAM_STOPS_RAW = " + json.dumps(kompakt, ensure_ascii=False, separators=(",", ":")) + ";\n"
    with open(STOPS_JS_PATH, "w", encoding="utf-8") as f:
        f.write(icerik)


@st.cache_resource(show_spinner="Rotam İstanbul ulaşım ağı yükleniyor...")
def get_cached_graph():
    duraklar = veri_oku("stops.csv")
    duraklar = baglantilari_kur(duraklar)
    durak_secenekleri, etiket_haritasi = secenekleri_olustur(duraklar)
    arama_indeksi = durak_arama_indeksi_olustur(duraklar, etiket_haritasi)
    _stops_js_yaz(arama_indeksi)
    return duraklar, durak_secenekleri, arama_indeksi


def get_cached_data():
    duraklar, durak_secenekleri, _ = get_cached_graph()
    return duraklar, durak_secenekleri


def tum_alternatifleri_hesapla(
    baslangic,
    hedef,
    duraklar,
    ara_durak=None,
    izinli_turler=None,
    max_yurume_dk=12.0,
    tarife_adi="Tam",
    kalkis_saati=None,
):
    modlar = [
        ("hizli", "⚡ En Hızlı"),
        ("aktarma", "🔄 En Az Aktarma"),
        ("dengeli", "⚖️ Dengeli"),
    ]

    bulunanlar = []
    gorulen_yollar = {}

    for mod_kodu, baslik in modlar:
        if ara_durak:
            yol1, s1, _, _ = rota_ara(baslangic, ara_durak, duraklar, mod=mod_kodu, izinli_turler=izinli_turler, max_yurume_dk=max_yurume_dk)
            yol2, s2, _, _ = rota_ara(ara_durak, hedef, duraklar, mod=mod_kodu, izinli_turler=izinli_turler, max_yurume_dk=max_yurume_dk)
            if s1 < 0 or s2 < 0 or not yol1 or not yol2:
                continue
            if yol1[-1] == yol2[0]:
                birlesik_yol = yol1 + yol2[1:]
            else:
                d_son, d_ilk = duraklar[yol1[-1]], duraklar[yol2[0]]
                if yol2[0] not in d_son.komsular:
                    ara_m = haversine(d_son.lat, d_son.lon, d_ilk.lat, d_ilk.lon) * 1000.0
                    d_son.komsular[yol2[0]] = (
                        max(ara_m / 80.0, 0.5),
                        1.0,
                        True,
                        "walking",
                        ["AKTARMA"],
                        [(d_son.lat, d_son.lon), (d_ilk.lat, d_ilk.lon)],
                    )
                birlesik_yol = yol1 + yol2
        else:
            birlesik_yol, s_top, _, _ = rota_ara(
                baslangic, hedef, duraklar, mod=mod_kodu, izinli_turler=izinli_turler, max_yurume_dk=max_yurume_dk
            )
            if s_top < 0 or not birlesik_yol:
                continue

        fiyat, detaylar, gercek_sure, mesafe_km = calculate_price_and_details(
            birlesik_yol, duraklar, tarife_adi=tarife_adi, kalkis_saati=kalkis_saati
        )
        if not detaylar:
            continue

        arac_adimlari = [s for s in detaylar if s["raw_type"] != "walking"]
        aktarma_sayisi = max(0, len(arac_adimlari) - 1)
        yurume_dk = sum(s["time"] for s in detaylar if s["raw_type"] == "walking")
        co2_kg = mesafe_km * 0.105

        imza = tuple((s["raw_type"], s["line"], s["from"], s["to"]) for s in detaylar)
        if imza in gorulen_yollar:
            bulunanlar[gorulen_yollar[imza]]["etiketler"].append(baslik)
            continue

        gorulen_yollar[imza] = len(bulunanlar)
        varis_dt = (kalkis_saati or datetime.now()) + timedelta(minutes=gercek_sure)

        bulunanlar.append(
            {
                "etiketler": [baslik],
                "sure": round(gercek_sure, 1),
                "fiyat": round(fiyat, 2),
                "detaylar": detaylar,
                "dist": round(mesafe_km, 2),
                "aktarma": aktarma_sayisi,
                "yurume_dk": round(yurume_dk, 1),
                "co2": round(co2_kg, 2),
                "varis_saati": varis_dt.strftime("%H:%M"),
            }
        )

    return bulunanlar


# ====================================================================
# YORUM KAYITLARI
# ====================================================================

COMMENTS_FILE = "comments.csv"


def load_comments():
    if not os.path.exists(COMMENTS_FILE):
        return []
    try:
        df = pd.read_csv(COMMENTS_FILE)
        return df.fillna("").to_dict("records")[::-1][:8]
    except Exception:
        return []


def save_comment(name, comment):
    new_data = {
        "name": str(name).strip()[:60],
        "comment": str(comment).strip()[:400],
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    df_new = pd.DataFrame([new_data])
    if not os.path.exists(COMMENTS_FILE):
        df_new.to_csv(COMMENTS_FILE, index=False)
    else:
        df_new.to_csv(COMMENTS_FILE, mode="a", header=False, index=False)


# ====================================================================
# TAM EKRAN STREAMLIT KABUĞU
# ====================================================================

def _en_iyi_durak(aranan, durak_secenekleri, arama_indeksi):
    if aranan in durak_secenekleri:
        return aranan
    sonuclar = durak_ara(aranan, arama_indeksi, limit=1)
    return sonuclar[0]["etiket"] if sonuclar else durak_secenekleri[0]


def main():
    st.set_page_config(
        page_title="Rotam İstanbul",
        layout="wide",
        page_icon="🧭",
        initial_sidebar_state="collapsed",
    )

    # Streamlit'in kendi çerçevesini tamamen görünmez yapıp tam ekran harita tuvali oluştur
    st.markdown(
        """
        <style>
        html, body, .stApp {
            margin: 0 !important;
            padding: 0 !important;
            overflow: hidden !important;
            height: 100vh !important;
            width: 100vw !important;
        }
        header[data-testid="stHeader"],
        div[data-testid="stToolbar"],
        div[data-testid="stDecoration"],
        section[data-testid="stSidebar"],
        button[data-testid="stSidebarCollapsedControl"],
        div[data-testid="collapsedControl"],
        footer {
            display: none !important;
        }
        .block-container {
            padding: 0 !important;
            margin: 0 !important;
            max-width: 100vw !important;
            height: 100vh !important;
        }
        iframe[title="app.rotam_istanbul"],
        div[data-testid="stCustomComponentV1"] iframe,
        .element-container iframe {
            position: fixed !important;
            inset: 0 !important;
            width: 100vw !important;
            height: 100vh !important;
            border: none !important;
            margin: 0 !important;
            padding: 0 !important;
            z-index: 9999 !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    raw_duraklar, durak_adlari, arama_indeksi = get_cached_graph()

    if "kapali_yollar" not in st.session_state:
        st.session_state.kapali_yollar = []
    if "yogunluklar" not in st.session_state:
        st.session_state.yogunluklar = {}
    if "aktif_baslangic" not in st.session_state:
        st.session_state.aktif_baslangic = _en_iyi_durak("Kadıköy", durak_adlari, arama_indeksi)
    if "aktif_hedef" not in st.session_state:
        st.session_state.aktif_hedef = _en_iyi_durak("Taksim", durak_adlari, arama_indeksi)
    if "aktif_via" not in st.session_state:
        st.session_state.aktif_via = None
    if "aktif_modlar" not in st.session_state:
        st.session_state.aktif_modlar = ["metro", "metrobus", "bus", "ferry"]
    if "aktif_yurume" not in st.session_state:
        st.session_state.aktif_yurume = 12.0
    if "son_islenen_ts" not in st.session_state:
        st.session_state.son_islenen_ts = None
    if "hata_mesaji" not in st.session_state:
        st.session_state.hata_mesaji = None

    # Trafik ve yol kapatma kurallarını uygula
    rota_grafi = Graf(raw_duraklar)
    rota_grafi.tum_degisiklikleri_sifirla()
    for k1, k2 in st.session_state.kapali_yollar:
        rota_grafi.yol_kapat(k1, k2)
    for (d1, d2), carpan in st.session_state.yogunluklar.items():
        rota_grafi.yogunluk_guncelle(d1, d2, carpan)

    # Mevcut rotayı hesapla
    hata = st.session_state.hata_mesaji
    st.session_state.hata_mesaji = None
    alternatifler = []

    if st.session_state.aktif_baslangic == st.session_state.aktif_hedef:
        hata = "Kalkış ve varış durağı aynı olamaz. Lütfen farklı bir durak seçin."
    else:
        alternatifler = tum_alternatifleri_hesapla(
            baslangic=st.session_state.aktif_baslangic,
            hedef=st.session_state.aktif_hedef,
            duraklar=raw_duraklar,
            ara_durak=st.session_state.aktif_via,
            izinli_turler=st.session_state.aktif_modlar,
            max_yurume_dk=st.session_state.aktif_yurume,
        )
        if not alternatifler and not hata:
            hata = "Seçilen ulaşım araçları ve yürüme süresiyle bu iki nokta arasında rota bulunamadı."

    sim_kurallari = [f"🚧 Kapalı: {a} ↔ {b}" for a, b in st.session_state.kapali_yollar] + [
        f"🚦 {v:.1f}x Yoğun: {a} ↔ {b}" for (a, b), v in st.session_state.yogunluklar.items()
    ]

    olay = _rotam_component(
        from_stop=st.session_state.aktif_baslangic,
        to_stop=st.session_state.aktif_hedef,
        via_stop=st.session_state.aktif_via,
        alternatives=alternatifler,
        weather=get_weather(),
        sim_rules=sim_kurallari,
        comments=load_comments(),
        error=hata,
        key="rotam_istanbul_ui",
        default=None,
    )

    if isinstance(olay, dict) and olay.get("_ts") != st.session_state.son_islenen_ts:
        st.session_state.son_islenen_ts = olay.get("_ts")
        aksiyon = olay.get("action")

        if olay.get("from"):
            st.session_state.aktif_baslangic = _en_iyi_durak(olay["from"], durak_adlari, arama_indeksi)
        if olay.get("to"):
            st.session_state.aktif_hedef = _en_iyi_durak(olay["to"], durak_adlari, arama_indeksi)
        st.session_state.aktif_via = (
            _en_iyi_durak(olay["via"], durak_adlari, arama_indeksi) if olay.get("via") else None
        )
        if olay.get("modes"):
            st.session_state.aktif_modlar = list(olay["modes"])
        if olay.get("maxWalk"):
            st.session_state.aktif_yurume = float(olay["maxWalk"])

        if aksiyon == "close_road":
            s1, s2 = olay.get("s1"), olay.get("s2")
            if s1 and s2 and rota_grafi.yol_kapat(s1, s2):
                if (s1, s2) not in st.session_state.kapali_yollar:
                    st.session_state.kapali_yollar.append((s1, s2))
            else:
                st.session_state.hata_mesaji = "Seçilen iki durak arasında doğrudan bağlantı bulunamadı."
        elif aksiyon == "set_traffic":
            s1, s2 = olay.get("s1"), olay.get("s2")
            carpan = float(olay.get("factor", 2.5))
            if s1 and s2 and rota_grafi.yogunluk_guncelle(s1, s2, carpan):
                st.session_state.yogunluklar[(s1, s2)] = carpan
            else:
                st.session_state.hata_mesaji = "Seçilen iki durak arasında doğrudan bağlantı bulunamadı."
        elif aksiyon == "reset_sim":
            st.session_state.kapali_yollar = []
            st.session_state.yogunluklar = {}
        elif aksiyon == "add_comment":
            ad = str(olay.get("name", "")).strip()
            yorum = str(olay.get("comment", "")).strip()
            if ad and yorum:
                save_comment(ad, yorum)

        st.rerun()


if __name__ == "__main__":
    main()