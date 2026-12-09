# Pengambilan Data - Proyek Akhir SK3104, Jalur B (Karhutla Kalimantan Barat)

Hari 1: mengumpulkan semua data nyata yang dipakai model (R2) dan dashboard (R4).

| Skrip | Isi | Sumber data |
|---|---|---|
| `01_firms_hotspot.py` | Hotspot VIIRS S-NPP 2015 s.d. hari ini | NASA FIRMS API (butuh MAP_KEY) |
| `02_batas_wilayah.py` | Batas kabupaten/kota & desa Kalbar | GADM 4.1 (unduh manual) |
| `03_cuaca_openmeteo.py` | Cuaca harian per kabupaten | Open-Meteo Historical (ERA5) |
| `04_permukiman_osm.py` | Titik kota/desa/dusun | OpenStreetMap (Overpass) |
| `05_gabung_dan_cek.py` | Gabung + hitung harian + bahan definisi "lonjakan" | hasil 01 & 02 |

## Langkah

### 1. Siapkan Python
```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (Linux/Mac: source .venv/bin/activate)
pip install -r requirements.txt
```

### 2. Daftar MAP_KEY NASA FIRMS (gratis, 2 menit)
1. Buka https://firms.modaps.eosdis.nasa.gov/api/map_key/ lalu isi email.
2. MAP_KEY dikirim ke email.
3. Salin `.env.example` menjadi `.env`, lalu isi `FIRMS_MAP_KEY=...`.
   **File `.env` jangan di-upload ke repositori, laporan, atau layar yang dibagikan** (aturan brief).

### 3. Unduh batas wilayah GADM (manual)
1. Buka https://gadm.org/download_country.html, lalu pilih **Indonesia**.
2. Unduh **GeoJSON level 2** dan **level 4**.
3. Ekstrak ke `data/raw/batas/`, sehingga ada `gadm41_IDN_2.json` dan `gadm41_IDN_4.json`.

### 4. Jalankan skrip berurutan
```bash
python 01_firms_hotspot.py      # paling lama (ratusan permintaan); aman dijalankan ulang bila terputus
python 02_batas_wilayah.py
python 03_cuaca_openmeteo.py    # butuh hasil 02
python 04_permukiman_osm.py
python 05_gabung_dan_cek.py     # butuh hasil 01 & 02
```
Skrip 01 dan 02 tidak saling bergantung, jadi bisa dijalankan dua anggota sekaligus.

### 5. Gunakan hasil 05 untuk memutuskan R1
`05_gabung_dan_cek.py` menampilkan tabel persentil jumlah hotspot 7 hari ke depan per kabupaten,
beserta persentase hari yang dianggap "lonjakan" untuk tiap calon definisi. Pilih definisi yang
kejadiannya sekitar 5-20%. Kalau terlalu jarang, model sulit belajar. Kalau terlalu sering,
peringatannya tidak ada artinya.

## Hasil (folder `data/olah/`)
- `firms_kalbar_bbox.csv` : semua hotspot di kotak Kalbar
- `hotspot_kalbar.csv` : hotspot di dalam provinsi, lengkap dengan kabupaten, desa, dan tanggal WIB
- `hotspot_harian_kabupaten.csv` : jumlah hotspot per kabupaten per hari, sebagai **bahan label model**
- `cuaca_harian_kabupaten.csv` : cuaca harian, sebagai **bahan fitur model**
- `kabupaten_kalbar.geojson`, `desa_kalbar.geojson`, `permukiman_kalbar.geojson` : untuk PostGIS dan dashboard
- `eksplorasi_label.csv` : bahan keputusan definisi lonjakan
- `../log_unduh.csv` : catatan kapan, dari mana, dan berapa baris tiap unduhan (bahan Bab 2)

## Atribusi (wajib dicantumkan di laporan & dashboard)
- NASA FIRMS: "We acknowledge the use of data and imagery from NASA's Fire Information for Resource
  Management System (FIRMS) (https://earthdata.nasa.gov/firms), part of NASA's ESDIS."
- Open-Meteo (CC BY 4.0), model ERA5 dari Copernicus Climate Change Service / ECMWF
- GADM 4.1 (https://gadm.org), untuk penggunaan akademik/nonkomersial
- © OpenStreetMap contributors (ODbL)

## Keterbatasan yang perlu ditulis di Bab 2
- Hotspot **bukan** titik api dan **bukan** luas terbakar. Awan dan asap dapat menutupi deteksi.
- Data NRT terbaru belum divalidasi seperti data SP (arsip).
- Cuaca diambil dari satu titik per kabupaten dengan resolusi ERA5 sekitar 25 km.
- Batas desa GADM bisa belum memuat desa hasil pemekaran.
- Kelengkapan OSM di pedalaman tidak merata.

---

# Tahap 2 (Selasa) - file baru

| File | Siapa | Isi |
|---|---|---|
| `06_model.py` | Orang 1 | Fitur, label lonjakan, split kronologis + jeda 7 hari, baseline, Random Forest, tabel B1, prediksi terbaru |
| `wokwi/` | Orang 2 | Kode node ESP32 (sketch.ino, diagram.json, libraries.txt) |
| `node-red/alur_mqtt_ke_postgis.json` | Orang 2 | Alur Node-RED: HiveMQ -> buang duplikat -> PostGIS |
| `sql/01_skema.sql`, `sql/02_kueri.sql` | Orang 3 | Tabel PostGIS + 3 kueri wajib + kueri cek uji gangguan |
| `07_impor_postgis.py` | Orang 3 | Buat database & masukkan semua data |
| `08_api_terbaru.py` | Orang 3 | Ambil FIRMS terbaru + prakiraan Open-Meteo (cache) |
| `dashboard/` | Orang 3 | Kerangka dashboard Flask + Leaflet (http://127.0.0.1:5000) |
