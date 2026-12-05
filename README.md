# 🧭 Rotam İstanbul — Akıllı Şehir Rota Planlayıcı

[![Streamlit App](https://static.streamlit.io/badges/streamlit_badge_black_white.svg)](https://akilli-eh-r-rota-planlayici-vweyvngll2u9pcrtthfxet.streamlit.app/)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-Custom%20Component-FF4B4B?logo=streamlit&logoColor=white)
![Leaflet](https://img.shields.io/badge/Harita-Leaflet%20Full--Screen-199900)

**Rotam İstanbul**, İstanbul'un çok modlu toplu ulaşım ağı (**Metro, Marmaray, Metrobüs, İETT Otobüs ve Şehir Hatları Vapurları**) üzerinde tam ekran harita + yüzen modern panel arayüzüyle çalışan; harf yazdıkça anında açılan durak arama, **İstanbulkart ücreti** ve **karbon ($\text{CO}_2$) tasarrufu** analizini birleştiren akıllı rota planlayıcıdır.

🔗 **Canlı Uygulama:** [akilli-eh-r-rota-planlayici-vweyvngll2u9pcrtthfxet.streamlit.app](https://akilli-eh-r-rota-planlayici-vweyvngll2u9pcrtthfxet.streamlit.app/)

---

## ✨ Öne Çıkan Özellikler

- **🔀 3'lü Alternatif Rota Karşılaştırması:** Tek aramada *⚡ En Hızlı*, *🔄 En Az Aktarma* ve *⚖️ Dengeli* güzergâhları eşzamanlı hesaplar ve karşılaştırır.
- **🗺️ Etkileşimli Harita & Tıkla-Seç:** Gerçek hat geometrileriyle çok renkli güzergâh çizimi, canlı trafik katmanı ve haritaya tıklayarak en yakın durağı başlangıç/varış olarak atama.
- **💳 Gerçekçi İstanbulkart Tarifesi:** *Tam*, *Öğrenci*, *Öğretmen / 60+* ve *Ücretsiz (65+)* profillerine göre kademeli aktarma, Metrobüs ve Marmaray ücret analizi.
- **📍 Ara Durak (Uğrak Noktası) & Filtreler:** Güzergâha ara durak ekleme, istenmeyen ulaşım türlerini kapatma ve maksimum kesintisiz yürüme süresi belirleme.
- **🚧 Canlı Trafik & Yol Kapatma Simülasyonu:** Graf üzerinde dinamik kenar kapatma ve bölgesel yoğunluk çarpanı (1x–5x) tanımlayarak alternatif rota tepkisini test etme.
- **🌱 Çevresel Etki & Yol Tarifi Çıktısı:** Özel araca kıyasla $\text{CO}_2$ kazanımı, yürüyüş kalorisi, adım adım saat çizelgesi ve `.txt` yol tarifi indirme.

---

## 🧠 Algoritma ve Veri Mimarisi

| Bileşen | Açıklama |
| :--- | :--- |
| **Graf Yapısı** | ~22.000+ durak düğümü ve 250.000+ yönlü kenar (Metro, Marmaray, Metrobüs, İETT, Vapur ve 350 m yaya transfer bağlantıları) |
| **Arama Motoru** | Çok kaynaklı / çok hedefli **A\*** (Haversine alt sınır sezgiseli) + **Baskınlık (Dominance) Budaması** |
| **Gerçek Hat Takibi** | Ortak koridorlarda `frozenset` hat kesişimi takibiyle sahte aktarma ve mükerrer ücretlendirmenin önlenmesi |
| **Coğrafi Kümeleme** | Aynı bölgedeki metro/iskele/otobüs bileşenlerini birleştirme; farklı ilçelerdeki adaş durakları semt etiketiyle ayırma |

---

## 🚀 Yerelde Çalıştırma

```bash
# 1. Depoyu klonlayın
git clone https://github.com/Sametoymak99/AKILLI-EH-R-ROTA-PLANLAYICI.git
cd AKILLI-EH-R-ROTA-PLANLAYICI

# 2. Bağımlılıkları yükleyin
pip install -r requirements.txt

# 3. Uygulamayı başlatın
streamlit run app.py
```

---

## 📁 Proje Yapısı

- `app.py` — Streamlit kullanıcı arayüzü, İstanbulkart ücretlendirme motoru ve Folium harita katmanları
- `r_planlayici_app.py` — Graf veri yapıları (`Durak`, `Graf`), GeoJSON/CSV veri işleme, Türkçe durak adı onarımı ve A* rota algoritmaları
- `stops.csv` / `routes.csv` / `*.geojson` — İstanbul raylı sistem, deniz ulaşımı ve İETT durak/hat veri setleri
