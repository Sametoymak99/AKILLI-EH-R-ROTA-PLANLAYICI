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
    durak_ara,
    durak_arama_indeksi_olustur,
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
# TARİFE VE ULAŞIM SABİTLERİ
# ====================================================================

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

ULASIM_MOD_SECENEKLERI = {
    "🚇 Metro & Raylı": "metro",
    "🚍 Metrobüs": "metrobus",
    "🚌 Otobüs": "bus",
    "⛴️ Vapur": "ferry",
}

HIZLI_ROTALAR = [
    ("Kadıköy → Taksim", "Kadıköy", "Taksim"),
    ("Mecidiyeköy → Söğütlüçeşme", "Mecidiyeköy", "Söğütlüçeşme"),
    ("Üsküdar → Çekmeköy", "Üsküdar", "Çekmeköy"),
    ("Beşiktaş → Kadıköy", "Beşiktaş", "Kadıköy"),
    ("Kadıköy → Sabiha Gökçen", "Kadıköy", "SABİHA GÖKÇEN HAVALİMANI (Pendik/Kurtköy)"),
]

ANA_MERKEZLER = [
    ("Kadıköy", 40.9917, 29.0230, "M4 · Vapur · İETT"),
    ("Üsküdar", 41.0260, 29.0155, "M5 · Marmaray · Vapur"),
    ("Taksim", 41.0370, 28.9850, "M2 · F1 · İETT"),
    ("Beşiktaş", 41.0422, 29.0067, "M7 · Vapur · İETT"),
    ("Yenikapı", 41.0048, 28.9522, "M1 · M2 · Marmaray"),
    ("Mecidiyeköy", 41.0668, 28.9958, "M2 · M7 · Metrobüs"),
    ("Söğütlüçeşme", 40.9908, 29.0378, "Metrobüs · Marmaray"),
    ("Bostancı", 40.9535, 29.0955, "M4 · M8 · Marmaray · Vapur"),
    ("Bakırköy", 40.9801, 28.8722, "M1A · M3 · Marmaray"),
    ("Sabiha Gökçen Havalimanı", 40.9086, 29.3146, "M4 · İETT"),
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
                return f"{ikon} {sicaklik:.0f}°C {durum}"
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
        return "🚶", "#64748b", "Yaya Bağlantısı", "YÜRÜYÜŞ"

    if t_type == "metrobus":
        kod = line_name if line_name and line_name != "METROBUS" else "34"
        return "🚍", "#d97706", f"Metrobüs ({kod})", kod

    kod = line_name if line_name and line_name != "BUS" else "İETT"
    etiket = f"İETT {line_name} Otobüsü" if kod != "İETT" else "İETT Otobüs"
    return "🚌", "#1d4ed8", etiket, kod


def _hat_oncelik_puani(hat):
    h = str(hat).upper()
    if h.startswith("34") and (len(h) == 2 or h[2:].isalpha()):
        return (0, len(h), h)
    if h == "MARMARAY" or (h.startswith("M") and len(h) <= 3):
        return (1, len(h), h)
    return (2, len(h), h)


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

    return (
        toplam_ucret,
        grouped_steps,
        sum(s["time"] for s in grouped_steps),
        sum(s["dist"] for s in grouped_steps),
    )


def _tarife_coz(tarife_adi):
    if tarife_adi in YOLCU_TARIFELERI:
        return YOLCU_TARIFELERI[tarife_adi]
    for v in YOLCU_TARIFELERI.values():
        if v["tam_ad"] == tarife_adi:
            return v
    return YOLCU_TARIFELERI["Tam"]


# ====================================================================
# HARİTA ÇİZİMİ
# ====================================================================

def draw_advanced_route_map(grouped_details, secili_tik=None):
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
        name="Minimalist Harita",
    ).add_to(m)
    folium.TileLayer(
        tiles="https://mt0.google.com/vt/lyrs=m,traffic&hl=tr&x={x}&y={y}&z={z}",
        attr="Google Traffic",
        name="Canlı Trafik",
        overlay=True,
        show=False,
        control=True,
    ).add_to(m)

    for idx, seg in enumerate(grouped_details):
        points = seg["path_coords"]
        color = seg["color"]
        is_walking = seg.get("raw_type") == "walking"

        if not is_walking:
            folium.PolyLine(
                points,
                color="#ffffff",
                weight=10,
                opacity=0.9,
                line_join="round",
                line_cap="round",
            ).add_to(m)

        folium.PolyLine(
            points,
            color=color,
            weight=6 if not is_walking else 4,
            opacity=0.95,
            line_join="round",
            line_cap="round",
            dash_array="7, 9" if is_walking else None,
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
                tooltip=f"Geçiş Noktası: {seg['from']}",
                popup=folium.Popup(
                    f"<b>{html.escape(seg['from'])}</b><br>{html.escape(seg['type_name'])}",
                    max_width=240,
                ),
            ).add_to(m)

    first_seg = grouped_details[0]
    folium.Marker(
        location=first_seg["path_coords"][0],
        tooltip=f"Kalkış: {first_seg['from']}",
        popup=folium.Popup(f"<b>Kalkış</b><br>{html.escape(first_seg['from'])}", max_width=240),
        icon=folium.Icon(color="green", icon="play", prefix="fa"),
    ).add_to(m)

    last_seg = grouped_details[-1]
    folium.Marker(
        location=last_seg["path_coords"][-1],
        tooltip=f"Varış: {last_seg['to']}",
        popup=folium.Popup(f"<b>Varış</b><br>{html.escape(last_seg['to'])}", max_width=240),
        icon=folium.Icon(color="red", icon="flag-checkered", prefix="fa"),
    ).add_to(m)

    if secili_tik:
        folium.CircleMarker(
            location=secili_tik,
            radius=8,
            color="#1d4ed8",
            fill=True,
            fill_color="#3b82f6",
            fill_opacity=0.85,
            tooltip="Haritadan Seçilen Nokta",
        ).add_to(m)

    lats = [p[0] for p in all_points]
    lons = [p[1] for p in all_points]
    if max(lats) - min(lats) > 0.001 or max(lons) - min(lons) > 0.001:
        m.fit_bounds([[min(lats), min(lons)], [max(lats), max(lons)]], padding=(36, 36))

    folium.LayerControl(collapsed=True).add_to(m)
    return m


def draw_overview_map(secili_tik=None):
    m = folium.Map(location=[41.015, 29.015], zoom_start=11, tiles="OpenStreetMap", control_scale=True)
    folium.TileLayer(
        tiles="https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png",
        attr="&copy; OpenStreetMap &copy; CARTO",
        name="Minimalist Harita",
    ).add_to(m)

    for ad, lat, lon, hatlar in ANA_MERKEZLER:
        folium.CircleMarker(
            location=[lat, lon],
            radius=7,
            color="#1e3a8a",
            weight=2,
            fill=True,
            fill_color="#2563eb",
            fill_opacity=0.85,
            tooltip=f"📍 {ad} ({hatlar})",
            popup=folium.Popup(f"<b>{ad}</b><br><small>{hatlar}</small>", max_width=220),
        ).add_to(m)

    if secili_tik:
        folium.Marker(
            location=secili_tik,
            tooltip="Seçilen Konum",
            icon=folium.Icon(color="blue", icon="crosshairs", prefix="fa"),
        ).add_to(m)

    folium.LayerControl(collapsed=True).add_to(m)
    return m


# ====================================================================
# ÖNBELLEK VE ÇOKLU ROTA HESAPLAYICI
# ====================================================================

@st.cache_resource(show_spinner="İstanbul ulaşım ağı ve durak arama dizini hazırlanıyor...")
def get_cached_graph():
    duraklar = veri_oku("stops.csv")
    duraklar = baglantilari_kur(duraklar)
    durak_secenekleri, etiket_haritasi = secenekleri_olustur(duraklar)
    arama_indeksi = durak_arama_indeksi_olustur(duraklar, etiket_haritasi)
    etiket_bilgi = {k["etiket"]: k for k in arama_indeksi}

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
    return duraklar, durak_secenekleri, arama_indeksi, etiket_bilgi, istatistik


def get_cached_data():
    duraklar, durak_secenekleri, _, _, _ = get_cached_graph()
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
        yurume_km = sum(s["dist"] for s in detaylar if s["raw_type"] == "walking")
        co2_kg = mesafe_km * 0.105
        kalori = yurume_km * 55.0

        imza = tuple((s["raw_type"], s["line"], s["from"], s["to"]) for s in detaylar)
        if imza in gorulen_yollar:
            bulunanlar[gorulen_yollar[imza]]["etiketler"].append(baslik)
            continue

        gorulen_yollar[imza] = len(bulunanlar)
        varis_dt = (kalkis_saati or datetime.now()) + timedelta(minutes=gercek_sure)
        hat_zinciri = " → ".join(s["badge"] for s in detaylar if s["raw_type"] != "walking") or "Yürüyüş"

        bulunanlar.append(
            {
                "etiketler": [baslik],
                "hat_zinciri": hat_zinciri,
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
        "İSTANBUL TRANSIT — YOL TARİFİ ÖZETİ",
        "=" * 48,
        f"Kalkış    : {baslangic}",
        f"Varış     : {hedef}",
        f"Kart      : {tarife_adi}",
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
# YORUM KAYITLARI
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
# YENİ TASARIM SİSTEMİ (SWISS EDITORIAL TRANSIT UI — VANILLA CSS)
# ====================================================================

def inject_styles():
    st.markdown(
        """
        <style>
        @import url('https://fonts.googleapis.com/css2?family=DM+Sans:ital,opsz,wght@0,9..40,400;0,9..40,500;0,9..40,600;0,9..40,700;0,9..40,800&family=IBM+Plex+Mono:wght@500;600;700&display=swap');

        :root {
            --canvas: #f3f2ee;
            --surface: #ffffff;
            --surface-muted: #f8f7f4;
            --border: #e2e0d8;
            --border-strong: #cbc8be;
            --ink: #111315;
            --ink-secondary: #4a4f55;
            --ink-subtle: #767c84;
            --cobalt: #1d4ed8;
            --cobalt-dark: #1e3a8a;
            --cobalt-tint: #eff4ff;
            --emerald: #059669;
            --crimson: #dc2626;
        }

        html, body, [class*="css"] {
            font-family: 'DM Sans', -apple-system, BlinkMacSystemFont, sans-serif;
            color: var(--ink);
        }

        .stApp {
            background-color: var(--canvas);
        }

        /* Sidebar'ı tamamen gizle — tüm kontroller kokpit içinde */
        section[data-testid="stSidebar"],
        button[data-testid="stSidebarCollapsedControl"],
        div[data-testid="collapsedControl"] {
            display: none !important;
        }

        .block-container {
            padding-top: 1.1rem !important;
            padding-bottom: 2.2rem !important;
            max-width: 1400px !important;
        }

        /* Üst Navigasyon Şeridi */
        .topbar {
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 16px;
            padding: 14px 22px;
            display: flex;
            align-items: center;
            justify-content: space-between;
            flex-wrap: wrap;
            gap: 12px;
            margin-bottom: 12px;
            box-shadow: 0 1px 3px rgba(17, 19, 21, 0.03);
        }
        .brand-wrap {
            display: flex;
            align-items: center;
            gap: 12px;
        }
        .brand-mark {
            width: 38px;
            height: 38px;
            border-radius: 10px;
            background: var(--ink);
            color: #ffffff;
            font-family: 'IBM Plex Mono', monospace;
            font-weight: 700;
            font-size: 0.95rem;
            display: flex;
            align-items: center;
            justify-content: center;
            letter-spacing: -0.03em;
        }
        .brand-title {
            font-size: 1.18rem;
            font-weight: 800;
            letter-spacing: -0.025em;
            margin: 0;
            line-height: 1.15;
            color: var(--ink) !important;
        }
        .brand-sub {
            font-size: 0.78rem;
            color: var(--ink-subtle);
            margin: 1px 0 0 0;
        }
        .status-strip {
            display: flex;
            align-items: center;
            flex-wrap: wrap;
            gap: 8px;
        }
        .status-pill {
            font-family: 'IBM Plex Mono', monospace;
            font-size: 0.75rem;
            font-weight: 500;
            color: var(--ink-secondary);
            background: var(--surface-muted);
            border: 1px solid var(--border);
            padding: 5px 11px;
            border-radius: 999px;
        }
        .status-pill.alert {
            background: #fef3c7;
            border-color: #f59e0b;
            color: #92400e;
        }

        /* Seçili Durak Göstergesi (Arama Kutusunun Üstünde) */
        .stop-field-header {
            display: flex;
            align-items: baseline;
            justify-content: space-between;
            gap: 8px;
            margin-bottom: 5px;
        }
        .stop-role {
            font-family: 'IBM Plex Mono', monospace;
            font-size: 0.7rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.08em;
            display: inline-flex;
            align-items: center;
            gap: 6px;
        }
        .role-dot {
            width: 8px;
            height: 8px;
            border-radius: 50%;
            display: inline-block;
        }
        .selected-stop-banner {
            background: var(--surface-muted);
            border: 1px solid var(--border);
            border-radius: 11px;
            padding: 9px 12px;
            margin-bottom: 6px;
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
        }
        .selected-stop-name {
            font-size: 0.98rem;
            font-weight: 700;
            color: var(--ink);
            line-height: 1.2;
        }
        .selected-stop-meta {
            font-size: 0.74rem;
            color: var(--ink-subtle);
            margin-top: 2px;
        }

        /* Metrik Özeti (Sağ Üst Şerit) */
        .summary-strip {
            display: grid;
            grid-template-columns: repeat(4, minmax(0, 1fr));
            gap: 10px;
            margin-bottom: 12px;
        }
        @media (max-width: 900px) {
            .summary-strip {
                grid-template-columns: repeat(2, minmax(0, 1fr));
            }
        }
        .stat-tile {
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 13px;
            padding: 13px 15px;
        }
        .stat-kicker {
            font-family: 'IBM Plex Mono', monospace;
            font-size: 0.68rem;
            font-weight: 600;
            text-transform: uppercase;
            letter-spacing: 0.07em;
            color: var(--ink-subtle);
            margin-bottom: 4px;
        }
        .stat-main {
            font-size: 1.35rem;
            font-weight: 800;
            letter-spacing: -0.025em;
            color: var(--ink);
            line-height: 1.15;
        }
        .stat-foot {
            font-size: 0.75rem;
            color: var(--ink-subtle);
            margin-top: 3px;
        }
        .stat-tile.eco-tile {
            background: #f3faf6;
            border-color: #c6e9d5;
        }
        .stat-tile.eco-tile .stat-main {
            color: #065f46;
        }

        /* Dikey Metro Şeması (Yol Tarifi Adımları) */
        .diagram-step {
            display: grid;
            grid-template-columns: 54px 22px minmax(0, 1fr);
            gap: 8px;
            align-items: stretch;
        }
        .diagram-time {
            font-family: 'IBM Plex Mono', monospace;
            font-size: 0.76rem;
            font-weight: 600;
            color: var(--ink-secondary);
            padding-top: 12px;
            text-align: right;
        }
        .diagram-rail {
            display: flex;
            flex-direction: column;
            align-items: center;
        }
        .diagram-node {
            width: 14px;
            height: 14px;
            border-radius: 50%;
            margin-top: 14px;
            border: 3px solid #ffffff;
            box-shadow: 0 0 0 1.5px var(--border-strong);
            flex-shrink: 0;
        }
        .diagram-line {
            width: 3px;
            flex-grow: 1;
            min-height: 24px;
            border-radius: 2px;
            margin-top: 3px;
            margin-bottom: -11px;
        }
        .diagram-body {
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 12px;
            padding: 11px 14px;
            margin-bottom: 10px;
        }
        .diagram-head {
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 8px;
            flex-wrap: wrap;
            margin-bottom: 4px;
        }
        .line-sign {
            font-family: 'IBM Plex Mono', monospace;
            font-size: 0.72rem;
            font-weight: 700;
            color: #ffffff;
            padding: 2px 9px;
            border-radius: 6px;
            display: inline-flex;
            align-items: center;
            gap: 5px;
            letter-spacing: 0.02em;
        }
        .fare-tag {
            font-family: 'IBM Plex Mono', monospace;
            font-size: 0.74rem;
            font-weight: 600;
            color: var(--ink-secondary);
            background: var(--surface-muted);
            padding: 2px 8px;
            border-radius: 6px;
        }
        .diagram-stops {
            font-size: 0.93rem;
            font-weight: 700;
            color: var(--ink);
            margin: 3px 0;
        }
        .diagram-sub {
            font-size: 0.78rem;
            color: var(--ink-subtle);
        }
        details.pass-list {
            margin-top: 6px;
            font-size: 0.75rem;
            color: var(--ink-subtle);
        }
        details.pass-list summary {
            cursor: pointer;
            font-weight: 600;
            color: var(--cobalt);
            user-select: none;
        }
        .pass-list-box {
            margin-top: 5px;
            padding: 7px 10px;
            background: var(--surface-muted);
            border-radius: 8px;
            line-height: 1.45;
        }

        /* Harita Altı Minimalist Lejand */
        .legend-row {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            justify-content: space-between;
            gap: 10px;
            padding: 8px 12px;
            background: var(--surface);
            border: 1px solid var(--border);
            border-radius: 10px;
            font-size: 0.76rem;
            color: var(--ink-secondary);
            margin-top: 6px;
        }
        .legend-group {
            display: flex;
            flex-wrap: wrap;
            gap: 12px;
        }
        .legend-dot {
            display: inline-flex;
            align-items: center;
            gap: 5px;
            font-weight: 600;
        }
        .swatch {
            width: 12px;
            height: 4px;
            border-radius: 2px;
            display: inline-block;
        }

        /* Girdi ve Buton Rafine Stilleri */
        div[data-testid="stTextInput"] input {
            background-color: #ffffff !important;
            border: 1.5px solid var(--border-strong) !important;
            border-radius: 10px !important;
            font-size: 0.9rem !important;
            padding: 0.52rem 0.75rem !important;
        }
        div[data-testid="stTextInput"] input:focus {
            border-color: var(--cobalt) !important;
            box-shadow: 0 0 0 3px rgba(29, 78, 216, 0.12) !important;
        }

        .stButton > button[kind="primary"] {
            background-color: var(--cobalt) !important;
            border-color: var(--cobalt) !important;
            color: #ffffff !important;
            font-weight: 700 !important;
            border-radius: 11px !important;
            padding: 0.62rem 1.1rem !important;
            letter-spacing: -0.01em;
        }
        .stButton > button[kind="primary"]:hover {
            background-color: var(--cobalt-dark) !important;
            border-color: var(--cobalt-dark) !important;
        }
        .stButton > button[kind="secondary"] {
            background-color: #ffffff !important;
            border: 1px solid var(--border-strong) !important;
            color: var(--ink) !important;
            border-radius: 9px !important;
            font-weight: 600 !important;
            font-size: 0.83rem !important;
        }
        .stButton > button[kind="secondary"]:hover {
            border-color: var(--cobalt) !important;
            color: var(--cobalt) !important;
            background-color: var(--cobalt-tint) !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


# ====================================================================
# OTURUM VE YAZARAK DURAK ARAMA BİLEŞENİ
# ====================================================================

def _en_iyi_etiket_bul(durak_secenekleri, arama_indeksi, aranan, yedek_idx=0):
    if aranan in durak_secenekleri:
        return aranan
    sonuclar = durak_ara(aranan, arama_indeksi, limit=1)
    if sonuclar:
        return sonuclar[0]["etiket"]
    return durak_secenekleri[min(yedek_idx, len(durak_secenekleri) - 1)]


def init_state(durak_secenekleri, arama_indeksi):
    if "secili_baslangic" not in st.session_state or st.session_state.secili_baslangic not in durak_secenekleri:
        st.session_state.secili_baslangic = _en_iyi_etiket_bul(durak_secenekleri, arama_indeksi, "Kadıköy", 0)
    if "secili_hedef" not in st.session_state or st.session_state.secili_hedef not in durak_secenekleri:
        st.session_state.secili_hedef = _en_iyi_etiket_bul(durak_secenekleri, arama_indeksi, "Taksim", 1)
    if "ara_durak_aktif" not in st.session_state:
        st.session_state.ara_durak_aktif = False
    if "secili_ara_durak" not in st.session_state or st.session_state.secili_ara_durak not in durak_secenekleri:
        st.session_state.secili_ara_durak = _en_iyi_etiket_bul(durak_secenekleri, arama_indeksi, "Beşiktaş", 2)

    if st.session_state.pop("_temizle_arama", False):
        st.session_state["q_from"] = ""
        st.session_state["q_to"] = ""
        st.session_state["q_via"] = ""

    for q_key in ("q_from", "q_to", "q_via"):
        if q_key not in st.session_state:
            st.session_state[q_key] = ""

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
    if "ilk_acilis_hesaplandi" not in st.session_state:
        st.session_state.ilk_acilis_hesaplandi = False
        st.session_state.otomatik_hesapla = True
    if "otomatik_hesapla" not in st.session_state:
        st.session_state.otomatik_hesapla = False


def _durak_sec_callback(hedef_state_key, arama_input_key, yeni_etiket, otomatik=False):
    st.session_state[hedef_state_key] = yeni_etiket
    st.session_state[arama_input_key] = ""
    if otomatik:
        st.session_state.otomatik_hesapla = True


def rota_set_et(bas_ad, hed_ad, durak_secenekleri, arama_indeksi, hemen_hesapla=True):
    st.session_state.secili_baslangic = _en_iyi_etiket_bul(durak_secenekleri, arama_indeksi, bas_ad, 0)
    st.session_state.secili_hedef = _en_iyi_etiket_bul(durak_secenekleri, arama_indeksi, hed_ad, 1)
    st.session_state._temizle_arama = True
    st.session_state.otomatik_hesapla = hemen_hesapla


def _yazili_aramayi_coz_callback(arama_indeksi):
    """'Rotayı Hesapla' on_click callback'i — widget'lar çizilmeden önce yazılı metni durağa çözer."""
    for state_key, query_key in (
        ("secili_baslangic", "q_from"),
        ("secili_hedef", "q_to"),
        ("secili_ara_durak", "q_via"),
    ):
        if state_key == "secili_ara_durak" and not st.session_state.get("ara_durak_aktif"):
            continue
        yazilan = str(st.session_state.get(query_key, "") or "").strip()
        if yazilan:
            adaylar = durak_ara(yazilan, arama_indeksi, limit=1)
            if adaylar:
                st.session_state[state_key] = adaylar[0]["etiket"]
                st.session_state[query_key] = ""


def _yon_degistir_callback(durak_secenekleri, arama_indeksi):
    _yazili_aramayi_coz_callback(arama_indeksi)
    b_eski = st.session_state.secili_baslangic
    h_eski = st.session_state.secili_hedef
    st.session_state.secili_baslangic = _en_iyi_etiket_bul(durak_secenekleri, arama_indeksi, h_eski, 0)
    st.session_state.secili_hedef = _en_iyi_etiket_bul(durak_secenekleri, arama_indeksi, b_eski, 1)
    st.session_state.q_from = ""
    st.session_state.q_to = ""
    st.session_state.otomatik_hesapla = True


def render_stop_search_box(
    *,
    rol_baslik,
    nokta_rengi,
    state_key,
    query_key,
    placeholder,
    arama_indeksi,
    etiket_bilgi,
):
    """
    10.000 elemanlı hantal selectbox yerine gerçek yazarak durak arama alanı.
    """
    secili_etiket = st.session_state[state_key]
    bilgi = etiket_bilgi.get(secili_etiket, {})
    rozet_str = bilgi.get("rozet", "🚌 Toplu Taşıma")
    hat_str = f" · Hatlar: {bilgi['hat_ornekleri']}" if bilgi.get("hat_ornekleri") else ""
    semt_str = f" · {bilgi['semt']}" if bilgi.get("semt") and f"({bilgi['semt']})" not in secili_etiket else ""

    st.markdown(
        f"""
        <div class="stop-field-header">
            <span class="stop-role" style="color:{nokta_rengi};">
                <span class="role-dot" style="background:{nokta_rengi};"></span>{html.escape(rol_baslik)}
            </span>
        </div>
        <div class="selected-stop-banner">
            <div>
                <div class="selected-stop-name">{html.escape(secili_etiket)}</div>
                <div class="selected-stop-meta">{html.escape(rozet_str + semt_str + hat_str)}</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    sorgu = st.text_input(
        rol_baslik,
        key=query_key,
        placeholder=placeholder,
        label_visibility="collapsed",
    )

    temiz_sorgu = sorgu.strip()
    if temiz_sorgu:
        eslesmeler = durak_ara(temiz_sorgu, arama_indeksi, limit=6)
        if not eslesmeler:
            st.caption("⚠️ Eşleşen durak bulunamadı. Farklı birkaç harf veya semt adı deneyin.")
        else:
            st.caption(f"🔎 **'{temiz_sorgu}'** için {len(eslesmeler)} eşleşme — seçmek için tıklayın:")
            for idx, kayit in enumerate(eslesmeler):
                hat_ek = f" · {kayit['hat_ornekleri']}" if kayit["hat_ornekleri"] else f" · {kayit['semt']}"
                buton_metni = f"{kayit['kisa_ikon']}  {kayit['etiket']}{hat_ek}"
                st.button(
                    buton_metni,
                    key=f"pick_{query_key}_{idx}_{kayit['etiket']}",
                    use_container_width=True,
                    type="secondary",
                    on_click=_durak_sec_callback,
                    args=(state_key, query_key, kayit["etiket"], True),
                )


# ====================================================================
# ANA UYGULAMA (SPLIT-SCREEN NAVİGASYON KOKPİTİ)
# ====================================================================

def main():
    st.set_page_config(
        page_title="İstanbul Transit · Akıllı Rota Planlayıcı",
        layout="wide",
        page_icon="🚇",
        initial_sidebar_state="collapsed",
    )
    inject_styles()

    try:
        raw_duraklar, durak_adlari, arama_indeksi, etiket_bilgi, ag_istatistik = get_cached_graph()
    except Exception as exc:
        st.error(f"Ulaşım verileri yüklenemedi: {exc}")
        st.stop()

    init_state(durak_adlari, arama_indeksi)

    # Dinamik trafik kurallarını temiz uygula
    rota_grafi = Graf(raw_duraklar)
    rota_grafi.tum_degisiklikleri_sifirla()
    for k1, k2 in st.session_state.kapali_yollar:
        rota_grafi.yol_kapat(k1, k2)
    for (d1, d2), carpan in st.session_state.yogunluklar.items():
        rota_grafi.yogunluk_guncelle(d1, d2, carpan)

    aktif_kisit = len(st.session_state.kapali_yollar) + len(st.session_state.yogunluklar)

    # ----------------------------------------------------------------
    # 1. ÜST BAR + POPOVER MENÜLER (KAYITLILAR, TRAFİK, NOTLAR)
    # ----------------------------------------------------------------
    kisit_html = (
        f"<span class='status-pill alert'>🚧 {aktif_kisit} Trafik Kısıtı</span>"
        if aktif_kisit
        else ""
    )
    st.markdown(
        f"""
        <div class="topbar">
            <div class="brand-wrap">
                <div class="brand-mark">İT</div>
                <div>
                    <h1 class="brand-title">İSTANBUL TRANSIT</h1>
                    <p class="brand-sub">Metro · Marmaray · Metrobüs · İETT · Şehir Hatları Rota Motoru</p>
                </div>
            </div>
            <div class="status-strip">
                <span class="status-pill">{get_weather()}</span>
                <span class="status-pill">{ag_istatistik['toplam_durak']:,} durak · {ag_istatistik['hat_sayisi']:,} hat</span>
                {kisit_html}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    # Üst hızlı araç çubuğu: Popüler Rotalar + Açılır Popover Menüler
    tb_cols = st.columns([1.15, 1.35, 1.15, 1.1, 1.25, 0.95, 0.95, 0.85])
    for i, (etiket, p_bas, p_hed) in enumerate(HIZLI_ROTALAR):
        if tb_cols[i].button(etiket, key=f"quick_{i}", use_container_width=True, type="secondary"):
            rota_set_et(p_bas, p_hed, durak_adlari, arama_indeksi, hemen_hesapla=True)
            st.rerun()

    with tb_cols[5].popover("⭐ Kayıtlılar", use_container_width=True):
        st.markdown("**⭐ Favori Rotalar**")
        if st.session_state.favoriler:
            for idx, fav in enumerate(list(st.session_state.favoriler)):
                fc1, fc2 = st.columns([5, 1])
                if fc1.button(f"{fav['from']} → {fav['to']}", key=f"pfav_{idx}", use_container_width=True):
                    rota_set_et(fav["from"], fav["to"], durak_adlari, arama_indeksi, hemen_hesapla=True)
                    st.rerun()
                if fc2.button("✕", key=f"pfav_x_{idx}"):
                    st.session_state.favoriler.pop(idx)
                    st.rerun()
        else:
            st.caption("Henüz favori rota eklemediniz.")

        st.divider()
        st.markdown("**🕒 Son Aramalar**")
        if st.session_state.search_history:
            for idx, item in enumerate(reversed(st.session_state.search_history[-6:])):
                if st.button(
                    f"↺ {item['from']} → {item['to']}",
                    key=f"phist_{idx}_{item['timestamp']}",
                    use_container_width=True,
                ):
                    rota_set_et(item["from"], item["to"], durak_adlari, arama_indeksi, hemen_hesapla=True)
                    st.rerun()
        else:
            st.caption("Henüz arama geçmişi yok.")

    with tb_cols[6].popover("🚧 Trafik", use_container_width=True):
        st.markdown("**🚧 Canlı Trafik & Yol Kapatma**")
        st.caption("Durak adını yazarak bağlantı kapatabilir veya yoğunluk çarpanı verebilirsiniz.")
        sim_q1 = st.text_input("1. Durak ara", placeholder="Örn: Mecidiyeköy", key="sim_q1")
        sim_q2 = st.text_input("2. Durak ara", placeholder="Örn: Zincirlikuyu", key="sim_q2")
        aday_1 = [k["etiket"] for k in durak_ara(sim_q1, arama_indeksi, limit=8)]
        aday_2 = [k["etiket"] for k in durak_ara(sim_q2, arama_indeksi, limit=8)]
        s_d1 = st.selectbox("Seçilen 1. Durak", aday_1, key="sim_sel1") if aday_1 else None
        s_d2 = st.selectbox("Seçilen 2. Durak", aday_2, key="sim_sel2") if aday_2 else None
        sim_carpan = st.slider("Yoğunluk çarpanı", 1.5, 5.0, 2.5, 0.5)

        sc1, sc2 = st.columns(2)
        if sc1.button("🚧 Yolu Kapat", use_container_width=True) and s_d1 and s_d2:
            if rota_grafi.yol_kapat(s_d1, s_d2):
                if (s_d1, s_d2) not in st.session_state.kapali_yollar:
                    st.session_state.kapali_yollar.append((s_d1, s_d2))
                st.session_state.otomatik_hesapla = True
                st.rerun()
            else:
                st.warning("Doğrudan komşu bağlantı bulunamadı.")
        if sc2.button("🚦 Yoğunluk Ver", use_container_width=True) and s_d1 and s_d2:
            if rota_grafi.yogunluk_guncelle(s_d1, s_d2, sim_carpan):
                st.session_state.yogunluklar[(s_d1, s_d2)] = sim_carpan
                st.session_state.otomatik_hesapla = True
                st.rerun()
            else:
                st.warning("Doğrudan komşu bağlantı bulunamadı.")

        if aktif_kisit:
            st.divider()
            for a, b in st.session_state.kapali_yollar:
                st.caption(f"🚧 Kapalı: {a} ↔ {b}")
            for (a, b), val in st.session_state.yogunluklar.items():
                st.caption(f"🚦 {val:.1f}x Yoğun: {a} ↔ {b}")
            if st.button("♻️ Tüm Kısıtları Sıfırla", use_container_width=True):
                st.session_state.kapali_yollar = []
                st.session_state.yogunluklar = {}
                rota_grafi.tum_degisiklikleri_sifirla()
                st.session_state.otomatik_hesapla = True
                st.rerun()

    with tb_cols[7].popover("💬 Notlar", use_container_width=True):
        st.markdown("**💬 Görüş & Topluluk Notları**")
        with st.form("comment_form", clear_on_submit=True):
            c_name = st.text_input("Adınız", placeholder="Adınız")
            c_msg = st.text_area("Notunuz", placeholder="Güzergâh veya uygulama hakkında not bırakın...", height=70)
            if st.form_submit_button("Kaydet", use_container_width=True):
                if c_name.strip() and c_msg.strip():
                    save_comment(c_name, c_msg)
                    st.success("Teşekkürler!")
                    st.rerun()
        for c in load_comments()[:4]:
            st.caption(f"**{c.get('name', 'Anonim')}** ({c.get('date', '')}): {c.get('comment', '')}")

    # ----------------------------------------------------------------
    # 2. ANA İKİ SÜTUNLU KOKPİT: SOL (ARAMA + YOL TARİFİ) | SAĞ (ÖZET + HARİTA)
    # ----------------------------------------------------------------
    col_left, col_right = st.columns([1.02, 1.48], gap="medium")

    with col_left:
        with st.container(border=True):
            # A. KALKIŞ DURAĞI YAZARAK ARAMA
            render_stop_search_box(
                rol_baslik="Kalkış Durağı",
                nokta_rengi="#059669",
                state_key="secili_baslangic",
                query_key="q_from",
                placeholder="🔎 Kalkış durağı yazın (ör: Kadıköy, Üsküdar, M4, 500T)...",
                arama_indeksi=arama_indeksi,
                etiket_bilgi=etiket_bilgi,
            )

            # B. ORTA HIZLI EYLEM ÇUBUĞU (YÖN DEĞİŞTİR · ARA DURAK · RASTGELE)
            act1, act2, act3 = st.columns([1.1, 1.15, 1.0])
            act1.button(
                "⇅ Yön Değiştir",
                use_container_width=True,
                type="secondary",
                on_click=_yon_degistir_callback,
                args=(durak_adlari, arama_indeksi),
            )

            ara_etiket = "➖ Ara Durağı Kaldır" if st.session_state.ara_durak_aktif else "➕ Ara Durak"
            if act2.button(ara_etiket, use_container_width=True, type="secondary"):
                st.session_state.ara_durak_aktif = not st.session_state.ara_durak_aktif
                st.session_state._temizle_arama = True
                st.rerun()

            if act3.button("🎲 Rastgele", use_container_width=True, type="secondary"):
                sec_havuz = [k["etiket"] for k in arama_indeksi[:250]]
                a, b = random.sample(sec_havuz, 2)
                rota_set_et(a, b, durak_adlari, arama_indeksi, hemen_hesapla=True)
                st.rerun()

            # (İsteğe Bağlı) ARA DURAK YAZARAK ARAMA
            if st.session_state.ara_durak_aktif:
                render_stop_search_box(
                    rol_baslik="Ara Durak (Uğrak Noktası)",
                    nokta_rengi="#d97706",
                    state_key="secili_ara_durak",
                    query_key="q_via",
                    placeholder="🔎 Uğranacak ara durağı yazın (ör: Beşiktaş)...",
                    arama_indeksi=arama_indeksi,
                    etiket_bilgi=etiket_bilgi,
                )

            # C. VARIŞ DURAĞI YAZARAK ARAMA
            render_stop_search_box(
                rol_baslik="Varış Durağı",
                nokta_rengi="#dc2626",
                state_key="secili_hedef",
                query_key="q_to",
                placeholder="🔎 Varış durağı yazın (ör: Taksim, Sabiha Gökçen, Medeniyet)...",
                arama_indeksi=arama_indeksi,
                etiket_bilgi=etiket_bilgi,
            )

            st.divider()

            # D. ULAŞIM MODU HAPLARI + KART TİPİ + SAAT / YÜRÜME
            tum_mod_etiketleri = list(ULASIM_MOD_SECENEKLERI.keys())
            if hasattr(st, "pills"):
                secilen_mod_etiketleri = st.pills(
                    "Ulaşım Araçları",
                    tum_mod_etiketleri,
                    default=tum_mod_etiketleri,
                    selection_mode="multi",
                )
            else:
                secilen_mod_etiketleri = st.multiselect(
                    "Ulaşım Araçları",
                    tum_mod_etiketleri,
                    default=tum_mod_etiketleri,
                )
            izinli_turler = [ULASIM_MOD_SECENEKLERI[m] for m in (secilen_mod_etiketleri or [])]

            opt_c1, opt_c2, opt_c3 = st.columns([1.5, 1.0, 1.1])
            with opt_c1:
                tarife_adi = st.selectbox(
                    "💳 İstanbulkart",
                    list(YOLCU_TARIFELERI.keys()),
                    index=0,
                )
            with opt_c2:
                kalkis_secim = st.time_input("🕐 Kalkış", value=datetime.now().time())
                kalkis_dt = datetime.combine(datetime.today(), kalkis_secim)
            with opt_c3:
                max_yurume_dk = st.number_input(
                    "🚶 Maks. Yürüme (dk)",
                    min_value=4,
                    max_value=25,
                    value=12,
                    step=2,
                )

            hesapla_basildi = st.button(
                "Rotayı Hesapla →",
                type="primary",
                use_container_width=True,
                on_click=_yazili_aramayi_coz_callback,
                args=(arama_indeksi,),
            )

    # ----------------------------------------------------------------
    # 3. ROTA HESAPLAMA
    # ----------------------------------------------------------------
    baslangic = st.session_state.secili_baslangic
    hedef = st.session_state.secili_hedef
    ara_durak = st.session_state.secili_ara_durak if st.session_state.ara_durak_aktif else None

    hemen_calistir = hesapla_basildi or st.session_state.otomatik_hesapla
    st.session_state.otomatik_hesapla = False
    st.session_state.ilk_acilis_hesaplandi = True

    if hemen_calistir:
        if baslangic == hedef:
            st.toast("Kalkış ve varış durağı aynı olamaz.", icon="⚠️")
        elif ara_durak and ara_durak in (baslangic, hedef):
            st.toast("Ara durak kalkış veya varış durağıyla aynı olamaz.", icon="⚠️")
        elif not izinli_turler:
            st.toast("Lütfen en az bir ulaşım aracını seçili bırakın.", icon="⚠️")
        else:
            if not hesapla_basildi:
                # İlk açılış kaydını geçmişe ekleme, kullanıcı aksiyonlarını ekle
                pass
            if (
                not st.session_state.search_history
                or st.session_state.search_history[-1]["from"] != baslangic
                or st.session_state.search_history[-1]["to"] != hedef
            ):
                st.session_state.search_history.append(
                    {
                        "from": baslangic,
                        "to": hedef,
                        "timestamp": datetime.now().strftime("%H:%M:%S"),
                    }
                )

            with st.spinner("Güzergâh hesaplanıyor..."):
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
            }

    # ----------------------------------------------------------------
    # 4. SONUÇLARIN SOL VE SAĞ SÜTUNLARA YERLEŞTİRİLMESİ
    # ----------------------------------------------------------------
    alternatifler = st.session_state.alternatifler

    if alternatifler:
        # Kart tipi veya kalkış saati değiştiyse ücret ve saatleri anında yenile
        for alt in alternatifler:
            fiyat, detaylar, sure_dk, mesafe_km = calculate_price_and_details(
                alt["rota"], raw_duraklar, tarife_adi=tarife_adi, kalkis_saati=kalkis_dt
            )
            alt["fiyat"] = fiyat
            alt["detaylar"] = detaylar
            alt["sure"] = sure_dk
            alt["dist"] = mesafe_km
            alt["varis_saati"] = (kalkis_dt + timedelta(minutes=sure_dk)).strftime("%H:%M")

        # SOL SÜTUNUN ALT KISMI: ALTERNATİF SEÇİCİ + DİKEY METRO ŞEMASI YOL TARİFİ
        with col_left:
            if len(alternatifler) > 1:
                alt_secenek_metinleri = [
                    f"{' / '.join(a['etiketler'])} · {a['sure']:.0f} dk ({a['aktarma']} akt)"
                    for a in alternatifler
                ]
                secili_idx = min(st.session_state.aktif_alt_idx, len(alternatifler) - 1)
                if hasattr(st, "segmented_control"):
                    secilen_alt = st.segmented_control(
                        "Alternatif Rotalar",
                        alt_secenek_metinleri,
                        default=alt_secenek_metinleri[secili_idx],
                        label_visibility="collapsed",
                    )
                    if secilen_alt in alt_secenek_metinleri:
                        st.session_state.aktif_alt_idx = alt_secenek_metinleri.index(secilen_alt)
                else:
                    secilen_alt = st.radio(
                        "Alternatif Rotalar",
                        alt_secenek_metinleri,
                        index=secili_idx,
                        horizontal=True,
                        label_visibility="collapsed",
                    )
                    st.session_state.aktif_alt_idx = alt_secenek_metinleri.index(secilen_alt)

            res = alternatifler[min(st.session_state.aktif_alt_idx, len(alternatifler) - 1)]

            st.markdown("##### 🧭 Adım Adım Güzergâh Şeması")
            toplam_adim = len(res["detaylar"])
            for idx, step in enumerate(res["detaylar"], 1):
                cizgi_html = (
                    f"<div class='diagram-line' style='background:{step['color']};'></div>"
                    if idx < toplam_adim
                    else ""
                )
                alt_bilgi = (
                    f" · Diğer hatlar: <b>{', '.join(html.escape(x) for x in step['alt_lines'])}</b>"
                    if step.get("alt_lines")
                    else ""
                )
                ara_durak_html = ""
                if len(step["passed_stops"]) > 2:
                    zincir = " → ".join(html.escape(s) for s in step["passed_stops"])
                    ara_durak_html = (
                        f"<details class='pass-list'>"
                        f"<summary>{len(step['passed_stops'])} ara durağı gör</summary>"
                        f"<div class='pass-list-box'>{zincir}</div>"
                        f"</details>"
                    )

                st.markdown(
                    f"""
                    <div class="diagram-step">
                        <div class="diagram-time">{step['start_clock']}</div>
                        <div class="diagram-rail">
                            <div class="diagram-node" style="background:{step['color']};"></div>
                            {cizgi_html}
                        </div>
                        <div class="diagram-body">
                            <div class="diagram-head">
                                <span class="line-sign" style="background:{step['color']};">
                                    {step['icon']} {html.escape(step['badge'])}
                                </span>
                                <span class="fare-tag">{html.escape(step['price_label'])}</span>
                            </div>
                            <div class="diagram-stops">
                                {html.escape(step['from'])} <span style="color:#94a3b8;">→</span> {html.escape(step['to'])}
                            </div>
                            <div class="diagram-sub">
                                {html.escape(step['type_name'])} · {step['stops_count']} durak · {step['time']:.0f} dk ({step['end_clock']} varış) · {step['dist']:.1f} km{alt_bilgi}
                            </div>
                            {ara_durak_html}
                        </div>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )

        # SAĞ SÜTUN: 4'LÜ ÖZET METRİK ŞERİDİ + HARİTA SAHNESİ
        with col_right:
            meta = st.session_state.son_arama_etiket or {"from": baslangic, "to": hedef, "via": ara_durak}
            aktarma_metni = "Aktarmasız" if res["aktarma"] == 0 else f"{res['aktarma']} Aktarma"
            tarife_etiket = YOLCU_TARIFELERI.get(tarife_adi, {}).get("tam_ad", tarife_adi)

            st.markdown(
                f"""
                <div class="summary-strip">
                    <div class="stat-tile">
                        <div class="stat-kicker">SÜRE & VARIŞ</div>
                        <div class="stat-main">{res['sure']:.0f} dk</div>
                        <div class="stat-foot">Tahmini varış {res['varis_saati']}</div>
                    </div>
                    <div class="stat-tile">
                        <div class="stat-kicker">İSTANBULKART</div>
                        <div class="stat-main">{res['fiyat']:.2f} ₺</div>
                        <div class="stat-foot">{html.escape(tarife_etiket)}</div>
                    </div>
                    <div class="stat-tile">
                        <div class="stat-kicker">HAT & YÜRÜYÜŞ</div>
                        <div class="stat-main">{aktarma_metni}</div>
                        <div class="stat-foot">🚶 {res['yurume_dk']:.0f} dk yürüyüş · {res['kalori']:.0f} kcal</div>
                    </div>
                    <div class="stat-tile eco-tile">
                        <div class="stat-kicker">MESAFE & EKOLOJİ</div>
                        <div class="stat-main">{res['dist']:.1f} km</div>
                        <div class="stat-foot">🌱 {res['co2']:.2f} kg CO₂ tasarrufu</div>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

            # Üst harita başlığı + Favorile & İndir butonları
            mh1, mh2, mh3 = st.columns([2.7, 1.0, 1.1], vertical_alignment="center")
            via_ek = f" ({meta['via']} üzerinden)" if meta.get("via") else ""
            mh1.markdown(f"**📍 {meta['from']} → {meta['to']}**{via_ek} · `{res['hat_zinciri']}`")

            fav_obj = {"from": meta["from"], "to": meta["to"]}
            zaten_fav = fav_obj in st.session_state.favoriler
            if mh2.button(
                "★ Kayıtlı" if zaten_fav else "☆ Kaydet",
                use_container_width=True,
                type="secondary",
                disabled=zaten_fav,
            ):
                st.session_state.favoriler.append(fav_obj)
                st.rerun()

            mh3.download_button(
                "📥 Tarifi İndir",
                data=yol_tarifi_metni_uret(meta["from"], meta["to"], res, tarife_etiket),
                file_name="istanbul_transit_rota.txt",
                mime="text/plain",
                use_container_width=True,
            )

            harita = draw_advanced_route_map(res["detaylar"], secili_tik=st.session_state.harita_tik)
            harita_cikti = None
            if harita:
                harita_cikti = st_folium(
                    harita,
                    use_container_width=True,
                    height=585,
                    returned_objects=["last_clicked"],
                    key="ana_rota_haritasi",
                )

            st.markdown(
                """
                <div class="legend-row">
                    <div class="legend-group">
                        <span class="legend-dot"><span class="swatch" style="background:#e11d48;"></span>Metro / Raylı</span>
                        <span class="legend-dot"><span class="swatch" style="background:#d97706;"></span>Metrobüs</span>
                        <span class="legend-dot"><span class="swatch" style="background:#1d4ed8;"></span>İETT Otobüs</span>
                        <span class="legend-dot"><span class="swatch" style="background:#0284c7;"></span>Şehir Hatları</span>
                        <span class="legend-dot"><span class="swatch" style="background:#64748b;"></span>Yürüyüş</span>
                    </div>
                    <span>Haritada bir noktaya tıklayarak en yakın durağı seçebilirsiniz</span>
                </div>
                """,
                unsafe_allow_html=True,
            )

    else:
        with col_right:
            if alternatifler is not None and len(alternatifler) == 0:
                st.error(
                    "Seçilen ulaşım filtreleri ve yürüme sınırıyla bu iki durak arasında bağlantı bulunamadı. "
                    "Maksimum yürüme süresini artırmayı veya kapalı ulaşım modlarını açmayı deneyin."
                )
            kesif_harita = draw_overview_map(secili_tik=st.session_state.harita_tik)
            harita_cikti = st_folium(
                kesif_harita,
                use_container_width=True,
                height=620,
                returned_objects=["last_clicked"],
                key="kesif_haritasi",
            )

    # ----------------------------------------------------------------
    # 5. HARİTADAN TIKLAYARAK EN YAKIN DURAĞI SEÇME
    # ----------------------------------------------------------------
    if "harita_cikti" in locals() and harita_cikti and harita_cikti.get("last_clicked"):
        tik = harita_cikti["last_clicked"]
        lat_t, lon_t = tik.get("lat"), tik.get("lng")
        if lat_t is not None and lon_t is not None:
            st.session_state.harita_tik = [lat_t, lon_t]
            yakinlar = en_yakin_duraklar(lat_t, lon_t, raw_duraklar, limit=3, max_mesafe_m=2000.0)
            if yakinlar:
                mesafe_m, en_yakin = yakinlar[0]
                uygun_etiket = _en_iyi_etiket_bul(durak_adlari, arama_indeksi, en_yakin.ad, 0)
                with col_right:
                    with st.container(border=True):
                        mc1, mc2, mc3 = st.columns([2.6, 1.15, 1.15], vertical_alignment="center")
                        mc1.markdown(
                            f"📍 **Haritadan seçilen en yakın durak:** `{uygun_etiket}` *({mesafe_m:.0f} m)*"
                        )
                        if mc2.button("🟢 Kalkış Yap", use_container_width=True):
                            rota_set_et(uygun_etiket, st.session_state.secili_hedef, durak_adlari, arama_indeksi, hemen_hesapla=True)
                            st.rerun()
                        if mc3.button("🔴 Varış Yap", use_container_width=True):
                            rota_set_et(st.session_state.secili_baslangic, uygun_etiket, durak_adlari, arama_indeksi, hemen_hesapla=True)
                            st.rerun()


if __name__ == "__main__":
    main()