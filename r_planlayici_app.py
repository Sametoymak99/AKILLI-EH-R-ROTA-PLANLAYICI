import csv
import heapq
from collections import deque, defaultdict, Counter
import math
import json
import os
import pickle
import re
from itertools import count


# ====================================================================
# I. VERİ YAPILARI (SINIFLAR)
# ====================================================================

class Durak:
    """Grafikteki bir düğümü (Node) temsil eder."""

    def __init__(self, id, ad, enlem, boylam):
        self.id = id
        self.ad = ad
        self.lat = enlem
        self.lon = boylam
        self.komsular = {}

    def __repr__(self):
        return f"Durak(ID: {self.id}, Ad: {self.ad})"


class Graf:
    """Graf yapısı ve dinamik yol kapatma fonksiyonunu içerir."""

    def __init__(self, duraklar_sozlugu):
        self.duraklar = duraklar_sozlugu

    def _ids_bul(self, ad):
        hedef = isim_anahtari(ad)
        tam = [d.id for d in self.duraklar.values() if d.ad == ad]
        if tam:
            return tam
        return [d.id for d in self.duraklar.values() if isim_anahtari(d.ad) == hedef]

    def yol_kapat(self, durak1_ad, durak2_ad):
        """Dinamik Kenar Kaldırma: İki durak arasındaki yolu geçici olarak kapatır."""
        ids1 = self._ids_bul(durak1_ad)
        ids2 = self._ids_bul(durak2_ad)
        if not ids1 or not ids2:
            return False

        def kapat_kenar(g_durak, target_id):
            if target_id in g_durak.komsular:
                val = list(g_durak.komsular[target_id])
                if len(val) >= 3:
                    val[2] = False
                    g_durak.komsular[target_id] = tuple(val)
                    return True
            return False

        degisti = False
        for id1 in ids1:
            for id2 in ids2:
                degisti = kapat_kenar(self.duraklar[id1], id2) or degisti
                degisti = kapat_kenar(self.duraklar[id2], id1) or degisti
        return degisti

    def yogunluk_guncelle(self, durak1_ad, durak2_ad, yeni_yogunluk):
        """Canlı Yoğunluk Puanı: Belirtilen yolun yoğunluk katsayısını günceller."""
        ids1 = self._ids_bul(durak1_ad)
        ids2 = self._ids_bul(durak2_ad)
        if not ids1 or not ids2:
            return False

        def guncelle_kenar(g_durak, target_id):
            if target_id in g_durak.komsular:
                val = list(g_durak.komsular[target_id])
                if len(val) >= 2:
                    val[1] = yeni_yogunluk
                    g_durak.komsular[target_id] = tuple(val)
                    return True
            return False

        degisti = False
        for id1 in ids1:
            for id2 in ids2:
                degisti = guncelle_kenar(self.duraklar[id1], id2) or degisti
                degisti = guncelle_kenar(self.duraklar[id2], id1) or degisti
        return degisti

    def tum_degisiklikleri_sifirla(self):
        """Kapatılan yolları ve yoğunluk çarpanlarını varsayılana döndürür."""
        for d in self.duraklar.values():
            for k, val in list(d.komsular.items()):
                v = list(val)
                if len(v) >= 3 and (v[1] != 1.0 or not v[2]):
                    v[1] = 1.0
                    v[2] = True
                    d.komsular[k] = tuple(v)


# ====================================================================
# II. VERİ YÖNETİMİ
# ====================================================================

def veri_oku(dosya_adi="stops.csv"):
    """stops.csv dosyasını okur ve Durak objelerini oluşturur."""
    duraklar_sozlugu = {}

    try:
        # 🔑 KRİTİK DÜZELTME: Dosya aslında UTF-8. (Eskiden 'cp1254' ile okunuyordu ve
        # "Kadï¿½kï¿½y" gibi bozuk isimler oluşuyordu.) Kayıp karakterler (�)
        # daha sonra isimleri_onar() ile tamir edilir.
        with open(dosya_adi, 'r', encoding='utf-8-sig', errors='replace') as file:
            reader = csv.DictReader(file, delimiter=',')

            for row in reader:
                try:
                    stop_id = int(row['stop_id'])
                except ValueError:
                    continue

                stop_name = row['stop_name'].strip()
                if not stop_name:
                    continue

                try:
                    stop_lat = float(row['stop_lat'])
                    stop_lon = float(row['stop_lon'])
                except ValueError:
                    continue

                yeni_durak = Durak(stop_id, stop_name, stop_lat, stop_lon)
                yeni_durak.stop_url = row.get('stop_url', '') # Link bilgisini sakla
                yeni_durak.stop_code = (row.get('stop_code') or '').strip()
                yeni_durak.kaynak = "csv"
                duraklar_sozlugu[stop_id] = yeni_durak

        return duraklar_sozlugu

    except FileNotFoundError:
        raise FileNotFoundError(f"❌ Hata: {dosya_adi} dosyası bulunamadı.")
    except Exception as e:
        raise Exception(f"Veri okuma hatası: {e}")

    # Bu satırlar normalde return'den sonra erişilmez ama mantık akışı için burada duruyor (asıl çağıran yerde yapılacak)
    return duraklar_sozlugu


def import_geojson_stops(duraklar_sozlugu, geojson_path):
    """GeoJSON dosyasındaki Point feature'larını durak olarak ekler."""
    if not os.path.exists(geojson_path):
        return duraklar_sozlugu
        
    try:
        if os.path.getsize(geojson_path) == 0:
            return duraklar_sozlugu

        with open(geojson_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            
        print(f"Info: {geojson_path} durakları taranıyor...")
        
        max_id = 0
        if duraklar_sozlugu:
            max_id = max(duraklar_sozlugu.keys())
        
        eklenen = 0
        for feature in data.get('features', []):
            geometry = feature.get('geometry', {})
            props = feature.get('properties', {})
            
            if geometry.get('type') != 'Point':
                continue
                
            coords = geometry.get('coordinates', [])
            if not coords or len(coords) < 2:
                continue
                
            lon, lat = coords[0], coords[1]
            name = (props.get('ISKELE_AD') or props.get('ADI') or props.get('ISTASYON')
                    or props.get('stop_name') or props.get('name') or "Bilinmeyen Durak")
            name = str(name).strip() or "Bilinmeyen Durak"
            
            # Simple ID generation
            # NOT: ID'ler sıralı üretilir; .cache dosyaları bu sıraya bağlıdır.
            max_id += 1
            yeni_durak = Durak(max_id, name, lat, lon)
            yeni_durak.kaynak = os.path.basename(geojson_path)
            yeni_durak.stop_code = str(props.get('DURAK_KODU') or '')
            duraklar_sozlugu[max_id] = yeni_durak
            eklenen += 1
            
        print(f"--> {geojson_path}: {eklenen} yeni durak eklendi.")
            
    except Exception as e:
        print(f"Hata ({geojson_path}): {e}")

    return duraklar_sozlugu


# --------------------------------------------------------------------
# Türkçe yardımcıları ve bozuk isim onarımı
# --------------------------------------------------------------------

BOZUK_KARAKTER = "\ufffd"
_TR_ADAY_KARAKTERLER = "ıişğüöç"


def tr_lower(s):
    """Türkçe kurallarına uygun küçük harf (I→ı, İ→i)."""
    return str(s).replace("I", "ı").replace("İ", "i").lower()


def tr_upper(s):
    """Türkçe kurallarına uygun büyük harf (i→İ, ı→I)."""
    return str(s).replace("i", "İ").replace("ı", "I").upper()


def isim_anahtari(s):
    """Arama/eşleştirme için normalize edilmiş anahtar (boşluk, nokta, tire yok)."""
    return re.sub(r"[\s\-\.\'’,()/]+", "", tr_lower(s))


_KELIME_AYIR = re.compile(r"([^\w\ufffd]+)")


def _sozluk_olustur(isimler):
    sayac = Counter()
    for isim in isimler:
        if not isim or BOZUK_KARAKTER in isim:
            continue
        for kelime in _KELIME_AYIR.split(tr_lower(isim)):
            if kelime and kelime.isalnum():
                sayac[kelime] += 1
    # Sık görülen kısaltmalar
    for ek in ["iskele", "ih", "şh", "istanbul", "durağı", "minibüs", "köyü", "çarşı", "çeşme",
               "lisesi", "ilkokulu", "ortaokulu", "camii", "sağlık", "ocağı", "kavşağı", "girişi"]:
        sayac[ek] += 50
    uzunluga_gore = defaultdict(list)
    ikililer = Counter()
    for kelime, frekans in sayac.most_common():
        uzunluga_gore[len(kelime)].append((kelime, frekans))
        k = f"^{kelime}$"
        for a, b in zip(k, k[1:]):
            ikililer[a + b] += frekans
    uzunluga_gore["__ikili__"] = ikililer
    return uzunluga_gore


def _kelime_onar(kelime, sozluk, onbellek):
    if BOZUK_KARAKTER not in kelime:
        return kelime
    if kelime in onbellek:
        return onbellek[kelime]

    kucuk = tr_lower(kelime)
    desen = re.compile("".join(f"[{_TR_ADAY_KARAKTERLER}]" if ch == BOZUK_KARAKTER else re.escape(ch)
                               for ch in kucuk))
    eslesme = None
    for aday, _ in sozluk.get(len(kucuk), []):  # frekansa göre sıralı
        if desen.fullmatch(aday):
            eslesme = aday
            break

    if eslesme is None and len(kucuk) >= 4:
        # Kesilmiş isimler (ör. "KAV�A�" -> "KAVŞAĞI"): önek eşleşmesi
        en_iyi = (0, None)
        for uzunluk in range(len(kucuk) + 1, len(kucuk) + 6):
            for aday, frekans in sozluk.get(uzunluk, []):
                if frekans > en_iyi[0] and desen.match(aday):
                    en_iyi = (frekans, aday)
                    break
        eslesme = en_iyi[1]

    if eslesme is None:
        # Harf ikilisi (bigram) istatistiğine göre en olası Türkçe karakter
        ikililer = sozluk.get("__ikili__", Counter())
        harfler_k = list(f"^{kucuk}$")
        for i, ch in enumerate(harfler_k):
            if ch == BOZUK_KARAKTER:
                onceki, sonraki = harfler_k[i - 1], harfler_k[i + 1]
                harfler_k[i] = max(_TR_ADAY_KARAKTERLER,
                                   key=lambda c: (ikililer[onceki + c] + 1) * (ikililer[c + sonraki] + 1))
        eslesme = "".join(harfler_k[1:-1])

    harfler = [c for c in kelime if c.isalpha()]
    tamami_buyuk = bool(harfler) and all(c == tr_upper(c) for c in harfler)

    sonuc = []
    for i, ch in enumerate(kelime):
        if ch != BOZUK_KARAKTER:
            sonuc.append(ch)
            continue
        yeni = eslesme[i]
        if tamami_buyuk or i == 0:
            yeni = tr_upper(yeni)
        sonuc.append(yeni)
    onarilmis = "".join(sonuc)
    onbellek[kelime] = onarilmis
    return onarilmis


def isimleri_onar(duraklar_sozlugu, ek_isimler=()):
    """
    stops.csv'de kaybolmuş Türkçe karakterleri (�) temiz kaynaklardaki
    (busstation/maristation/metro listesi) kelimelere bakarak geri getirir.
    """
    temiz = [d.ad for d in duraklar_sozlugu.values()] + list(ek_isimler)
    sozluk = _sozluk_olustur(temiz)
    onbellek = {}
    onarilan = 0
    for d in duraklar_sozlugu.values():
        if BOZUK_KARAKTER in d.ad:
            parcalar = _KELIME_AYIR.split(d.ad)
            d.ad = "".join(_kelime_onar(p, sozluk, onbellek) for p in parcalar)
            onarilan += 1
    print(f"--> {onarilan} bozuk durak ismi onarıldı.")
    return duraklar_sozlugu


def haversine_distance(lat1, lon1, lat2, lon2):
    """İki nokta arasındaki kuş uçuşu mesafeyi (metre) hesaplar."""
    R = 6371000  # Dünya yarıçapı (metre)
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)

    a = math.sin(delta_phi / 2) ** 2 + \
        math.cos(phi1) * math.cos(phi2) * \
        math.sin(delta_lambda / 2) ** 2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))
    return R * c


def process_geojson_routes(duraklar_sozlugu, geojson_path, transport_type="bus"):
    """
    GeoJSON dosyasındaki hatları okur ve durakları eşleştirerek kenar ekler.
    Optimization V2: Point-Based Grid Search + Caching
    Updated: Stores Line Name
    """
    # Cache V19 Minutes Fix
    cache_path = geojson_path + ".cache_v19_minutes_fix"

    # ÖNEMLİ: bus.geojson repoda yok, sadece önbelleği var. Eskiden GeoJSON
    # bulunamayınca fonksiyon hemen dönüyordu ve HİÇ otobüs hattı yüklenmiyordu.
    # Ayrıca git clone sonrası dosya tarihleri (mtime) güvenilir değil; önbellek
    # varsa doğrudan onu kullanıyoruz.
    if os.path.exists(cache_path):
        try:
            print(f"Info: {geojson_path} için önbellek (v19_minutes_fix) yükleniyor...")
            with open(cache_path, 'rb') as f:
                cached_edges = pickle.load(f)
                
            count = 0
            for d_id, komsular in cached_edges.items():
                if d_id in duraklar_sozlugu:
                    duraklar_sozlugu[d_id].komsular.update(komsular)
                    count += 1
            print(f"--> Cache'den {count} durak bağlantısı yüklendi.")
            return duraklar_sozlugu
        except Exception as e:
            print(f"Cache yükleme hatası: {e}, yeniden hesaplanacak.")

    if not os.path.exists(geojson_path):
        print(f"Uyarı: {geojson_path} ve önbelleği bulunamadı, atlanıyor.")
        return duraklar_sozlugu

    try:
        if os.path.getsize(geojson_path) == 0: return duraklar_sozlugu

        print(f"Info: {geojson_path} - JSON okunuyor...")
        with open(geojson_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
            
        print(f"Info: {geojson_path} - İşleniyor (Optimizasyon V2)...")
        
        # Grid Index
        CELL_SIZE = 0.003
        grid = defaultdict(list)
        stop_list = list(duraklar_sozlugu.values())
        
        for d in stop_list:
            x = int(d.lon / CELL_SIZE)
            y = int(d.lat / CELL_SIZE)
            grid[(x, y)].append(d)
        
        neighbor_offsets = [(-1,-1), (-1,0), (-1,1), (0,-1), (0,0), (0,1), (1,-1), (1,0), (1,1)]
        
        added_count = 0
        features = data.get('features', [])
        total_features = len(features)
        
        edges_updates = {} # Changed from defaultdict to flat dict for pair keys
        
        for idx, feature in enumerate(features):
            if idx > 0 and idx % 2000 == 0:
                print(f"Processing {idx}/{total_features}...")
                
            props = feature.get('properties', {})
            # Hat İsmi Çıkarma
            raw_hat = str(props.get('HAT_KODU') or props.get('HAT_NO') or props.get('name') or props.get('ref') or "")
            hat_ismi = raw_hat.strip()
            
            if not hat_ismi:
                hat_ismi = transport_type.upper()

            geometry = feature.get('geometry', {})
            g_type = geometry.get('type')
            
            lines_to_process = []
            if g_type == 'LineString':
                lines_to_process.append(geometry.get('coordinates', []))
            elif g_type == 'MultiLineString':
                lines_to_process.extend(geometry.get('coordinates', []))
            else:
                continue
                
            for coords in lines_to_process:
                if not coords: continue
                
                found_indices = [] # Stores (index_on_line, stop_obj)
                last_recorded_id = None
                THRESHOLD = 100.0 # Daha hassas (yan sokaklara atlamasın)
                
                prev_gx, prev_gy = None, None
                local_candidates = []
                
                for i, (lon, lat) in enumerate(coords):
                    gx = int(lon / CELL_SIZE)
                    gy = int(lat / CELL_SIZE)
                    
                    if (gx, gy) != (prev_gx, prev_gy):
                        local_candidates = []
                        for dx, dy in neighbor_offsets:
                            local_candidates.extend(grid.get((gx+dx, gy+dy), []))
                        prev_gx, prev_gy = gx, gy
                    
                    if not local_candidates: continue
                    
                    best_d = None
                    min_dist_to_stop = float('inf')
                    for d in local_candidates:
                        d_dist = haversine_distance(lat, lon, d.lat, d.lon)
                        if d_dist < THRESHOLD and d_dist < min_dist_to_stop:
                            best_d = d
                            min_dist_to_stop = d_dist
                    
                    if best_d and best_d.id != last_recorded_id:
                        found_indices.append((i, best_d))
                        last_recorded_id = best_d.id
                
                if len(found_indices) < 2: continue
                
                for i in range(len(found_indices) - 1):
                    idx1, d1 = found_indices[i]
                    idx2, d2 = found_indices[i+1]
                    
                    if d1.id == d2.id: continue
                        
                    # Gerçek koordinatları al (idx1'den idx2'ye)
                    raw_coords = coords[idx1 : idx2+1]
                    actual_segment_coords = [(c[1], c[0]) for c in raw_coords]

                    # Yol mesafesini gerçek segment üzerinden hesapla
                    dist_m = 0
                    if len(actual_segment_coords) > 1:
                        for k in range(len(actual_segment_coords)-1):
                            dist_m += haversine_distance(actual_segment_coords[k][0], actual_segment_coords[k][1], 
                                                        actual_segment_coords[k+1][0], actual_segment_coords[k+1][1])
                    else:
                        dist_m = haversine_distance(d1.lat, d1.lon, d2.lat, d2.lon)

                    speed_m_min = 350.0 # Default bus
                    final_type = transport_type
                    if transport_type == "metro":
                        speed_m_min = 900.0
                    elif transport_type == "ferry":
                        speed_m_min = 500.0
                    elif transport_type == "bus" and hat_ismi.startswith("34"):
                        final_type = "metrobus"
                        speed_m_min = 700.0
                        
                    time_min = (dist_m / speed_m_min) + 0.5
                    
                    pair_key = (d1.id, d2.id)
                    
                    if pair_key not in edges_updates:
                         edges_updates[pair_key] = {
                             'time': time_min,
                             'lines': set(),
                             'type': final_type,
                             'dist': dist_m,
                             'coords': actual_segment_coords
                         }
                    
                    edges_updates[pair_key]['lines'].add(hat_ismi)
                    if time_min < edges_updates[pair_key]['time']:
                         edges_updates[pair_key]['time'] = time_min
                         # Daha kısa rotanın koordinatlarını tercih et
                         if actual_segment_coords:
                             edges_updates[pair_key]['coords'] = actual_segment_coords
                         
                added_count += 1
        
        print(f"--> {geojson_path}: {added_count} hat segmenti işlendi.")
        
        # Convert temporary dict back to Graph format
        final_updates = defaultdict(dict)
        for (u, v), data in edges_updates.items():
            # Tuple: (sure, yogunluk, durum, tur, line_LIST, path_coords)
            edge_val = (data['time'], 1.0, True, data['type'], list(data['lines']), data.get('coords', []))
            
            final_updates[u][v] = edge_val
            final_updates[v][u] = edge_val
            
            # Duraklara işle
            if u in duraklar_sozlugu: duraklar_sozlugu[u].komsular[v] = edge_val
            if v in duraklar_sozlugu: duraklar_sozlugu[v].komsular[u] = edge_val

        try:
            with open(cache_path, 'wb') as f:
                pickle.dump(final_updates, f)
            print("Info: Rota verileri önbelleğe (cache_v19_minutes_fix) kaydedildi.")
        except Exception as e:
            print(f"Cache yazma hatası: {e}")
            
    except Exception as e:
        print(f"Hata ({geojson_path}): {e}")

    return duraklar_sozlugu


def baglantilari_birlestir_transfer_ile(duraklar_sozlugu, transfer_mesafesi=400.0, yurume_hizi_m_dk=60.0):
    """
    Farklı ağları birbirine bağlamak için yakın duraklar arasına yürüme kenarları ekler.
    Kullanıcı isteği: 1m = 1s (60 m/dk).
    """
    print(f"Info: Transfer bağlantıları ({transfer_mesafesi}m) oluşturuluyor...")
    
    CELL_SIZE = 0.004  # Grid boyutunu biraz büyütelim
    grid = defaultdict(list)
    
    stop_list = list(duraklar_sozlugu.values())
    for d in stop_list:
        x = int(d.lon / CELL_SIZE)
        y = int(d.lat / CELL_SIZE)
        grid[(x, y)].append(d)
        
    neighbor_offsets = [(-1,-1), (-1,0), (-1,1), (0,-1), (0,0), (0,1), (1,-1), (1,0), (1,1)]
    transfer_count = 0
    
    for d1 in stop_list:
        gx, gy = int(d1.lon / CELL_SIZE), int(d1.lat / CELL_SIZE)
        candidates = []
        for dx, dy in neighbor_offsets:
            candidates.extend(grid.get((gx+dx, gy+dy), []))
            
        for d2 in candidates:
            if d1.id == d2.id: continue
            if d2.id in d1.komsular: continue
            
            dist = haversine_distance(d1.lat, d1.lon, d2.lat, d2.lon)
            
            if dist <= transfer_mesafesi:
                # 100m = 1dk (Dakika bazlı hesaplama - KRİTİK)
                yurume_suresi_dk = dist / 100.0
                
                # Fatigue Factor: 1.1x
                yurume_suresi_dk *= 1.1
                
                # Kenar Verisi Format: (sure_dk, yogunluk, durum, tur, hat_LIST, path_coords)
                edge_val = (yurume_suresi_dk, 1.0, True, "walking", ["YURUYUS"], [(d1.lat, d1.lon), (d2.lat, d2.lon)])
                
                d1.komsular[d2.id] = edge_val
                transfer_count += 1
    
    print(f"---> {transfer_count} transfer bağlantısı eklendi.")
    return duraklar_sozlugu


# İstanbul Ana Metro Hatları Listesi (İsim Bazlı Manuel Takviye)
METRO_HATLARI = {
    "M1A": ["Yenikapı", "Aksaray", "Emniyet-Fatih", "Topkapı-Ulubatlı", "Bayrampaşa", "Sağmalcılar", "Kartaltepe", "Otogar", "Terazidere", "Davutpaşa", "Merter", "Zeytinburnu", "Bakırköy", "Ataköy", "Yenibosna", "DTM", "Atatürk Havalimanı"],
    "M1B": ["Otogar", "Esenler", "Üçyüzlü", "Bağcılar Meydan", "Kirazlı"],
    "M2": ["Yenikapı", "Vezneciler", "Haliç", "Şişhane", "Taksim", "Osmanbey", "Şişli", "Gayrettepe", "Levent", "4.Levent", "Sanayi Mahallesi", "İTÜ Ayazağa", "Atatürk Oto Sanayi", "Darüşşafaka", "Hacıosman"],
    "M3": ["Kirazlı", "Yenimahalle", "Mahmutbey", "Bölge Parkı", "Siteler", "Turgut Özal", "İkitelli Sanayi", "İstiklal", "Başak Konutları", "MetroKent", "Onurkent", "Şehir Hastanesi", "Kayaşehir"],
    "M4": ["Kadıköy", "Ayrılık Çeşmesi", "Acıbadem", "Ünalan", "Göztepe", "Yenisahra", "Kozyatağı", "Bostancı", "Küçükyalı", "İdealtepe", "Süreyya Plajı", "Maltepe", "Huzurevi", "Gülsuyu", "Esenkent", "Hastane-Adliye", "Soğanlık", "Kartal", "Yakacık", "Pendik", "Tavşantepe", "Fevzi Çakmak", "Yayalar", "Kurtköy", "Sabiha Gökçen Havalimanı"],
    "M5": ["Üsküdar", "Fıstıkağacı", "Bağlarbaşı", "Altunizade", "Kısıklı", "Bulgurlu", "Ümraniye", "Çarşı", "Yamanevler", "Çakmak", "Ihlamurkuyu", "Altınşehir", "İmam Hatip", "Dudullu", "Necip Fazıl", "Çekmeköy"],
    "M7": ["Yıldız", "Beşiktaş", "Fulya", "Mecidiyeköy", "Çağlayan", "Kağıthane", "Nurtepe", "Alibeyköy", "Çırçır", "Veysel Karani", "Yeşilpınar", "Kazım Karabekir", "Yenimahalle", "Karadeniz Mahallesi", "Tekstilkent", "Oruç Reis", "Göztepe Mahallesi", "Mahmutbey"],
    "M8": ["Bostancı", "Emin Ali Paşa", "Ayşekadın", "Kozyatağı", "Küçükbakkalköy", "İçerenköy", "Kayışdağı", "Mevlana", "İMES", "Modoko", "Dudullu", "Huzur", "Parseller"],
    "M9": ["Ataköy", "Yenibosna", "Çobançeşme", "212", "Doğu Sanayi", "İhlas Yuva", "Mimar Sinan", "Bahariye", "Masko", "İkitelli Sanayi", "Ziya Gökalp", "Olimpiyat"],
    "MARMARAY": ["Halkalı", "Mustafa Kemal", "Küçükçekmece", "Florya", "Florya Akvaryum", "Yeşilköy", "Yeşilyurt", "Ataköy", "Bakırköy", "Yenimahalle", "Zeytinburnu", "Kazlıçeşme", "Yenikapı", "Sirkeci", "Üsküdar", "Ayrılık Çeşmesi", "Söğütlüçeşme", "Feneryolu", "Göztepe", "Erenköy", "Suadiye", "Bostancı", "Küçükyalı", "İdealtepe", "Süreyya Plajı", "Maltepe", "Cevizli", "Atalar", "Başak", "Kartal", "Yunus", "Pendik", "Kaynarca", "Tersane", "Güzelyalı", "Aydıntepe", "İçmeler", "Tuzla", "Çayırova", "Fatih", "Osmangazi", "Darıca", "Gebze"]
}


def baglantilari_kur(duraklar_sozlugu):
    """Bağlantıları kurar - Metro, Metrobüs, Deniz Otobüsü ve Otobüs verilerini yükler."""
    # GeoJSON Import Stops first (nodes)
    duraklar_sozlugu = import_geojson_stops(duraklar_sozlugu, "maristation.geojson")
    duraklar_sozlugu = import_geojson_stops(duraklar_sozlugu, "railwaystation.geojson")
    duraklar_sozlugu = import_geojson_stops(duraklar_sozlugu, "busstation.geojson")
    
    # Metrobüs istasyonlarını ekle (eğer dosya varsa)
    if os.path.exists("metrobusstation.geojson"):
        duraklar_sozlugu = import_geojson_stops(duraklar_sozlugu, "metrobusstation.geojson")

    # Bozuk Türkçe karakterleri onar (metro isim eşleştirmesinden ÖNCE yapılmalı)
    metro_isimleri = [s for hat in METRO_HATLARI.values() for s in hat]
    duraklar_sozlugu = isimleri_onar(duraklar_sozlugu, ek_isimler=metro_isimleri)

    # Metro/Marmaray/Metrobüs Bağlantılarını Otomatik Kur (stops.csv'den)
    # Eğer GeoJSON yoksa, stops.csv içindeki linklerden hatları gruplayıp bağlayalım.
    print("Info: Metro ve Raylı sistem hatları stops.csv'den analiz ediliyor...")
    line_groups = defaultdict(list)
    for d in duraklar_sozlugu.values():
        url = d.__dict__.get('stop_url') or ""
        # stop_url genelde 'https://www.metro.istanbul/...hat=M7' formatında
        if "hat=" in url:
            line_id = url.split("hat=")[-1].split("&")[0]
            line_groups[line_id].append(d)
        # --- METRO/MARMARAY TESPİTİ (Gelişmiş & Manuel Takviye) ---
    print("Info: Metro ve Raylı sistemler senkronize ediliyor...")
    

    # Durak isimlerinden ID'leri hızlıca bulmak için geçici bir tablo
    name_to_ids = defaultdict(list)
    csv_name_to_ids = defaultdict(list)
    for d in duraklar_sozlugu.values():
        clean_name = isim_anahtari(d.ad)
        name_to_ids[clean_name].append(d.id)
        if getattr(d, "kaynak", "") == "csv":
            csv_name_to_ids[clean_name].append(d.id)

    def _metro_kenar_ekle(d1, d2, line_id, time_min):
        mevcut = d1.komsular.get(d2.id)
        if mevcut and mevcut[3] == "metro":
            hatlar = list(mevcut[4]) if isinstance(mevcut[4], list) else ([str(mevcut[4])] if mevcut[4] else [])
            if line_id not in hatlar:
                hatlar.append(line_id)
            d1.komsular[d2.id] = (min(mevcut[0], time_min), mevcut[1], mevcut[2], "metro", hatlar, mevcut[5] if len(mevcut) > 5 else [])
        else:
            d1.komsular[d2.id] = (time_min, 1.0, True, "metro", [line_id], [])

    def _istasyon_adaylari(clean_s, referans_ids):
        tum = list(dict.fromkeys(csv_name_to_ids.get(clean_s, []) + name_to_ids.get(clean_s, [])))
        if not tum and len(clean_s) >= 4:
            for dn, ids in name_to_ids.items():
                if clean_s in dn:
                    tum.extend(ids)
            tum = list(dict.fromkeys(tum))
        if referans_ids and tum:
            yakin = [
                cid for cid in tum
                if any(haversine_distance(duraklar_sozlugu[pid].lat, duraklar_sozlugu[pid].lon,
                                          duraklar_sozlugu[cid].lat, duraklar_sozlugu[cid].lon) < 9000.0
                       for pid in referans_ids)
            ]
            if yakin:
                tum = yakin
            else:
                return []  # Karşı yakadaki adaş durağa atlama; bir sonraki istasyona köprü kur
        # CSV istasyonlarına öncelik ver, en fazla 5 aday tut
        tum.sort(key=lambda cid: (0 if getattr(duraklar_sozlugu[cid], "kaynak", "") == "csv" else 1))
        return tum[:5]

    # --- GEOJSON ROTALARI ---
    if os.path.exists("metrobus.geojson") or os.path.exists("metrobus.geojson.cache_v19_minutes_fix"):
        duraklar_sozlugu = process_geojson_routes(duraklar_sozlugu, "metrobus.geojson", transport_type="metrobus")
    duraklar_sozlugu = process_geojson_routes(duraklar_sozlugu, "railway.geojson", transport_type="metro")
    duraklar_sozlugu = process_geojson_routes(duraklar_sozlugu, "mari.geojson", transport_type="ferry")
    duraklar_sozlugu = process_geojson_routes(duraklar_sozlugu, "bus.geojson", transport_type="bus")

    # 1. Manuel metro & Marmaray hatlarını GeoJSON sonrasında bağla/zenginleştir
    # (Böylece hem cache'deki gerçek poligon koordinatları korunur, hem de M1..M9/MARMARAY hat adları ezilmez.)
    for line_id, stations in METRO_HATLARI.items():
        prev_node_ids = []
        for s_name in stations:
            clean_s = isim_anahtari(s_name)
            current_ids = _istasyon_adaylari(clean_s, prev_node_ids)

            if current_ids and prev_node_ids:
                baglandi = False
                for pid in prev_node_ids:
                    for cid in current_ids:
                        if pid == cid:
                            continue
                        d1, d2 = duraklar_sozlugu[pid], duraklar_sozlugu[cid]
                        dist = haversine_distance(d1.lat, d1.lon, d2.lat, d2.lon)
                        if dist < 9000.0:
                            time_min = (dist / 900.0) + 0.5
                            for a, b in ((d1, d2), (d2, d1)):
                                mevcut = a.komsular.get(b.id)
                                if mevcut and mevcut[3] == "metro":
                                    hatlar = [h for h in (mevcut[4] or []) if h != "METRO"]
                                    if line_id not in hatlar:
                                        hatlar.append(line_id)
                                    a.komsular[b.id] = (min(mevcut[0], time_min), mevcut[1], mevcut[2], "metro", hatlar, mevcut[5] if len(mevcut) > 5 else [])
                                else:
                                    _metro_kenar_ekle(a, b, line_id, time_min)
                            baglandi = True
                if baglandi:
                    prev_node_ids = current_ids
            elif current_ids and not prev_node_ids:
                prev_node_ids = current_ids

    # 2. Dinamik Hat Tespiti (Geriye Kalanlar İçin)
    line_groups = defaultdict(list)
    for d in duraklar_sozlugu.values():
        url = (getattr(d, 'stop_url', '') or "").lower()
        name = tr_lower(d.ad)
        if "hat=m" in url:
            line_id = url.split("hat=")[-1].split("&")[0].upper()
            line_groups[line_id].append(d)
        elif ("marmaray" in url or "marmaray" in name) and not any(k in name for k in ["otobüs", "durak"]):
            line_groups["MARMARAY"].append(d)

    for line_id, stops in line_groups.items():
        lons, lats = [s.lon for s in stops], [s.lat for s in stops]
        if not lons:
            continue
        if (max(lons) - min(lons)) > (max(lats) - min(lats)):
            sorted_stops = sorted(stops, key=lambda x: x.lon)
        else:
            sorted_stops = sorted(stops, key=lambda x: x.lat)
        for i in range(len(sorted_stops) - 1):
            d1, d2 = sorted_stops[i], sorted_stops[i + 1]
            if d2.id not in d1.komsular:
                dist = haversine_distance(d1.lat, d1.lon, d2.lat, d2.lon)
                if dist < 5000:
                    time_min = (dist / 900.0) + 0.4
                    _metro_kenar_ekle(d1, d2, line_id, time_min)
                    _metro_kenar_ekle(d2, d1, line_id, time_min)


    # --- OKUL/İZOLE DURAK KURTARMA (MEDENİYET ÜNİ VB.) ---
    print("Info: İzole duraklar (Medeniyet Üni vb.) ağa bağlanıyor...")

    CELL_SIZE = 0.01
    grid = defaultdict(list)
    all_stops_list = list(duraklar_sozlugu.values())

    for d in all_stops_list:
        if d.komsular:
            x = int(d.lon / CELL_SIZE)
            y = int(d.lat / CELL_SIZE)
            grid[(x, y)].append(d)

    neighbor_offsets = [(-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 0), (0, 1), (1, -1), (1, 0), (1, 1)]

    isolated_count = 0
    for d in all_stops_list:
        if not d.komsular:
            gx = int(d.lon / CELL_SIZE)
            gy = int(d.lat / CELL_SIZE)

            closest_node = None
            min_d = 1000.0  # Max 1km

            candidates = []
            for dx, dy in neighbor_offsets:
                candidates.extend(grid.get((gx + dx, gy + dy), []))

            for target in candidates:
                if d.id == target.id:
                    continue
                dist = haversine_distance(d.lat, d.lon, target.lat, target.lon)
                if dist < min_d:
                    min_d = dist
                    closest_node = target

            if closest_node:
                yurume_suresi_dk = min_d / 80.0
                edge_val = (yurume_suresi_dk, 1.0, True, "walking", ["BAGLANTI"], [(d.lat, d.lon), (closest_node.lat, closest_node.lon)])
                d.komsular[closest_node.id] = edge_val
                closest_node.komsular[d.id] = edge_val
                isolated_count += 1

    print(f"--> {isolated_count} izole durak ağa bağlandı.")

    # Final Transfer Bağlantıları (350m)
    duraklar_sozlugu = baglantilari_birlestir_transfer_ile(duraklar_sozlugu, transfer_mesafesi=350.0, yurume_hizi_m_dk=80.0)

    return duraklar_sozlugu


# ====================================================================
# III. ALGORİTMALAR (ÇOK KAYNAKLI DIJKSTRA / 0-1 BFS / ÇOK KRİTERLİ)
# ====================================================================

def unpack_edge(edge_val):
    """
    Kenar verisini açar.
    Format: (sure, yogunluk, durum, tur, hat_LIST, path_coords)
    """
    if len(edge_val) == 6:
        return edge_val
    elif len(edge_val) == 5:
        return edge_val[0], edge_val[1], edge_val[2], edge_val[3], edge_val[4], []
    elif len(edge_val) == 4:
        return edge_val[0], edge_val[1], edge_val[2], edge_val[3], [], []
    else:
        return edge_val[0], edge_val[1], edge_val[2], "bus", [], []


# İstanbul semt referans noktaları (uzak adaş durakları ayırt etmek için)
_SEMT_REFERANSLARI = [
    ("Kadıköy", 40.9917, 29.0230),
    ("Üsküdar", 41.0260, 29.0155),
    ("Beşiktaş", 41.0428, 29.0075),
    ("Taksim/Beyoğlu", 41.0370, 28.9850),
    ("Fatih/Eminönü", 41.0150, 28.9550),
    ("Şişli/Mecidiyeköy", 41.0650, 28.9920),
    ("Sarıyer", 41.1500, 29.0400),
    ("Bakırköy", 40.9800, 28.8720),
    ("Zeytinburnu", 40.9950, 28.9050),
    ("Bağcılar/Güngören", 41.0340, 28.8560),
    ("Bahçelievler/Yenibosna", 40.9980, 28.8300),
    ("Küçükçekmece/Halkalı", 41.0200, 28.7750),
    ("Başakşehir/İkitelli", 41.0850, 28.7950),
    ("Esenyurt/Beylikdüzü", 41.0150, 28.6500),
    ("Avcılar", 40.9800, 28.7200),
    ("Büyükçekmece/Çatalca", 41.0300, 28.5600),
    ("Eyüpsultan/Alibeyköy", 41.0750, 28.9400),
    ("Kağıthane", 41.0800, 28.9750),
    ("Gaziosmanpaşa/Sultangazi", 41.0950, 28.9000),
    ("Bayrampaşa/Esenler", 41.0450, 28.8900),
    ("Ataşehir/Kozyatağı", 40.9850, 29.1050),
    ("Ümraniye", 41.0250, 29.1050),
    ("Çekmeköy/Sancaktepe", 41.0300, 29.2100),
    ("Beykoz", 41.1250, 29.0950),
    ("Maltepe", 40.9350, 29.1400),
    ("Kartal", 40.9000, 29.1900),
    ("Pendik/Kurtköy", 40.9050, 29.2900),
    ("Tuzla/Gebze", 40.8350, 29.3300),
    ("Adalar", 40.8750, 29.1200),
    ("Arnavutköy", 41.1850, 28.7400),
    ("Şile", 41.1750, 29.6100),
]


def _en_yakin_semt(lat, lon):
    return min(_SEMT_REFERANSLARI, key=lambda r: (lat - r[1]) ** 2 + (lon - r[2]) ** 2)[0]


def _cografi_kumele(ids, duraklar_sozlugu, esik_m=1500.0):
    """Aynı ada sahip durakları birbirine yakın (<=1.5 km) kümelere ayırır."""
    kumeler = []  # her eleman: [id, ...]
    for did in ids:
        d = duraklar_sozlugu[did]
        eklendi = False
        for kume in kumeler:
            merkez = duraklar_sozlugu[kume[0]]
            if haversine_distance(d.lat, d.lon, merkez.lat, merkez.lon) <= esik_m:
                kume.append(did)
                eklendi = True
                break
        if not eklendi:
            kumeler.append([did])
    return kumeler


def secenekleri_olustur(duraklar_sozlugu):
    """
    Arayüzdeki seçim kutuları için temiz, tekilleştirilmiş durak listesi ve
    etiket -> [durak_id, ...] eşleme sözlüğü üretir.
    - İzole / 'Bilinmeyen Durak' / tek başına 'Minibüs Durağı' gibi anlamsız kayıtları eler.
    - Aynı bölgedeki adaş durakları (metro + İETT + iskele) tek seçenekte birleştirir.
    - Farklı ilçelerdeki adaş durakları (ör. Sabiha Gökçen Havalimanı: Pendik vs Kadıköy peronu)
      semt etiketiyle ayırır.
    """
    gruplar = defaultdict(list)
    gorunen_isim = {}

    for d in duraklar_sozlugu.values():
        if not d.komsular:
            continue
        ad = d.ad.strip()
        if not ad or "Bilinmeyen" in ad:
            continue
        anahtar = isim_anahtari(ad)
        if not anahtar or anahtar in ("minibüsdurağı",):
            continue
        gruplar[anahtar].append(d.id)
        # Karışık büyük/küçük harfli (ör. "Kadıköy") yazımı TAM BÜYÜK ("KADIKÖY") yazıma tercih et
        mevcut = gorunen_isim.get(anahtar)
        if mevcut is None or (mevcut == tr_upper(mevcut) and ad != tr_upper(ad)):
            gorunen_isim[anahtar] = ad

    etiket_haritasi = {}
    for anahtar, ids in gruplar.items():
        temel_ad = gorunen_isim[anahtar]
        kumeler = _cografi_kumele(ids, duraklar_sozlugu, esik_m=2200.0)
        if len(kumeler) == 1:
            etiket_haritasi[temel_ad] = kumeler[0]
        else:
            semt_sayaci = Counter()
            gecici = []
            for kume in kumeler:
                d0 = duraklar_sozlugu[kume[0]]
                semt = _en_yakin_semt(d0.lat, d0.lon)
                semt_sayaci[semt] += 1
                gecici.append((semt, semt_sayaci[semt], kume))
            for semt, sira_no, kume in gecici:
                ek = f"{semt}" if semt_sayaci[semt] == 1 else f"{semt} #{sira_no}"
                etiket = f"{temel_ad} ({ek})"
                etiket_haritasi[etiket] = kume

    sirali = sorted(etiket_haritasi.keys(), key=tr_lower)
    return sirali, etiket_haritasi


_ASCII_TABLO = str.maketrans("ıişğüöç", "iisguoc")
_TUR_IKON_SIRASI = [
    ("metro", "🚇 Metro"),
    ("metrobus", "🚍 Metrobüs"),
    ("ferry", "⛴️ Vapur"),
    ("bus", "🚌 Otobüs"),
]


def _metin_ascii(s):
    return tr_lower(s).translate(_ASCII_TABLO)


def durak_arama_indeksi_olustur(duraklar_sozlugu, etiket_haritasi=None):
    """
    Yazarak durak arama için ön-hesaplanmış hızlı indeks üretir.
    Her kayıt: {
        'etiket': str,
        'semt': str,
        'turler': tuple[str],
        'rozet': str,          # Örn: '🚇 Metro · ⛴️ Vapur · 🚌 Otobüs'
        'kisa_ikon': str,      # Örn: '🚇 ⛴️ 🚌'
        'hat_ornekleri': str,  # Örn: 'M4, 14A, 15F'
        'hub_puani': int,
        'norm': str,
        'ascii': str,
        'kelimeler_ascii': tuple[str],
    }
    """
    if etiket_haritasi is None:
        _, etiket_haritasi = secenekleri_olustur(duraklar_sozlugu)

    indeks = []
    for etiket, ids in etiket_haritasi.items():
        turler_set = set()
        hatlar = []
        baglanti_sayisi = 0
        d0 = duraklar_sozlugu[ids[0]]
        semt = _en_yakin_semt(d0.lat, d0.lon)

        for did in ids:
            d = duraklar_sozlugu[did]
            baglanti_sayisi += len(d.komsular)
            for val in d.komsular.values():
                tur = val[3] if len(val) > 3 else "bus"
                if tur == "walking":
                    continue
                turler_set.add(tur)
                h_list = val[4] if len(val) > 4 and isinstance(val[4], list) else []
                for h in h_list:
                    hs = str(h).strip()
                    if hs and hs not in ("BUS", "METRO", "FERRY", "METROBUS", "YURUYUS", "BAGLANTI") and hs not in hatlar:
                        if hs.startswith("34") and (len(hs) == 2 or hs[2:].isalpha()):
                            turler_set.add("metrobus")
                        hatlar.append(hs)

        if not turler_set:
            turler_set.add("bus")

        sirali_turler = tuple(t for t, _ in _TUR_IKON_SIRASI if t in turler_set)
        rozet_parcalari = [ad for t, ad in _TUR_IKON_SIRASI if t in turler_set]
        kisa_ikon = " ".join(ad.split()[0] for ad in rozet_parcalari)

        # Önem / Hub puanı: Raylı sistem, metrobüs ve iskele merkezleri aramada üstte çıksın
        hub_puani = min(baglanti_sayisi, 60)
        if "metro" in turler_set:
            hub_puani += 120
        if "metrobus" in turler_set:
            hub_puani += 110
        if "ferry" in turler_set:
            hub_puani += 95

        norm = tr_lower(etiket)
        asc = _metin_ascii(etiket)
        temel_ad = etiket.split(" (")[0]
        temel_norm = tr_lower(temel_ad)
        temel_asc = _metin_ascii(temel_ad)
        kelimeler = tuple(w for w in re.split(r"[^a-z0-9]+", asc + " " + _metin_ascii(semt)) if w)

        hat_ozet = ", ".join(hatlar[:4])
        hat_tum_asc = " ".join(_metin_ascii(h) for h in hatlar)

        indeks.append(
            {
                "etiket": etiket,
                "temel_ad": temel_ad,
                "semt": semt,
                "lat": round(d0.lat, 5),
                "lon": round(d0.lon, 5),
                "turler": sirali_turler,
                "rozet": " · ".join(rozet_parcalari),
                "kisa_ikon": kisa_ikon,
                "hat_ornekleri": hat_ozet,
                "hat_tum_asc": hat_tum_asc,
                "hub_puani": hub_puani,
                "norm": norm,
                "ascii": asc,
                "temel_norm": temel_norm,
                "temel_asc": temel_asc,
                "kelimeler_ascii": kelimeler,
            }
        )

    indeks.sort(key=lambda k: (-k["hub_puani"], k["norm"]))
    return indeks


def durak_ara(sorgu, arama_indeksi, limit=10):
    """
    Kullanıcının yazdığı metne göre (Türkçe karakter duyarsız, çok kelimeli ve
    önem ağırlıklı) en uygun durak kayıtlarını döndürür.
    Boş sorguda en önemli ana aktarma merkezlerini döndürür.
    """
    q = str(sorgu or "").strip()
    if not q:
        return arama_indeksi[:limit]

    q_norm = tr_lower(q)
    q_asc = _metin_ascii(q)
    q_parcalar = [w for w in re.split(r"[^a-z0-9]+", q_asc) if w]
    if not q_parcalar:
        return arama_indeksi[:limit]

    adaylar = []
    for kayit in arama_indeksi:
        t_asc = kayit["temel_asc"]
        full_asc = kayit["ascii"]
        kelimeler = kayit["kelimeler_ascii"]

        hat_asc = kayit["hat_tum_asc"]
        birlesik = f"{full_asc} {hat_asc}"
        if not all(p in birlesik for p in q_parcalar):
            continue

        puan = kayit["hub_puani"] * 4
        if kayit["temel_norm"] == q_norm or kayit["norm"] == q_norm:
            puan += 6000
        elif t_asc == q_asc or full_asc == q_asc:
            puan += 5500
        elif kayit["temel_norm"].startswith(q_norm):
            puan += 3400 - min(len(t_asc) * 6, 220)
        elif t_asc.startswith(q_asc):
            puan += 3200 - min(len(t_asc) * 6, 220)
        elif any(k.startswith(q_parcalar[0]) for k in kelimeler):
            puan += 2600 - min(len(t_asc) * 4, 180)
        elif q_parcalar[0] in hat_asc.split():
            puan += 2100
        else:
            puan += 1100 - min(len(t_asc) * 4, 180)

        adaylar.append((puan, kayit))

    adaylar.sort(key=lambda x: (-x[0], x[1]["norm"]))
    return [k for _, k in adaylar[:limit]]


def durak_adaylarini_bul(sorgu, duraklar_sozlugu, haric_tut_merkez=None):
    """
    Kullanıcının seçtiği durak adına karşılık gelen durak ID'lerini döndürür.
    """
    if isinstance(sorgu, (list, tuple, set)):
        return [int(x) for x in sorgu if int(x) in duraklar_sozlugu]
    if isinstance(sorgu, int):
        return [sorgu] if sorgu in duraklar_sozlugu else []

    s = str(sorgu or "").strip()
    if not s:
        return []

    # "Durak Adı (#1234)" formatı
    m = re.search(r"\(#(\d+)\)\s*$", s)
    if m:
        did = int(m.group(1))
        if did in duraklar_sozlugu:
            return [did]

    # "Durak Adı (Semt)" formatı (secenekleri_olustur tarafından üretilen)
    m_semt = re.match(r"^(.+?)\s*\(([^#)]+?)(?:\s*#\d+)?\)\s*$", s)
    istenen_semt = None
    arama_metni = s
    if m_semt:
        aday_semt = m_semt.group(2).strip()
        if any(aday_semt == r[0] for r in _SEMT_REFERANSLARI):
            arama_metni = m_semt.group(1).strip()
            istenen_semt = aday_semt

    _ascii_tr = str.maketrans("ıişğüöç", "iisguoc")
    anahtar = isim_anahtari(arama_metni)
    anahtar_ascii = anahtar.translate(_ascii_tr)

    aday_ids = [d.id for d in duraklar_sozlugu.values() if isim_anahtari(d.ad) == anahtar and d.komsular]
    if not aday_ids:
        aday_ids = [d.id for d in duraklar_sozlugu.values() if isim_anahtari(d.ad).translate(_ascii_tr) == anahtar_ascii and d.komsular]
    if not aday_ids:
        aday_ids = [d.id for d in duraklar_sozlugu.values() if anahtar and anahtar in isim_anahtari(d.ad) and d.komsular][:20]
    if not aday_ids:
        aday_ids = [d.id for d in duraklar_sozlugu.values() if anahtar_ascii and anahtar_ascii in isim_anahtari(d.ad).translate(_ascii_tr) and d.komsular][:20]
    if not aday_ids:
        return []

    kumeler = _cografi_kumele(aday_ids, duraklar_sozlugu, esik_m=2200.0)
    if len(kumeler) == 1:
        return kumeler[0]

    if istenen_semt:
        eslesen = [k for k in kumeler if _en_yakin_semt(duraklar_sozlugu[k[0]].lat, duraklar_sozlugu[k[0]].lon) == istenen_semt]
        if eslesen:
            return [did for k in eslesen for did in k]

    if haric_tut_merkez is not None:
        uzak_kumeler = [
            k for k in kumeler
            if haversine_distance(duraklar_sozlugu[k[0]].lat, duraklar_sozlugu[k[0]].lon,
                                  haric_tut_merkez[0], haric_tut_merkez[1]) > 2500.0
        ]
        if uzak_kumeler:
            kumeler = uzak_kumeler

    def _kume_puani(kume):
        puan = 0
        for did in kume:
            d = duraklar_sozlugu[did]
            if getattr(d, "kaynak", "") == "csv":
                puan += 5
            for val in d.komsular.values():
                tur = val[3] if len(val) > 3 else "bus"
                if tur in ("metro", "ferry", "metrobus"):
                    puan += 10
        return (puan, len(kume))

    kumeler.sort(key=_kume_puani, reverse=True)
    return kumeler[0]


def en_yakin_duraklar(lat, lon, duraklar_sozlugu, limit=5, max_mesafe_m=1500.0):
    """Haritadan seçilen bir koordinata en yakın aktif durakları döndürür."""
    adaylar = []
    for d in duraklar_sozlugu.values():
        if not d.komsular or "Bilinmeyen" in d.ad:
            continue
        mesafe = haversine_distance(lat, lon, d.lat, d.lon)
        if mesafe <= max_mesafe_m:
            adaylar.append((mesafe, d))
    adaylar.sort(key=lambda x: x[0])
    return adaylar[:limit]


def _yolu_olustur(ebeveyn, bitis_durumu):
    yol = []
    cur = bitis_durumu
    while cur is not None:
        yol.append(cur[0])
        cur = ebeveyn.get(cur)
    yol.reverse()
    temiz = []
    for d_id in yol:
        if not temiz or temiz[-1] != d_id:
            temiz.append(d_id)
    return temiz


def _kenar_hat_kumesi(tur, hat_ismi):
    if isinstance(hat_ismi, list) and hat_ismi:
        return frozenset(hat_ismi)
    if hat_ismi:
        return frozenset([str(hat_ismi)])
    return frozenset([tur.upper()])


def rota_ara(
    baslangic,
    hedef,
    duraklar_sozlugu,
    mod="hizli",
    izinli_turler=None,
    max_yurume_dk=12.0,
    zaman_agirligi=1.0,
    aktarma_agirligi=8.0,
):
    """
    Birleşik A* / Çok Kriterli rota arama motoru.
    """
    bas_ids = durak_adaylarini_bul(baslangic, duraklar_sozlugu)
    if not bas_ids:
        return [], -1, -1, -1

    bas_merkez = (duraklar_sozlugu[bas_ids[0]].lat, duraklar_sozlugu[bas_ids[0]].lon)
    hedef_liste = durak_adaylarini_bul(hedef, duraklar_sozlugu, haric_tut_merkez=bas_merkez)
    hedef_ids = set(hedef_liste)

    if not hedef_ids:
        return [], -1, -1, -1

    ortak = set(bas_ids) & hedef_ids
    if ortak:
        tek = next(iter(ortak))
        return [tek], 0.0, 0, 0.0

    if izinli_turler is not None:
        izinli = set(izinli_turler) | {"walking"}
    else:
        izinli = None

    hedef_koordinatlar = [(duraklar_sozlugu[hid].lat, duraklar_sozlugu[hid].lon) for hid in hedef_ids]
    h_onbellek = {}
    agirlik_z = zaman_agirligi if mod == "dengeli" else 1.0

    def alt_sinir(nid):
        v = h_onbellek.get(nid)
        if v is None:
            nd = duraklar_sozlugu[nid]
            en_kisa_m = min(haversine_distance(nd.lat, nd.lon, hlat, hlon) for hlat, hlon in hedef_koordinatlar)
            v = (en_kisa_m / 1100.0) * agirlik_z
            h_onbellek[nid] = v
        return v

    sira = count()
    pq = []
    en_iyi = {}
    # Her (durak_id, yuruyor) için görülen (maliyet, aktarma, hat_kumesi) kayıtları — baskınlık (dominance) budaması
    durak_kayitlari = defaultdict(list)
    durak_min_aktarma = {}
    ebeveyn = {}

    for bid in bas_ids[:12]:
        st = (bid, None, False)
        en_iyi[st] = 0.0
        durak_kayitlari[(bid, False)].append((0.0, 0, frozenset()))
        durak_min_aktarma[bid] = 0
        ebeveyn[st] = None
        heapq.heappush(pq, (alt_sinir(bid), 0.0, 0, 0.0, next(sira), st, 0.0))

    YURUME_CEZA_KATSAYISI = 1.35
    MAX_DURUM_BAINA_KAYIT = 3  # Bir durakta aynı modda en fazla 3 farklı hat dalı tut

    while pq:
        _, maliyet, aktarma, top_sure, _, state, kesintisiz_yurume = heapq.heappop(pq)
        mevcut_id, aktif_hatlar, yuruyor = state

        if maliyet > en_iyi.get(state, float("inf")) + 1e-9:
            continue

        if mevcut_id in hedef_ids:
            yol = _yolu_olustur(ebeveyn, state)
            return yol, top_sure, aktarma, maliyet

        min_akt = durak_min_aktarma.get(mevcut_id)
        if min_akt is not None and aktarma > min_akt + 1:
            continue

        mevcut_durak = duraklar_sozlugu[mevcut_id]

        for komsu_id, val in mevcut_durak.komsular.items():
            sure, yogunluk, durum, tur, hat_ismi, _ = unpack_edge(val)
            if not durum:
                continue
            if izinli is not None and tur not in izinli:
                continue

            seg_sure = sure * yogunluk
            yeni_top_sure = top_sure + seg_sure

            if tur == "walking":
                yeni_yurume = kesintisiz_yurume + seg_sure
                if yeni_yurume > max_yurume_dk:
                    continue
                yeni_aktarma = aktarma
                yeni_hatlar = aktif_hatlar
                ek_ceza = 0.8 if (aktif_hatlar is not None and not yuruyor) else 0.0
                algilanan_sure = seg_sure * YURUME_CEZA_KATSAYISI + ek_ceza
                yeni_state = (komsu_id, yeni_hatlar, True)
            else:
                yeni_yurume = 0.0
                kenar_hatlari = _kenar_hat_kumesi(tur, hat_ismi)
                if aktif_hatlar is None:
                    yeni_hatlar = kenar_hatlari
                    yeni_aktarma = aktarma
                else:
                    ortak_hatlar = aktif_hatlar & kenar_hatlari
                    if ortak_hatlar and not yuruyor:
                        yeni_hatlar = ortak_hatlar
                        yeni_aktarma = aktarma
                    else:
                        yeni_hatlar = kenar_hatlari
                        yeni_aktarma = aktarma + 1
                algilanan_sure = seg_sure
                yeni_state = (komsu_id, yeni_hatlar, False)

            k_min_akt = durak_min_aktarma.get(komsu_id)
            if k_min_akt is not None and yeni_aktarma > k_min_akt + 1:
                continue

            if mod == "aktarma":
                yeni_maliyet = yeni_aktarma * 1000.0 + yeni_top_sure + (0.5 * yeni_yurume)
            elif mod == "hizli":
                yeni_maliyet = maliyet + algilanan_sure + (3.5 if yeni_aktarma > aktarma else 0.0)
            else:
                yeni_maliyet = (yeni_top_sure * zaman_agirligi) + (yeni_aktarma * aktarma_agirligi) + (0.4 * yeni_yurume)

            if yeni_maliyet >= en_iyi.get(yeni_state, float("inf")) - 1e-6:
                continue

            # Baskınlık kontrolü: Aynı durağa daha az/eşit maliyetle ve kapsayan hat kümesiyle ulaşıldıysa atla
            kayit_listesi = durak_kayitlari[(komsu_id, yeni_state[2])]
            yh_set = yeni_hatlar or frozenset()
            baskin = False
            for k_mal, k_akt, k_hat in kayit_listesi:
                if k_mal <= yeni_maliyet + 1e-6 and k_akt <= yeni_aktarma and yh_set.issubset(k_hat):
                    baskin = True
                    break
            if baskin:
                continue
            if len(kayit_listesi) >= MAX_DURUM_BAINA_KAYIT and yeni_maliyet >= max(x[0] for x in kayit_listesi):
                continue

            kayit_listesi.append((yeni_maliyet, yeni_aktarma, yh_set))
            if len(kayit_listesi) > MAX_DURUM_BAINA_KAYIT:
                kayit_listesi.sort(key=lambda x: x[0])
                del kayit_listesi[MAX_DURUM_BAINA_KAYIT:]

            if k_min_akt is None or yeni_aktarma < k_min_akt:
                durak_min_aktarma[komsu_id] = yeni_aktarma

            en_iyi[yeni_state] = yeni_maliyet
            ebeveyn[yeni_state] = state
            f_degeri = yeni_maliyet + alt_sinir(komsu_id)
            heapq.heappush(pq, (f_degeri, yeni_maliyet, yeni_aktarma, yeni_top_sure, next(sira), yeni_state, yeni_yurume))

    return [], -1, -1, -1


def en_az_aktarma_bul(baslangic_ad, hedef_ad, duraklar_sozlugu, izinli_turler=None, max_yurume_dk=12.0):
    """En az aktarmalı rotayı (eşitlikte en kısa süreli olanı) bulur."""
    yol, _, aktarma, _ = rota_ara(
        baslangic_ad, hedef_ad, duraklar_sozlugu,
        mod="aktarma", izinli_turler=izinli_turler, max_yurume_dk=max_yurume_dk
    )
    return yol, aktarma


def en_kisa_sure_bul(baslangic_ad, hedef_ad, duraklar_sozlugu, izinli_turler=None, max_yurume_dk=12.0):
    """En kısa süreli rotayı bulur."""
    yol, sure, _, _ = rota_ara(
        baslangic_ad, hedef_ad, duraklar_sozlugu,
        mod="hizli", izinli_turler=izinli_turler, max_yurume_dk=max_yurume_dk
    )
    return yol, sure


def cok_kriterli_rota_bul(
    baslangic_ad,
    hedef_ad,
    duraklar_sozlugu,
    zaman_agirligi=1.0,
    aktarma_agirligi=8.0,
    izinli_turler=None,
    max_yurume_dk=12.0,
):
    """Süre ve aktarma sayısını birlikte optimize eden dengeli rotayı bulur."""
    # Eski çağrılar saniye ölçeğinden kalma 6000.0 gönderebiliyor; dakika ölçeğine uyarlayalım.
    if aktarma_agirligi > 100:
        aktarma_agirligi = 8.0
    return rota_ara(
        baslangic_ad, hedef_ad, duraklar_sozlugu,
        mod="dengeli",
        izinli_turler=izinli_turler,
        max_yurume_dk=max_yurume_dk,
        zaman_agirligi=zaman_agirligi,
        aktarma_agirligi=aktarma_agirligi,
    )