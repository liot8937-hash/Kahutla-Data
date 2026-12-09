"""
03 - Unduh cuaca harian historis per kabupaten dari Open-Meteo Historical Weather API (ERA5).

Butuh hasil skrip 02 (data/olah/titik_tengah_kabupaten.csv).
Tidak perlu API key. Diunduh per kabupaten per tahun dan disimpan sebagai cache
di data/raw/cuaca/, jadi aman dijalankan ulang kalau terputus.

Hasil: data/olah/cuaca_harian_kabupaten.csv
Atribusi: "Weather data by Open-Meteo.com" (CC BY 4.0), sumber model ERA5 (Copernicus/ECMWF).
Keterbatasan: satu titik per kabupaten (resolusi ERA5 ~25 km) tidak mewakili seluruh wilayah.
Fitur turunan (hujan 7/30 hari, hari tanpa hujan) dihitung di tahap model (Hari 2), bukan di sini.
"""
import time
from datetime import date, timedelta

import pandas as pd
import requests

from config import DATA_OLAH, DATA_RAW, TANGGAL_MULAI, ZONA_WAKTU, catat_log

URL = "https://archive-api.open-meteo.com/v1/archive"
VARIABEL = [
    "precipitation_sum",            # curah hujan harian (mm)
    "temperature_2m_max",           # suhu maksimum (°C)
    "relative_humidity_2m_min",     # kelembapan udara minimum (%)
    "wind_speed_10m_max",           # angin maksimum (km/jam)
    "et0_fao_evapotranspiration",   # penguapan (mm)
    "soil_moisture_0_to_7cm_mean",  # kelembapan tanah permukaan (m³/m³)
]
FOLDER = DATA_RAW / "cuaca"


def unduh(kode: str, lat: float, lon: float, mulai: date, akhir: date, boleh_cache: bool) -> pd.DataFrame:
    berkas = FOLDER / f"{kode}_{mulai:%Y%m%d}_{akhir:%Y%m%d}.csv"
    if boleh_cache and berkas.exists():
        return pd.read_csv(berkas)

    params = {
        "latitude": lat, "longitude": lon,
        "start_date": mulai.isoformat(), "end_date": akhir.isoformat(),
        "daily": ",".join(VARIABEL), "timezone": ZONA_WAKTU,
    }
    for percobaan in range(1, 6):
        try:
            r = requests.get(URL, params=params, timeout=120)
        except requests.RequestException as e:
            print(f"   koneksi gagal ({e}); coba lagi")
            time.sleep(10 * percobaan)
            continue
        if r.status_code == 200:
            df = pd.DataFrame(r.json()["daily"]).rename(columns={"time": "tanggal"})
            if boleh_cache:
                df.to_csv(berkas, index=False)
            return df
        if r.status_code == 429:
            print("   batas permintaan Open-Meteo tercapai, menunggu 65 detik...")
            time.sleep(65)
            continue
        if r.status_code == 400:
            raise SystemExit(f"Open-Meteo menolak permintaan: {r.json().get('reason')}\n"
                             "Bila nama variabel ditolak, hapus variabel itu dari daftar VARIABEL.")
        time.sleep(5 * percobaan)
    raise RuntimeError(f"Gagal mengunduh cuaca {kode} {mulai}-{akhir}")


def main():
    berkas_titik = DATA_OLAH / "titik_tengah_kabupaten.csv"
    if not berkas_titik.exists():
        raise SystemExit("Jalankan 02_batas_wilayah.py dulu.")
    titik = pd.read_csv(berkas_titik)

    akhir_data = date.today() - timedelta(days=6)   # ERA5 tertunda ~5 hari
    hasil = []
    for baris in titik.itertuples():
        print(f"[{baris.nama_kab}] ({baris.lat}, {baris.lon})")
        for tahun in range(TANGGAL_MULAI.year, akhir_data.year + 1):
            mulai = max(date(tahun, 1, 1), TANGGAL_MULAI)
            akhir = min(date(tahun, 12, 31), akhir_data)
            tahun_lengkap = akhir == date(tahun, 12, 31)   # tahun berjalan tidak di-cache
            df = unduh(baris.kode_kab, baris.lat, baris.lon, mulai, akhir, tahun_lengkap)
            df.insert(0, "kode_kab", baris.kode_kab)
            df.insert(1, "nama_kab", baris.nama_kab)
            hasil.append(df)
            time.sleep(1.5)

    semua = pd.concat(hasil, ignore_index=True)
    keluaran = DATA_OLAH / "cuaca_harian_kabupaten.csv"
    semua.to_csv(keluaran, index=False)
    catat_log("Open-Meteo Historical (ERA5)",
              f"{TANGGAL_MULAI} s.d. {akhir_data}, {len(titik)} titik kabupaten, {','.join(VARIABEL)}", len(semua))

    print(f"\nSelesai: {len(semua)} baris -> {keluaran}")
    print("Persentase nilai kosong per variabel:")
    print((semua[VARIABEL].isna().mean() * 100).round(2).to_string())


if __name__ == "__main__":
    main()
