"""Pengaturan bersama untuk semua skrip pengambilan data (Proyek Akhir SK3104 - Jalur B Karhutla)."""
import csv
import os
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_RAW = ROOT / "data" / "raw"      # data mentah hasil unduhan (jangan diedit)
DATA_OLAH = ROOT / "data" / "olah"    # data hasil olahan, siap dipakai model & PostGIS
for _p in (DATA_RAW / "firms" / "chunk", DATA_RAW / "batas", DATA_RAW / "cuaca", DATA_RAW / "osm", DATA_OLAH):
    _p.mkdir(parents=True, exist_ok=True)

# Kotak batas Kalimantan Barat (barat, selatan, timur, utara), sedikit dilebarkan.
# Titik di luar provinsi dibuang nanti lewat spatial join dengan poligon kabupaten.
BBOX_KALBAR = (107.9, -3.3, 114.4, 2.2)

NAMA_PROVINSI = "Kalimantan Barat"

# Periode data. VIIRS NOAA-20 tersedia sejak April 2018 (mencakup kemarau berat 2019 dan 2023).
# S-NPP tidak dipakai karena datanya di FIRMS hanya sampai 2 November 2026.
TANGGAL_MULAI = date(2018, 4, 1)

# Satelit VIIRS NOAA-20 (resolusi 375 m). SP = standard processing (arsip berkualitas sains),
# NRT = near real-time (data terbaru yang belum diganti SP).
FIRMS_SUMBER_SP = "VIIRS_NOAA20_SP"
FIRMS_SUMBER_NRT = "VIIRS_NOAA20_NRT"

# Tingkat kepercayaan hotspot VIIRS: l = low, n = nominal, h = high.
# Untuk menghitung jumlah hotspot (label model) dipakai nominal + high.
KEPERCAYAAN_DIPAKAI = ("n", "h")

ZONA_WAKTU = "Asia/Jakarta"


def ambil_map_key() -> str:
    """Baca MAP_KEY FIRMS dari file .env / variabel lingkungan (JANGAN ditulis di kode)."""
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    kunci = os.environ.get("FIRMS_MAP_KEY", "").strip()
    if not kunci or kunci.startswith("isi_"):
        raise SystemExit(
            "FIRMS_MAP_KEY belum diisi.\n"
            "1) Daftar gratis di https://firms.modaps.eosdis.nasa.gov/api/map_key/\n"
            "2) Salin .env.example menjadi .env, lalu isi FIRMS_MAP_KEY=<kunci kalian>"
        )
    return kunci


def _muat_env() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass


def koneksi_db():
    """Sambungan ke PostgreSQL/PostGIS. Isi PG_* di file .env (lihat .env.example)."""
    import psycopg2
    _muat_env()
    return psycopg2.connect(
        host=os.environ.get("PG_HOST", "localhost"),
        port=int(os.environ.get("PG_PORT", "5432")),
        dbname=os.environ.get("PG_DB", "karhutla"),
        user=os.environ.get("PG_USER", "postgres"),
        password=os.environ.get("PG_PASSWORD", ""),
    )


def catat_log(sumber: str, keterangan: str, jumlah_baris: int) -> None:
    """Catat setiap unduhan ke data/log_unduh.csv (bahan Bab 2: sumber & atribusi data)."""
    berkas = ROOT / "data" / "log_unduh.csv"
    baru = not berkas.exists()
    with open(berkas, "a", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        if baru:
            w.writerow(["waktu_utc", "sumber", "keterangan", "jumlah_baris"])
        w.writerow([datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"), sumber, keterangan, jumlah_baris])
