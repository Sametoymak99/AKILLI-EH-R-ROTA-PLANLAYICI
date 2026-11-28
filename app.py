from datetime import datetime, timedelta
import html
import math
import os
import random

import folium
import pandas as pd
import requests
import streamlit as st
from streamlit_folium import st_folium

from r_planlayici_app import (
    Graf,
    baglantilari_kur,
    cok_kriterli_rota_bul,
    en_az_aktarma_bul,
    en_kisa_sure_bul,
    en_yakin_duraklar,
    rota_ara,
    secenekleri_olustur,
    tr_lower,
    unpack_edge,
    veri_oku,
)


# ====================================================================
# TARİFE VE ULAŞIM METAVERİSİ
# ====================================================================

YOLCU_TARIFELERI = {
    "Tam İstanbulkart": {
        "ilk": 27.00,
        "aktarma": [19.33, 14.67, 9.68],
        "metrobus": 40.08,
        "marmaray": 44.27,
    },
    "Öğrenci": {
        "ilk": 13.18,
        "aktarma": [5.78, 5.46, 4.62],
        "metrobus": 13.18,
        "marmaray": 13.18,
    },
    "Öğretmen / 60+": {
        "ilk": 19.33,
        "aktarma": [11.60, 8.80, 5.80],
        "metrobus": 21.98,
        "marmaray": 24.50,
    },
    "Ücretsiz (65+ / Engelli)": {
        "ilk": 0.0,
        "aktarma": [0.0, 0.0, 0.0],
        "metrobus": 0.0,
        "marmaray": 0.0,
    },
}

POPULER_ROTALAR = [
    ("Kadıköy → Taksim", "Kadıköy", "Taksim"),
    ("Mecidiyeköy → Söğütlüçeşme", "Mecidiyeköy", "Söğütlüçeşme"),
    ("Üsküdar → Çekmeköy", "Üsküdar", "Çekmeköy"),
    ("Beşiktaş → Kadıköy", "Beşiktaş", "Kadıköy"),
    ("Kadıköy → Sabiha Gökçen", "Kadıköy", "SABİHA GÖKÇEN HAVALİMANI (Pendik/Kurtköy)"),
    ("Yenikapı → Atatürk Havalimanı", "Yenikapı", "Atatürk Havalimanı"),
]

ANA_MERKEZLER = [
    ("Kadıköy", 40.9917, 29.0230, "M4 · Vapur · Otobüs"),
    ("Üsküdar", 41.0260, 29.0155, "M5 · Marmaray · Vapur"),
    ("Taksim", 41.0370, 28.9850, "M2 · F1 · Otobüs"),
    ("Beşiktaş", 41.0422, 29.0067, "M7 · Vapur · Otobüs"),
    ("Yenikapı", 41.0048, 28.9522, "M1 · M2 · Marmaray"),
    ("Mecidiyeköy", 41.0668, 28.9958, "M2 · M7 · Metrobüs"),
    ("Söğütlüçeşme", 40.9908, 29.0378, "Metrobüs · Marmaray"),
    ("Bostancı", 40.9535, 29.0955, "M4 · M8 · Marmaray · Vapur"),
    ("Bakırköy", 40.9801, 28.8722, "M1A · M3 · Marmaray"),
    ("Sabiha Gökçen Havalimanı", 40.9086, 29.3146, "M4 · Havabüs / İETT"),
]

HAVA_KODU_ACIKLAMA = {
    0: ("☀️", "Açık"),
    1: ("🌤️", "Az Bulutlu"),
    2: ("⛅", "Parçalı Bulutlu"),
    3: ("☁️", "Kapalı"),
    45: ("🌫️", "Sisli"),
    48: ("🌫️", "Puslu"),
    51: ("🌦️", "Çisenti"),
    61: ("🌧️", "Yağmurlu"),
    63: ("🌧️", "Kuvvetli Yağmur"),
    71: ("🌨️", "Kar Yağışlı"),
    80: ("🌦️", "Sağanak"),
    95: ("⛈️", "Gök Gürültülü"),
}


# ====================================================================
# YARDIMCI FONKSİYONLAR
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
    R = 6371.0  # km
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
    toplam = 0.0
    for (lat1, lon1), (lat2, lon2) in zip(coords, coords[1:]):
        toplam += haversine(lat1, lon1, lat2, lon2)
    return toplam


def _hat_turu_duzelt(transport_type, line_name):
    """34 kodlu hatlar ortak otobüs kenarında bile geçse her zaman metrobüstür."""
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
        etiket = f"Şehir Hatları ({line_name})" if line_name and line_name != "FERRY" else "Şehir Hatları Vapuru"
        return "⛴️", "#0369a1", etiket, "VAPUR"

    if t_type == "metro":
        renk_tablosu = {
            "M1A": "#dc2626",
            "M1B": "#dc2626",
            "M2": "#15803d",
            "M3": "#1d4ed8",
            "M4": "#be185d",
            "M5": "#6d28d9",
            "M6": "#b45309",
            "M7": "#c2410c",
            "M8": "#0f766e",
            "M9": "#be123c",
        }
        if "MARMARAY" in line_name:
            return "🚆", "#1e293b", "Marmaray Banliyö", "MARMARAY"
        for kod, renk in renk_tablosu.items():
            if kod in line_name:
                return "🚇", renk, f"{line_name} Metrosu", "METRO"
        if line_name and line_name != "METRO":
            return "🚇", "#be123c", f"Raylı Sistem ({line_name})", "RAYLI"
        return "🚇", "#be123c", "Metro / Raylı Sistem", "METRO"

    if t_type == "walking":
        return "🚶", "#d97706", "Yürüyüş Bağlantısı", "YÜRÜYÜŞ"

    if t_type == "metrobus":
        etiket = f"Metrobüs ({line_name})" if line_name and line_name != "METROBUS" else "Metrobüs"
        return "🚍", "#b45309", etiket, "METROBÜS"

    etiket = f"İETT {line_name}" if line_name and line_name != "BUS" else "İETT Otobüs"
    return "🚌", "#0f766e", etiket, "OTOBÜS"


def _hat_oncelik_puani(hat):
    """Çok hatlı koridorda en anlamlı hattı (Metrobüs > Metro > Kısa ana hat kodu) öne alır."""
    h = str(hat).upper()
    if h.startswith("34") and (len(h) == 2 or h[2:].isalpha()):
        return (0, len(h), h)
    if h == "MARMARAY" or (h.startswith("M") and len(h) <= 3):
        return (1, len(h), h)
    return (2, len(h), h)


def calculate_price_and_details(path_ids, duraklar, tarife_adi="Tam İstanbulkart", kalkis_saati=None):
    """
    Rota düğüm listesini (path_ids) kesintisiz hat kesişimiyle adımlara ayırır,
    seçilen İstanbulkart tarifesine göre ücreti, süreyi ve gerçek yol mesafesini hesaplar.
    """
    if not path_ids or len(path_ids) < 2:
        return 0.0, [], 0.0, 0.0

    tarife = YOLCU_TARIFELERI.get(tarife_adi, YOLCU_TARIFELERI["Tam İstanbulkart"])

    # 1. Ham kenarları çıkar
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

    # 2. Ortak hat kümesi kesişimiyle ardışık kenarları grupla
    # (Örn: 34U metrobüsü otobüslerle ortak bir duraktan geçerken bölünmez!)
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
                        "tum_hatlar": frozenset(["walking"]),
                        "time": k["time"],
                        "dist": k["dist"],
                        "stops_count": 1,
                        "passed_stops": durak_list,
                        "coords": list(k["coords"]),
                    }
                )
        else:
            if ham_gruplar and ham_gruplar[-1]["tur"] != "walking":
                kesisim = ham_gruplar[-1]["ortak_hatlar"] & k["hat_kumesi"]
            else:
                kesisim = frozenset()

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
                        "tum_hatlar": k["hat_kumesi"],
                        "time": k["time"],
                        "dist": k["dist"],
                        "stops_count": 1,
                        "passed_stops": durak_list,
                        "coords": list(k["coords"]),
                    }
                )

    # 3. Ücretlendirme, hat adı seçimi ve saat damgaları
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
                ucret_etiketi = f"{adim_ucreti:.2f} ₺" if binilen_arac_sayisi == 0 else f"{adim_ucreti:.2f} ₺ (Aktarma)"
            elif str(secilen_hat).upper() == "MARMARAY":
                adim_ucreti = tarife["marmaray"] if binilen_arac_sayisi == 0 else tarife["aktarma"][0]
                ucret_etiketi = f"{adim_ucreti:.2f} ₺" if binilen_arac_sayisi == 0 else f"{adim_ucreti:.2f} ₺ (Aktarma)"
            elif binilen_arac_sayisi == 0:
                adim_ucreti = tarife["ilk"]
                ucret_etiketi = "Ücretsiz" if adim_ucreti == 0 else f"{adim_ucreti:.2f} ₺"
            else:
                kademe = min(binilen_arac_sayisi - 1, len(tarife["aktarma"]) - 1)
                adim_ucreti = tarife["aktarma"][kademe]
                ucret_etiketi = "Ücretsiz" if adim_ucreti == 0 else f"{adim_ucreti:.2f} ₺ ({binilen_arac_sayisi}. Aktarma)"

            toplam_ucret += adim_ucreti
            binilen_arac_sayisi += 1

        icon, color, tr_name, rozet = get_transport_meta(gercek_tur, secilen_hat)

        grouped_steps.append(
            {
                "from": g["u"].ad,
                "to": g["v"].ad,
                "type_name": tr_name,
                "badge": rozet,
                "raw_type": gercek_tur,
                "line": secilen_hat,
                "alt_lines": alternatif_hatlar,
                "icon": icon,
                "color": color,
                "time": g["time"],
                "dist": g["dist"],
                "price": adim_ucreti,
                "price_label": ucret_etiketi,
                "stops_count": g["stops_count"],
                "passed_stops": g["passed_stops"],
                "path_coords": g["coords"],
                "start_clock": adim_bas.strftime("%H:%M"),
                "end_clock": adim_bit.strftime("%H:%M"),
            }
        )

    toplam_sure = sum(s["time"] for s in grouped_steps)
    toplam_mesafe = sum(s["dist"] for s in grouped_steps)
    return toplam_ucret, grouped_steps, toplam_sure, toplam_mesafe


# ====================================================================
# HARİTA OLUŞTURUCULAR
# ====================================================================

def draw_advanced_route_map(grouped_details, secili_tik=None):
    """Seçili rotayı çok renkli katmanlarla çizer ve otomatik olarak rotaya odaklanır."""
    if not grouped_details:
        return None

    all_points = [pt for seg in grouped_details for pt in seg["path_coords"]]
    if not all_points:
        return None

    avg_lat = sum(p[0] for p in all_points) / len(all_points)
    avg_lon = sum(p[1] for p in all_points) / len(all_points)

    m = folium.Map(location=[avg_lat, avg_lon], zoom_start=12, tiles="OpenStreetMap", control_scale=True)
    folium.TileLayer(
        tiles="https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png",
        attr="&copy; OpenStreetMap &copy; CARTO",
        name="Sade Harita (Açık)",
    ).add_to(m)
    folium.TileLayer(
        tiles="https://mt0.google.com/vt/lyrs=m,traffic&hl=tr&x={x}&y={y}&z={z}",
        attr="Google Traffic",
        name="Canlı Trafik Katmanı",
        overlay=True,
        show=False,
        control=True,
    ).add_to(m)

    for idx, seg in enumerate(grouped_details):
        points = seg["path_coords"]
        color = seg["color"]
        is_walking = seg.get("raw_type") == "walking"

        # Dış beyaz kontur (harita üzerinde okunabilirliği çok artırır)
        if not is_walking:
            folium.PolyLine(
                points,
                color="#ffffff",
                weight=10,
                opacity=0.85,
                line_join="round",
                line_cap="round",
            ).add_to(m)

        folium.PolyLine(
            points,
            color=color,
            weight=6 if not is_walking else 4,
            opacity=0.92,
            line_join="round",
            line_cap="round",
            dash_array="8, 10" if is_walking else None,
            tooltip=f"{seg['icon']} {seg['type_name']} · {seg['time']:.0f} dk ({seg['dist']:.1f} km)",
        ).add_to(m)

        if idx > 0:
            folium.CircleMarker(
                location=points[0],
                radius=7,
                color=color,
                weight=3,
                fill=True,
                fill_color="#ffffff",
                fill_opacity=1.0,
                tooltip=f"Aktarma / Geçiş: {seg['from']}",
                popup=folium.Popup(f"<b>{html.escape(seg['from'])}</b><br>{html.escape(seg['type_name'])}", max_width=240),
            ).add_to(m)

    first_seg = grouped_details[0]
    folium.Marker(
        location=first_seg["path_coords"][0],
        tooltip=f"Başlangıç: {first_seg['from']}",
        popup=folium.Popup(f"<b>Başlangıç</b><br>{html.escape(first_seg['from'])}", max_width=240),
        icon=folium.Icon(color="green", icon="play", prefix="fa"),
    ).add_to(m)

    last_seg = grouped_details[-1]
    folium.Marker(
        location=last_seg["path_coords"][-1],
        tooltip=f"Varış: {last_seg['to']}",
        popup=folium.Popup(f"<b>Varış Noktası</b><br>{html.escape(last_seg['to'])}", max_width=240),
        icon=folium.Icon(color="red", icon="flag-checkered", prefix="fa"),
    ).add_to(m)

    if secili_tik:
        folium.CircleMarker(
            location=secili_tik,
            radius=8,
            color="#0f766e",
            fill=True,
            fill_color="#14b8a6",
            fill_opacity=0.8,
            tooltip="Seçilen Konum",
        ).add_to(m)

    lats = [p[0] for p in all_points]
    lons = [p[1] for p in all_points]
    if max(lats) - min(lats) > 0.001 or max(lons) - min(lons) > 0.001:
        m.fit_bounds([[min(lats), min(lons)], [max(lats), max(lons)]], padding=(36, 36))

    folium.LayerControl(collapsed=True).add_to(m)
    return m


def draw_overview_map(secili_tik=None):
    """Henüz rota aranmamışken ana ekranda gösterilen etkileşimli İstanbul ulaşım haritası."""
    m = folium.Map(location=[41.015, 29.015], zoom_start=11, tiles="OpenStreetMap", control_scale=True)
    folium.TileLayer(
        tiles="https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png",
        attr="&copy; OpenStreetMap &copy; CARTO",
        name="Sade Harita (Açık)",
    ).add_to(m)

    for ad, lat, lon, hatlar in ANA_MERKEZLER:
        folium.CircleMarker(
            location=[lat, lon],
            radius=7,
            color="#0f5c56",
            weight=2,
            fill=True,
            fill_color="#14b8a6",
            fill_opacity=0.85,
            tooltip=f"📍 {ad} ({hatlar}) — Seçmek için tıklayın",
            popup=folium.Popup(f"<b>{ad}</b><br><small>{hatlar}</small>", max_width=220),
        ).add_to(m)

    if secili_tik:
        folium.Marker(
            location=secili_tik,
            tooltip="Tıkladığınız Nokta",
            icon=folium.Icon(color="teal", icon="crosshairs", prefix="fa"),
        ).add_to(m)

    folium.LayerControl(collapsed=True).add_to(m)
    return m


# ====================================================================
# VERİ ÖNBELLEĞİ VE ROTA PAKETLEYİCİ
# ====================================================================

@st.cache_resource(show_spinner="İstanbul ulaşım ağı (Metro, Metrobüs, İETT, Şehir Hatları) hazırlanıyor...")
def get_cached_graph():
    duraklar = veri_oku("stops.csv")
    duraklar = baglantilari_kur(duraklar)
    durak_secenekleri, etiket_haritasi = secenekleri_olustur(duraklar)

    hat_sayisi = set()
    bagli_durak = 0
    for d in duraklar.values():
        if d.komsular:
            bagli_durak += 1
        for val in d.komsular.values():
            tur = val[3] if len(val) > 3 else "bus"
            if tur != "walking":
                for h in (val[4] if len(val) > 4 and isinstance(val[4], list) else []):
                    hat_sayisi.add(h)

    istatistik = {
        "toplam_durak": bagli_durak,
        "secenek_sayisi": len(durak_secenekleri),
        "hat_sayisi": len(hat_sayisi),
    }
    return duraklar, durak_secenekleri, etiket_haritasi, istatistik


def get_cached_data():
    """Geriye dönük uyumluluk için korunur."""
    duraklar, durak_secenekleri, _, _ = get_cached_graph()
    return duraklar, durak_secenekleri


def _tek_etap_hesapla(bas, hed, duraklar, mod, izinli_turler, max_yurume_dk):
    return rota_ara(
        bas,
        hed,
        duraklar,
        mod=mod,
        izinli_turler=izinli_turler,
        max_yurume_dk=max_yurume_dk,
    )


def tum_alternatifleri_hesapla(
    baslangic,
    hedef,
    duraklar,
    ara_durak=None,
    izinli_turler=None,
    max_yurume_dk=12.0,
    tarife_adi="Tam İstanbulkart",
    kalkis_saati=None,
):
    """
    En Hızlı, En Az Aktarma ve Dengeli modların üçünü de çalıştırır;
    aynı güzergâhı üretenleri tek kartta birleştirir.
    """
    modlar = [
        ("hizli", "⚡ En Hızlı", "Süreyi en aza indirir"),
        ("aktarma", "🔄 En Az Aktarma", "Hat değişimini en aza indirir"),
        ("dengeli", "⚖️ Dengeli", "Süre ve aktarma dengesi"),
    ]

    bulunanlar = []
    gorulen_yollar = {}

    for mod_kodu, baslik, aciklama in modlar:
        if ara_durak:
            yol1, s1, a1, _ = _tek_etap_hesapla(baslangic, ara_durak, duraklar, mod_kodu, izinli_turler, max_yurume_dk)
            yol2, s2, a2, _ = _tek_etap_hesapla(ara_durak, hedef, duraklar, mod_kodu, izinli_turler, max_yurume_dk)
            if s1 < 0 or s2 < 0 or not yol1 or not yol2:
                continue
            # İki etabı birleştir (ara durak iki kez yazılmasın; farklı bileşenlerse yürüme kenarı kontrolü)
            if yol1[-1] == yol2[0]:
                birlesik_yol = yol1 + yol2[1:]
            else:
                # Ara durağın farklı peronları arasındaysa geçici yürüyüş bağlantısı yoksa ekle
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
            birlesik_yol, s_top, _, _ = _tek_etap_hesapla(baslangic, hedef, duraklar, mod_kodu, izinli_turler, max_yurume_dk)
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
        yurume_km = sum(s["dist"] for s in detaylar if s["raw_type"] == "walking")
        co2_kg = mesafe_km * 0.105  # Özel araç (~145g/km) vs elektrikli/toplu ulaşım (~40g/km)
        kalori = yurume_km * 55.0

        imza = tuple((s["raw_type"], s["line"], s["from"], s["to"]) for s in detaylar)
        if imza in gorulen_yollar:
            mevcut = bulunanlar[gorulen_yollar[imza]]
            mevcut["etiketler"].append(baslik)
            mevcut["modlar"].append(mod_kodu)
            continue

        gorulen_yollar[imza] = len(bulunanlar)
        varis_dt = (kalkis_saati or datetime.now()) + timedelta(minutes=gercek_sure)
        bulunanlar.append(
            {
                "modlar": [mod_kodu],
                "etiketler": [baslik],
                "aciklama": aciklama,
                "rota": birlesik_yol,
                "sure": gercek_sure,
                "fiyat": fiyat,
                "detaylar": detaylar,
                "dist": mesafe_km,
                "aktarma": aktarma_sayisi,
                "yurume_dk": yurume_dk,
                "co2": co2_kg,
                "kalori": kalori,
                "varis_saati": varis_dt.strftime("%H:%M"),
            }
        )

    return bulunanlar


def yol_tarifi_metni_uret(baslangic, hedef, secili_rota, tarife_adi):
    satirlar = [
        "AKILLI ŞEHİR ROTA PLANLAYICI — YOL TARİFİ",
        "=" * 48,
        f"Başlangıç : {baslangic}",
        f"Varış     : {hedef}",
        f"Kart Tipi : {tarife_adi}",
        f"Süre      : {secili_rota['sure']:.0f} dk (Tahmini Varış: {secili_rota['varis_saati']})",
        f"Mesafe    : {secili_rota['dist']:.1f} km | Aktarma: {secili_rota['aktarma']} | Tutar: {secili_rota['fiyat']:.2f} ₺",
        f"CO2 Kazanç: {secili_rota['co2']:.2f} kg",
        "-" * 48,
    ]
    for i, s in enumerate(secili_rota["detaylar"], 1):
        satirlar.append(
            f"{i}. [{s['start_clock']} - {s['end_clock']}] {s['type_name']}: "
            f"{s['from']} -> {s['to']} ({s['stops_count']} durak, {s['time']:.0f} dk, {s['price_label']})"
        )
    return "\n".join(satirlar)


# ====================================================================
# YORUM SİSTEMİ
# ====================================================================

COMMENTS_FILE = "comments.csv"


def load_comments():
    if not os.path.exists(COMMENTS_FILE):
        return []
    try:
        df = pd.read_csv(COMMENTS_FILE)
        return df.fillna("").to_dict("records")[::-1]
    except Exception:
        return []


def save_comment(name, comment):
    temiz_ad = str(name).strip()[:60]
    temiz_yorum = str(comment).strip()[:400]
    new_data = {
        "name": temiz_ad,
        "comment": temiz_yorum,
        "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }
    df_new = pd.DataFrame([new_data])
    if not os.path.exists(COMMENTS_FILE):
        df_new.to_csv(COMMENTS_FILE, index=False)
    else:
        df_new.to_csv(COMMENTS_FILE, mode="a", header=False, index=False)


# ====================================================================
# TASARIM SİSTEMİ (VANILLA CSS)
# ====================================================================

def inject_styles():
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&family=JetBrains+Mono:wght@500;600&display=swap');

        :root {
            --bg-canvas: #f6f8fa;
            --bg-surface: #ffffff;
            --bg-subtle: #f1f5f9;
            --ink-strong: #0f172a;
            --ink-body: #334155;
            --ink-muted: #64748b;
            --brand-deep: #0b4f4a;
            --brand-main: #0f766e;
            --brand-soft: #e6f4f1;
            --line-hairline: #e2e8f0;
            --radius-lg: 18px;
            --radius-md: 12px;
            --shadow-soft: 0 2px 8px rgba(15, 23, 42, 0.04), 0 1px 2px rgba(15, 23, 42, 0.03);
            --shadow-elevated: 0 12px 28px -6px rgba(11, 79, 74, 0.14);
        }

        html, body, [class*="css"] {
            font-family: 'Plus Jakarta Sans', -apple-system, BlinkMacSystemFont, sans-serif;
            color: var(--ink-strong);
        }

        .stApp {
            background-color: var(--bg-canvas);
        }

        .block-container {
            padding-top: 1.5rem !important;
            padding-bottom: 3rem !important;
            max-width: 1320px !important;
        }

        section[data-testid="stSidebar"] {
            background-color: var(--bg-surface);
            border-right: 1px solid var(--line-hairline);
        }

        /* Üst Başlık */
        .hero-bar {
            background: linear-gradient(125deg, #093835 0%, #0f625c 62%, #137a72 100%);
            border-radius: 20px;
            padding: 26px 32px;
            color: #ffffff;
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            justify-content: space-between;
            gap: 18px;
            margin-bottom: 18px;
            box-shadow: var(--shadow-elevated);
        }
        .hero-bar h1 {
            font-size: 1.75rem;
            font-weight: 800;
            letter-spacing: -0.025em;
            margin: 0 0 4px 0;
            color: #ffffff !important;
        }
        .hero-sub {
            font-size: 0.95rem;
            color: rgba(255, 255, 255, 0.84);
            margin: 0;
        }
        .hero-chips {
            display: flex;
            flex-wrap: wrap;
            gap: 8px;
            align-items: center;
        }
        .hero-chip {
            background: rgba(255, 255, 255, 0.13);
            border: 1px solid rgba(255, 255, 255, 0.2);
            padding: 7px 13px;
            border-radius: 999px;
            font-size: 0.82rem;
            font-weight: 600;
            color: #f8fafc;
            backdrop-filter: blur(6px);
            white-space: nowrap;
        }

        /* Metrik Kartları */
        .kpi-grid {
            display: grid;
            grid-template-columns: repeat(auto-fit, minmax(165px, 1fr));
            gap: 12px;
            margin: 14px 0 18px 0;
        }
        .kpi-card {
            background: var(--bg-surface);
            border: 1px solid var(--line-hairline);
            border-radius: var(--radius-md);
            padding: 16px 18px;
            box-shadow: var(--shadow-soft);
            transition: transform 0.16s ease, box-shadow 0.16s ease;
        }
        .kpi-card:hover {
            transform: translateY(-2px);
            box-shadow: 0 8px 18px rgba(15, 23, 42, 0.06);
        }
        .kpi-label {
            font-size: 0.72rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: var(--ink-muted);
            margin-bottom: 6px;
        }
        .kpi-val {
            font-size: 1.45rem;
            font-weight: 800;
            letter-spacing: -0.02em;
            color: var(--ink-strong);
            line-height: 1.15;
        }
        .kpi-sub {
            font-size: 0.78rem;
            color: var(--ink-muted);
            margin-top: 4px;
        }
        .kpi-eco {
            background: #f2fbf7;
            border-color: #ccebd9;
        }
        .kpi-eco .kpi-val {
            color: #146c43;
        }

        /* Zaman Çizelgesi (Adım Kartları) */
        .step-wrapper {
            position: relative;
            padding-left: 26px;
            margin-bottom: 12px;
        }
        .step-wrapper::before {
            content: "";
            position: absolute;
            left: 9px;
            top: 26px;
            bottom: -14px;
            width: 2px;
            background: #cbd5e1;
        }
        .step-wrapper.last-step::before {
            display: none;
        }
        .step-dot {
            position: absolute;
            left: 2px;
            top: 20px;
            width: 16px;
            height: 16px;
            border-radius: 50%;
            border: 3px solid #ffffff;
            box-shadow: 0 0 0 1px #cbd5e1;
        }
        .step-card {
            background: var(--bg-surface);
            border: 1px solid var(--line-hairline);
            border-radius: 14px;
            padding: 15px 18px;
            box-shadow: var(--shadow-soft);
        }
        .step-top {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
            flex-wrap: wrap;
            margin-bottom: 6px;
        }
        .step-badge {
            display: inline-flex;
            align-items: center;
            gap: 5px;
            padding: 3px 10px;
            border-radius: 999px;
            font-size: 0.73rem;
            font-weight: 700;
            color: #ffffff;
            letter-spacing: 0.03em;
        }
        .step-clock {
            font-family: 'JetBrains Mono', monospace;
            font-size: 0.78rem;
            color: var(--ink-muted);
            background: var(--bg-subtle);
            padding: 3px 8px;
            border-radius: 6px;
        }
        .step-route {
            font-size: 0.98rem;
            font-weight: 700;
            color: var(--ink-strong);
            margin: 4px 0;
        }
        .step-meta {
            font-size: 0.82rem;
            color: var(--ink-muted);
            display: flex;
            flex-wrap: wrap;
            justify-content: space-between;
            align-items: center;
            gap: 8px;
        }
        .step-fare {
            font-weight: 700;
            color: var(--brand-main);
            font-size: 0.86rem;
        }
        details.stops-drawer {
            margin-top: 8px;
            font-size: 0.78rem;
            color: var(--ink-muted);
        }
        details.stops-drawer summary {
            cursor: pointer;
            font-weight: 600;
            color: #475569;
            user-select: none;
        }
        .stops-chain {
            margin-top: 6px;
            padding: 8px 10px;
            background: var(--bg-subtle);
            border-radius: 8px;
            line-height: 1.5;
        }

        /* Harita Lejandı */
        .map-legend {
            display: flex;
            flex-wrap: wrap;
            gap: 12px;
            padding: 8px 12px;
            background: var(--bg-surface);
            border: 1px solid var(--line-hairline);
            border-radius: 10px;
            font-size: 0.78rem;
            color: var(--ink-body);
            margin-top: 6px;
        }
        .legend-item {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            font-weight: 600;
        }
        .legend-swatch {
            width: 14px;
            height: 4px;
            border-radius: 2px;
            display: inline-block;
        }

        /* Yorum Kartı */
        .comment-item {
            background: var(--bg-surface);
            border: 1px solid var(--line-hairline);
            border-radius: 12px;
            padding: 12px 16px;
            margin-bottom: 8px;
        }

        /* Streamlit Buton İyileştirmeleri */
        .stButton > button[kind="primary"] {
            background-color: var(--brand-main);
            border-color: var(--brand-main);
            color: #ffffff;
            font-weight: 700;
            border-radius: 11px;
            padding: 0.62rem 1.2rem;
        }
        .stButton > button[kind="primary"]:hover {
            background-color: var(--brand-deep);
            border-color: var(--brand-deep);
        }
        .stButton > button[kind="secondary"] {
            border-radius: 10px;
            font-weight: 600;
            border: 1px solid #cbd5e1;
            background: #ffffff;
            color: var(--ink-body);
        }
        .stButton > button[kind="secondary"]:hover {
            border-color: var(--brand-main);
            color: var(--brand-main);
            background: #f8fafc;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


# ====================================================================
# OTURUM DURUMU (SESSION STATE) YÖNETİMİ
# ====================================================================

def _varsayilan_durak_bul(secenekler, aranan, yedek_idx=0):
    if aranan in secenekler:
        return aranan
    hedef_k = tr_lower(aranan)
    for s in secenekler:
        if tr_lower(s) == hedef_k:
            return s
    for s in secenekler:
        if s.startswith(aranan) or hedef_k in tr_lower(s):
            return s
    return secenekler[min(yedek_idx, len(secenekler) - 1)]


def init_state(durak_secenekleri):
    if "secili_baslangic" not in st.session_state or st.session_state.secili_baslangic not in durak_secenekleri:
        st.session_state.secili_baslangic = _varsayilan_durak_bul(durak_secenekleri, "Kadıköy", 0)
    if "secili_hedef" not in st.session_state or st.session_state.secili_hedef not in durak_secenekleri:
        st.session_state.secili_hedef = _varsayilan_durak_bul(durak_secenekleri, "Taksim", 1)
    if "ara_durak_aktif" not in st.session_state:
        st.session_state.ara_durak_aktif = False
    if "secili_ara_durak" not in st.session_state or st.session_state.secili_ara_durak not in durak_secenekleri:
        st.session_state.secili_ara_durak = _varsayilan_durak_bul(durak_secenekleri, "Üsküdar", 2)
    if "search_history" not in st.session_state:
        st.session_state.search_history = []
    if "favoriler" not in st.session_state:
        st.session_state.favoriler = []
    if "kapali_yollar" not in st.session_state:
        st.session_state.kapali_yollar = []
    if "yogunluklar" not in st.session_state:
        st.session_state.yogunluklar = {}
    if "alternatifler" not in st.session_state:
        st.session_state.alternatifler = None
    if "aktif_alt_idx" not in st.session_state:
        st.session_state.aktif_alt_idx = 0
    if "son_arama_etiket" not in st.session_state:
        st.session_state.son_arama_etiket = None
    if "harita_tik" not in st.session_state:
        st.session_state.harita_tik = None
    if "otomatik_hesapla" not in st.session_state:
        st.session_state.otomatik_hesapla = False


def rota_set_et(baslangic_ad, hedef_ad, durak_secenekleri, hemen_hesapla=True):
    st.session_state.secili_baslangic = _varsayilan_durak_bul(durak_secenekleri, baslangic_ad, 0)
    st.session_state.secili_hedef = _varsayilan_durak_bul(durak_secenekleri, hedef_ad, 1)
    st.session_state.otomatik_hesapla = hemen_hesapla


# ====================================================================
# ANA UYGULAMA
# ====================================================================

def main():
    st.set_page_config(
        page_title="Akıllı Şehir Rota Planlayıcı · İstanbul",
        layout="wide",
        page_icon="🚇",
    )
    inject_styles()

    try:
        raw_duraklar, durak_adlari, _, ag_istatistik = get_cached_graph()
    except Exception as exc:
        st.error(f"Veri seti yüklenirken bir hata oluştu: {exc}")
        st.stop()

    if not raw_duraklar or not durak_adlari:
        st.error("Durak verileri yüklenemedi.")
        st.stop()

    init_state(durak_adlari)

    # Dinamik trafik / yol kapatma durumunu temiz bir şekilde uygula
    rota_grafi = Graf(raw_duraklar)
    rota_grafi.tum_degisiklikleri_sifirla()
    for k1, k2 in st.session_state.kapali_yollar:
        rota_grafi.yol_kapat(k1, k2)
    for (d1, d2), carpan in st.session_state.yogunluklar.items():
        rota_grafi.yogunluk_guncelle(d1, d2, carpan)

    # ----------------------------------------------------------------
    # SOL PANEL (SIDEBAR): KART TİPİ, FİLTRELER, FAVORİLER, GEÇMİŞ
    # ----------------------------------------------------------------
    with st.sidebar:
        st.markdown("### 🧭 Yolculuk Tercihleri")

        tarife_adi = st.selectbox(
            "💳 İstanbulkart Tipi",
            list(YOLCU_TARIFELERI.keys()),
            index=0,
        )

        st.markdown("**🚇 Ulaşım Türleri**")
        fc1, fc2 = st.columns(2)
        iz_metro = fc1.checkbox("Metro / Raylı", value=True)
        iz_metrobus = fc2.checkbox("Metrobüs", value=True)
        iz_otobus = fc1.checkbox("Otobüs", value=True)
        iz_vapur = fc2.checkbox("Vapur", value=True)

        izinli_turler = []
        if iz_metro:
            izinli_turler.append("metro")
        if iz_metrobus:
            izinli_turler.append("metrobus")
        if iz_otobus:
            izinli_turler.append("bus")
        if iz_vapur:
            izinli_turler.append("ferry")

        max_yurume_dk = st.slider(
            "🚶 Maks. kesintisiz yürüme (dk)",
            min_value=4,
            max_value=25,
            value=12,
            help="Aktarmalar veya durak bağlantıları için izin verilen en uzun tek seferlik yürüyüş süresi.",
        )

        kalkis_secim = st.time_input("🕐 Kalkış Saati", value=datetime.now().time())
        kalkis_dt = datetime.combine(datetime.today(), kalkis_secim)

        st.divider()

        if st.button("🎲 Rastgele Rota Keşfet", use_container_width=True, type="secondary"):
            a, b = random.sample(durak_adlari, 2)
            rota_set_et(a, b, durak_adlari, hemen_hesapla=True)
            st.rerun()

        # Favori Rotalar
        st.markdown("### ⭐ Favori Rotalar")
        if st.session_state.favoriler:
            for idx, fav in enumerate(list(st.session_state.favoriler)):
                col_f1, col_f2 = st.columns([5, 1])
                if col_f1.button(f"{fav['from']} → {fav['to']}", key=f"fav_{idx}", use_container_width=True):
                    rota_set_et(fav["from"], fav["to"], durak_adlari, hemen_hesapla=True)
                    st.rerun()
                if col_f2.button("✕", key=f"fav_del_{idx}", help="Favorilerden kaldır"):
                    st.session_state.favoriler.pop(idx)
                    st.rerun()
        else:
            st.caption("Beğendiğiniz güzergâhları ⭐ butonuyla buraya kaydedebilirsiniz.")

        # Son Aramalar
        st.markdown("### 🕒 Son Aramalar")
        if st.session_state.search_history:
            for idx, item in enumerate(reversed(st.session_state.search_history[-5:])):
                if st.button(
                    f"↺ {item['from']} → {item['to']}",
                    key=f"hist_{idx}_{item['timestamp']}",
                    use_container_width=True,
                ):
                    rota_set_et(item["from"], item["to"], durak_adlari, hemen_hesapla=True)
                    st.rerun()
        else:
            st.caption("Henüz bir arama yapılmadı.")

    # ----------------------------------------------------------------
    # ÜST BAŞLIK (HERO BAR)
    # ----------------------------------------------------------------
    aktif_kisit_sayisi = len(st.session_state.kapali_yollar) + len(st.session_state.yogunluklar)
    kisit_etiketi = (
        f"<span class='hero-chip'>⚠️ {aktif_kisit_sayisi} Trafik/Yol Kısıtı Aktif</span>"
        if aktif_kisit_sayisi
        else ""
    )
    st.markdown(
        f"""
        <header class="hero-bar">
            <div>
                <h1>🚇 Akıllı Şehir Rota Planlayıcı</h1>
                <p class="hero-sub">İstanbul çok modlu toplu ulaşım ağı üzerinde gerçek zamanlı A* rota, ücret ve karbon analizi</p>
            </div>
            <div class="hero-chips">
                <span class="hero-chip">{get_weather()}</span>
                <span class="hero-chip">📍 {ag_istatistik['toplam_durak']:,} Aktif Durak</span>
                <span class="hero-chip">🛣️ {ag_istatistik['hat_sayisi']:,} Hat</span>
                {kisit_etiketi}
            </div>
        </header>
        """,
        unsafe_allow_html=True,
    )

    # ----------------------------------------------------------------
    # HIZLI BAŞLANGIÇ (POPÜLER ROTALAR)
    # ----------------------------------------------------------------
    st.caption("⚡ **Hızlı Başlangıç Güzergâhları** — Tek tıkla örnek rotayı yükleyin:")
    pop_cols = st.columns(len(POPULER_ROTALAR))
    for i, (etiket, p_bas, p_hed) in enumerate(POPULER_ROTALAR):
        if pop_cols[i].button(etiket, key=f"pop_{i}", use_container_width=True, type="secondary"):
            rota_set_et(p_bas, p_hed, durak_adlari, hemen_hesapla=True)
            st.rerun()

    # ----------------------------------------------------------------
    # ANA ARAMA KARTI
    # ----------------------------------------------------------------
    with st.container(border=True):
        c_from, c_swap, c_to, c_btn = st.columns([4.2, 0.7, 4.2, 2.3], vertical_alignment="bottom")

        with c_from:
            baslangic = st.selectbox(
                "🟢 Nereden?",
                durak_adlari,
                key="secili_baslangic",
            )

        with c_swap:
            if st.button("⇄", help="Başlangıç ve varış duraklarını yer değiştir", use_container_width=True):
                eski_b = st.session_state.secili_baslangic
                eski_h = st.session_state.secili_hedef
                rota_set_et(eski_h, eski_b, durak_adlari, hemen_hesapla=True)
                st.rerun()

        with c_to:
            hedef = st.selectbox(
                "🔴 Nereye?",
                durak_adlari,
                key="secili_hedef",
            )

        with c_btn:
            hesapla_tiklandi = st.button("🔍 Rotayı Planla", type="primary", use_container_width=True)

        alt_c1, alt_c2 = st.columns([1.3, 3.7], vertical_alignment="center")
        with alt_c1:
            ara_aktif = st.checkbox("➕ Ara durak ekle (uğrak noktası)", key="ara_durak_aktif")
        ara_durak = None
        with alt_c2:
            if ara_aktif:
                ara_durak = st.selectbox(
                    "📍 Uğranacak Ara Durak",
                    durak_adlari,
                    key="secili_ara_durak",
                    label_visibility="collapsed",
                )

    # ----------------------------------------------------------------
    # UZMAN PANELİ: CANLI TRAFİK YOĞUNLUĞU & YOL KAPATMA SİMÜLASYONU
    # ----------------------------------------------------------------
    with st.expander("🛠️ Canlı Trafik Simülasyonu & Yol Kapatma Ayarları"):
        u1, u2 = st.columns(2)
        with u1:
            st.markdown("**🚧 Geçici Yol / Hat Kesimi Kapatma**")
            kc1, kc2 = st.columns(2)
            k1 = kc1.selectbox("1. Durak", durak_adlari, key="k1")
            k2 = kc2.selectbox("2. Durak", durak_adlari, index=min(1, len(durak_adlari) - 1), key="k2")
            if st.button("🚧 Aradaki Bağlantıyı Kapat", use_container_width=True):
                if k1 == k2:
                    st.warning("Lütfen iki farklı durak seçin.")
                elif rota_grafi.yol_kapat(k1, k2):
                    if (k1, k2) not in st.session_state.kapali_yollar:
                        st.session_state.kapali_yollar.append((k1, k2))
                    st.session_state.otomatik_hesapla = bool(st.session_state.alternatifler)
                    st.success(f"{k1} ↔ {k2} bağlantısı kapatıldı.")
                    st.rerun()
                else:
                    st.info("Bu iki durak arasında doğrudan tek adımlık bir bağlantı bulunmuyor.")

        with u2:
            st.markdown("**🚦 Bölgesel Trafik Yoğunluğu Çarpanı**")
            yc1, yc2 = st.columns(2)
            d1 = yc1.selectbox("1. Durak", durak_adlari, key="d1")
            d2 = yc2.selectbox("2. Durak", durak_adlari, index=min(1, len(durak_adlari) - 1), key="d2")
            y_val = st.slider("Yoğunluk Katsayısı (1x = Akıcı, 5x = Durma Noktasında)", 1.0, 5.0, 2.0, 0.5)
            if st.button("🚦 Yoğunluğu Uygula", use_container_width=True):
                if rota_grafi.yogunluk_guncelle(d1, d2, y_val):
                    st.session_state.yogunluklar[(d1, d2)] = y_val
                    st.session_state.otomatik_hesapla = bool(st.session_state.alternatifler)
                    st.success(f"{d1} ↔ {d2} yoğunluğu {y_val:.1f}x olarak güncellendi.")
                    st.rerun()
                else:
                    st.info("Bu iki durak arasında doğrudan bir kenar bulunamadı.")

        if st.session_state.kapali_yollar or st.session_state.yogunluklar:
            st.divider()
            st.markdown("**Aktif Simülasyon Kuralları:**")
            for a, b in st.session_state.kapali_yollar:
                st.caption(f"🚧 Kapalı: **{a} ↔ {b}**")
            for (a, b), val in st.session_state.yogunluklar.items():
                st.caption(f"🚦 Yoğunluk ({val:.1f}x): **{a} ↔ {b}**")
            if st.button("♻️ Tüm Trafik & Yol Kısıtlarını Sıfırla"):
                st.session_state.kapali_yollar = []
                st.session_state.yogunluklar = {}
                rota_grafi.tum_degisiklikleri_sifirla()
                st.session_state.otomatik_hesapla = bool(st.session_state.alternatifler)
                st.rerun()

    # ----------------------------------------------------------------
    # ROTA HESAPLAMA TETİKLEYİCİSİ
    # ----------------------------------------------------------------
    hemen_calistir = hesapla_tiklandi or st.session_state.otomatik_hesapla
    st.session_state.otomatik_hesapla = False

    if hemen_calistir:
        if baslangic == hedef:
            st.warning("Başlangıç ve varış durağı aynı olamaz. Lütfen farklı bir varış noktası seçin.")
        elif ara_durak and ara_durak in (baslangic, hedef):
            st.warning("Ara durak başlangıç veya varış durağıyla aynı olamaz.")
        elif not izinli_turler:
            st.warning("En az bir ulaşım türünü (Metro, Metrobüs, Otobüs veya Vapur) etkinleştirin.")
        else:
            zaman_damgasi = datetime.now().strftime("%H:%M:%S")
            if (
                not st.session_state.search_history
                or st.session_state.search_history[-1]["from"] != baslangic
                or st.session_state.search_history[-1]["to"] != hedef
            ):
                st.session_state.search_history.append(
                    {"from": baslangic, "to": hedef, "timestamp": zaman_damgasi}
                )

            with st.spinner("En uygun güzergâh alternatifleri hesaplanıyor..."):
                alternatifler = tum_alternatifleri_hesapla(
                    baslangic=baslangic,
                    hedef=hedef,
                    duraklar=raw_duraklar,
                    ara_durak=ara_durak,
                    izinli_turler=izinli_turler,
                    max_yurume_dk=float(max_yurume_dk),
                    tarife_adi=tarife_adi,
                    kalkis_saati=kalkis_dt,
                )

            st.session_state.alternatifler = alternatifler
            st.session_state.aktif_alt_idx = 0
            st.session_state.son_arama_etiket = {
                "from": baslangic,
                "to": hedef,
                "via": ara_durak,
                "tarife": tarife_adi,
            }

    # ----------------------------------------------------------------
    # SONUÇ EKRANI VEYA ETKİLEŞİMLİ KEŞİF EKRANI
    # ----------------------------------------------------------------
    alternatifler = st.session_state.alternatifler

    if alternatifler is not None and len(alternatifler) == 0:
        st.error(
            "😔 Seçilen filtrelerle iki nokta arasında uygun bir toplu taşıma bağlantısı bulunamadı. "
            "Maksimum yürüme süresini artırmayı veya kapalı ulaşım türlerini açmayı deneyebilirsiniz."
        )

    elif alternatifler:
        meta = st.session_state.son_arama_etiket or {"from": baslangic, "to": hedef, "via": None, "tarife": tarife_adi}

        # Kart tipi veya kalkış saati değiştiyse mevcut rotanın ücret/saat detaylarını canlı güncelle
        for alt in alternatifler:
            fiyat, detaylar, sure_dk, mesafe_km = calculate_price_and_details(
                alt["rota"], raw_duraklar, tarife_adi=tarife_adi, kalkis_saati=kalkis_dt
            )
            alt["fiyat"] = fiyat
            alt["detaylar"] = detaylar
            alt["sure"] = sure_dk
            alt["dist"] = mesafe_km
            alt["varis_saati"] = (kalkis_dt + timedelta(minutes=sure_dk)).strftime("%H:%M")

        # 1. Alternatif Seçici + Aksiyon Çubuğu
        ust_sol, ust_sag = st.columns([3.4, 1.6], vertical_alignment="center")
        with ust_sol:
            if len(alternatifler) > 1:
                secim_etiketleri = [
                    f"{' · '.join(a['etiketler'])}  —  {a['sure']:.0f} dk · {a['aktarma']} aktarma · {a['fiyat']:.2f} ₺"
                    for a in alternatifler
                ]
                secilen_etiket = st.radio(
                    "🔀 Bulunan Alternatif Güzergâhlar",
                    secim_etiketleri,
                    index=min(st.session_state.aktif_alt_idx, len(alternatifler) - 1),
                    horizontal=True,
                )
                st.session_state.aktif_alt_idx = secim_etiketleri.index(secilen_etiket)
            else:
                tek_a = alternatifler[0]
                st.markdown(
                    f"**✅ Önerilen Güzergâh:** {' · '.join(tek_a['etiketler'])} "
                    f"*(Tüm kriterlerde en iyi sonuç)*"
                )

        res = alternatifler[st.session_state.aktif_alt_idx]

        with ust_sag:
            ak1, ak2 = st.columns(2)
            fav_kayit = {"from": meta["from"], "to": meta["to"]}
            zaten_fav = fav_kayit in st.session_state.favoriler
            if ak1.button(
                "★ Favoride" if zaten_fav else "☆ Favorile",
                use_container_width=True,
                disabled=zaten_fav,
            ):
                st.session_state.favoriler.append(fav_kayit)
                st.rerun()

            ak2.download_button(
                "📥 Özeti İndir",
                data=yol_tarifi_metni_uret(meta["from"], meta["to"], res, tarife_adi),
                file_name="istanbul_rota_ozeti.txt",
                mime="text/plain",
                use_container_width=True,
            )

        # 2. Özet KPI Kartları (5 Kart)
        st.markdown(
            f"""
            <div class="kpi-grid">
                <div class="kpi-card">
                    <div class="kpi-label">TOPLAM SÜRE</div>
                    <div class="kpi-val">{res['sure']:.0f} dk</div>
                    <div class="kpi-sub">Varış: ~{res['varis_saati']}</div>
                </div>
                <div class="kpi-card">
                    <div class="kpi-label">TOPLAM TUTAR</div>
                    <div class="kpi-val">{res['fiyat']:.2f} ₺</div>
                    <div class="kpi-sub">{html.escape(tarife_adi)}</div>
                </div>
                <div class="kpi-card">
                    <div class="kpi-label">AKTARMA & YÜRÜME</div>
                    <div class="kpi-val">{res['aktarma']} Aktarma</div>
                    <div class="kpi-sub">🚶 {res['yurume_dk']:.0f} dk yürüyüş ({res['kalori']:.0f} kcal)</div>
                </div>
                <div class="kpi-card">
                    <div class="kpi-label">MESAFE</div>
                    <div class="kpi-val">{res['dist']:.1f} km</div>
                    <div class="kpi-sub">{len(res['rota'])} durak noktası</div>
                </div>
                <div class="kpi-card kpi-eco">
                    <div class="kpi-label">🌱 KARBON KAZANCI</div>
                    <div class="kpi-val">{res['co2']:.2f} kg CO₂</div>
                    <div class="kpi-sub">Özel araca kıyasla tasarruf</div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        # 3. Yan Yana Harita + Adım Adım Zaman Çizelgesi
        col_map, col_steps = st.columns([1.35, 1.0], gap="large")

        with col_map:
            st.markdown("#### 🗺️ İnteraktif Güzergâh Haritası")
            harita = draw_advanced_route_map(res["detaylar"], secili_tik=st.session_state.harita_tik)
            harita_cikti = None
            if harita:
                harita_cikti = st_folium(
                    harita,
                    use_container_width=True,
                    height=520,
                    returned_objects=["last_clicked"],
                    key="rota_haritasi",
                )
            st.markdown(
                """
                <div class="map-legend">
                    <span class="legend-item"><span class="legend-swatch" style="background:#dc2626;"></span>Metro / Raylı</span>
                    <span class="legend-item"><span class="legend-swatch" style="background:#b45309;"></span>Metrobüs</span>
                    <span class="legend-item"><span class="legend-swatch" style="background:#0f766e;"></span>İETT Otobüs</span>
                    <span class="legend-item"><span class="legend-swatch" style="background:#0369a1;"></span>Şehir Hatları Vapuru</span>
                    <span class="legend-item"><span class="legend-swatch" style="background:#d97706;"></span>Yürüyüş (Kesikli)</span>
                </div>
                <p style="font-size:0.78rem; color:#64748b; margin-top:6px;">
                    💡 <b>İpucu:</b> Haritada istediğiniz bir noktaya tıklayarak en yakın durağı bulabilir ve başlangıç/hedef olarak atayabilirsiniz.
                </p>
                """,
                unsafe_allow_html=True,
            )

        with col_steps:
            st.markdown("#### 📋 Adım Adım Yol Tarifi")
            toplam_adim = len(res["detaylar"])
            for idx, step in enumerate(res["detaylar"], 1):
                son_mu = "last-step" if idx == toplam_adim else ""
                guvenli_from = html.escape(step["from"])
                guvenli_to = html.escape(step["to"])
                guvenli_type = html.escape(step["type_name"])
                alt_bilgi = ""
                if step.get("alt_lines"):
                    alt_str = ", ".join(html.escape(x) for x in step["alt_lines"])
                    alt_bilgi = f" · Alternatif: <b>{alt_str}</b>"

                duraklar_html = ""
                if len(step["passed_stops"]) > 2:
                    zincir = " → ".join(html.escape(s) for s in step["passed_stops"])
                    duraklar_html = (
                        f"<details class='stops-drawer'>"
                        f"<summary>Geçilen {len(step['passed_stops'])} durağı göster</summary>"
                        f"<div class='stops-chain'>{zincir}</div>"
                        f"</details>"
                    )

                st.markdown(
                    f"""
                    <div class="step-wrapper {son_mu}">
                        <div class="step-dot" style="background:{step['color']};"></div>
                        <div class="step-card">
                            <div class="step-top">
                                <span class="step-badge" style="background:{step['color']};">
                                    {step['icon']} {html.escape(step['badge'])}
                                </span>
                                <span class="step-clock">{step['start_clock']} → {step['end_clock']}</span>
                            </div>
                            <div class="step-route">
                                {guvenli_from} <span style="color:#94a3b8; font-weight:500;">→</span> {guvenli_to}
                            </div>
                            <div class="step-meta">
                                <span><b>{guvenli_type}</b> · {step['stops_count']} durak · {step['time']:.0f} dk · {step['dist']:.1f} km{alt_bilgi}</span>
                                <span class="step-fare">{html.escape(step['price_label'])}</span>
                            </div>
                            {duraklar_html}
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

    else:
        # ------------------------------------------------------------
        # İLK AÇILIŞ / KEŞİF MODU (BOŞ EKRAN YERİNE CANLI ŞEHİR HARİTASI)
        # ------------------------------------------------------------
        k_map, k_info = st.columns([1.45, 1.0], gap="large")
        with k_map:
            st.markdown("#### 🗺️ Haritadan Nokta Seçerek Başlayın")
            kesif_harita = draw_overview_map(secili_tik=st.session_state.harita_tik)
            harita_cikti = st_folium(
                kesif_harita,
                use_container_width=True,
                height=440,
                returned_objects=["last_clicked"],
                key="kesif_haritasi",
            )
        with k_info:
            st.markdown("#### ✨ Neler Yapabilirsiniz?")
            with st.container(border=True):
                st.markdown(
                    """
                    - **Çoklu Alternatif Karşılaştırma:** Tek aramada *En Hızlı*, *En Az Aktarma* ve *Dengeli* güzergâhları yan yana görün.
                    - **Haritadan Tıkla & Seç:** Haritada herhangi bir noktaya tıklayın; en yakın durağı anında **Başlangıç** veya **Varış** olarak atayın.
                    - **Gerçekçi İstanbulkart Hesabı:** Tam, Öğrenci, Öğretmen/60+ ve 65+ kart tiplerine göre aktarma indirimli ücret analizi.
                    - **Ara Durak & Filtreler:** Yol üstüne uğrak durağı ekleyin, istemediğiniz ulaşım türlerini kapatın veya canlı trafik simülasyonu yapın.
                    """
                )
            st.info(
                "👆 Yukarıdan **Hızlı Başlangıç Güzergâhları**ndan birine tıklayabilir, "
                "durak araması yapabilir veya doğrudan soldaki haritaya tıklayabilirsiniz."
            )

    # ----------------------------------------------------------------
    # HARİTA TIKLAMA YAKALAYICI (EN YAKIN DURAĞI BUL & ATA)
    # ----------------------------------------------------------------
    if "harita_cikti" in locals() and harita_cikti and harita_cikti.get("last_clicked"):
        tik = harita_cikti["last_clicked"]
        lat_t, lon_t = tik.get("lat"), tik.get("lng")
        if lat_t is not None and lon_t is not None:
            st.session_state.harita_tik = [lat_t, lon_t]
            yakinlar = en_yakin_duraklar(lat_t, lon_t, raw_duraklar, limit=3, max_mesafe_m=2000.0)
            if yakinlar:
                mesafe_m, en_yakin = yakinlar[0]
                uygun_etiket = _varsayilan_durak_bul(durak_adlari, en_yakin.ad, 0)
                with st.container(border=True):
                    hc1, hc2, hc3 = st.columns([2.6, 1.2, 1.2], vertical_alignment="center")
                    hc1.markdown(
                        f"📍 **Seçilen konuma en yakın durak:** `{uygun_etiket}` *({mesafe_m:.0f} m uzaklıkta)*"
                    )
                    if hc2.button("🟢 Başlangıç Yap", use_container_width=True):
                        rota_set_et(uygun_etiket, st.session_state.secili_hedef, durak_adlari, hemen_hesapla=False)
                        st.rerun()
                    if hc3.button("🔴 Varış Yap", use_container_width=True):
                        rota_set_et(st.session_state.secili_baslangic, uygun_etiket, durak_adlari, hemen_hesapla=True)
                        st.rerun()

    # ----------------------------------------------------------------
    # KULLANICI YORUMLARI VE GERİ BİLDİRİM
    # ----------------------------------------------------------------
    st.divider()
    yc_left, yc_right = st.columns([1.1, 1.3], gap="large")

    with yc_left:
        st.markdown("#### 💬 Görüş & Öneri Bırakın")
        with st.form("new_comment", clear_on_submit=True):
            name = st.text_input("Adınız", placeholder="Örn: Samet O.")
            msg = st.text_area("Deneyiminiz veya öneriniz", placeholder="Hangi hattı/özelliği beğendiniz?", height=90)
            if st.form_submit_button("Gönder", use_container_width=True):
                if name.strip() and msg.strip():
                    save_comment(name, msg)
                    st.success("Değerli görüşünüz kaydedildi, teşekkürler!")
                    st.rerun()
                else:
                    st.warning("Lütfen adınızı ve yorumunuzu girin.")

    with yc_right:
        st.markdown("#### 🗣️ Topluluk Notları")
        comments = load_comments()
        if comments:
            for c in comments[:5]:
                g_name = html.escape(str(c.get("name", "Anonim")))
                g_date = html.escape(str(c.get("date", "")))
                g_msg = html.escape(str(c.get("comment", "")))
                st.markdown(
                    f"""
                    <div class="comment-item">
                        <div style="display:flex; justify-content:space-between; margin-bottom:4px;">
                            <strong style="color:#0f172a;">{g_name}</strong>
                            <span style="color:#94a3b8; font-size:0.78rem;">{g_date}</span>
                        </div>
                        <div style="color:#334155; font-size:0.9rem;">{g_msg}</div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )
        else:
            st.caption("Henüz yorum yapılmamış. İlk görüşü siz paylaşın!")


if __name__ == "__main__":
    main()