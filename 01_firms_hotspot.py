"""
01 - Unduh hotspot NASA FIRMS (VIIRS S-NPP) untuk kotak Kalimantan Barat.

- Arsip  : VIIRS_SNPP_SP  dari TANGGAL_MULAI sampai tanggal SP terakhir yang tersedia
- Terbaru: VIIRS_SNPP_NRT dari setelah SP terakhir sampai hari ini
API FIRMS hanya menerima 1-5 hari per permintaan, jadi diunduh per potongan 5 hari.
Setiap potongan disimpan di data/raw/firms/chunk/ (cache): kalau skrip terputus,
jalankan ulang saja, potongan yang sudah ada tidak diunduh lagi.

Hasil: data/olah/firms_kalbar_bbox.csv
Batas API: 5000 transaksi / 10 menit per MAP_KEY (skrip ini jauh di bawah itu).
"""
import io
import time
from datetime import date, timedelta

import pandas as pd
import requests

from config import (BBOX_KALBAR, DATA_OLAH, DATA_RAW, FIRMS_SUMBER_NRT, FIRMS_SUMBER_SP,
                    TANGGAL_MULAI, ambil_map_key, catat_log)

URL_DASAR = "https://firms.modaps.eosdis.nasa.gov/api"
FOLDER_CHUNK = DATA_RAW / "firms" / "chunk"
KOLOM_UNIK = ["latitude", "longitude", "acq_date", "acq_time"]


def baca_csv_aman(teks_atau_path) -> pd.DataFrame:
    try:
        if isinstance(teks_atau_path, str):
            return pd.read_csv(io.StringIO(teks_atau_path))
        return pd.read_csv(teks_atau_path)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()


def cek_ketersediaan(map_key: str) -> dict:
    """Tanya ke FIRMS: tiap sumber data tersedia dari tanggal berapa sampai berapa."""
    r = requests.get(f"{URL_DASAR}/data_availability/csv/{map_key}/ALL", timeout=60)
    df = baca_csv_aman(r.text)
    if "data_id" not in df.columns:
        raise SystemExit(f"Gagal cek ketersediaan data FIRMS. Jawaban server:\n{r.text[:300]}")
    return {
        baris.data_id: (pd.to_datetime(baris.min_date).date(), pd.to_datetime(baris.max_date).date())
        for baris in df.itertuples()
    }


def ambil_potongan(map_key: str, sumber: str, tgl: date, hari: int):
    """Unduh satu potongan (maks 5 hari). Mengembalikan (DataFrame, dari_cache)."""
    berkas = FOLDER_CHUNK / f"{sumber}_{tgl:%Y%m%d}_{hari}d.csv"
    # Potongan 7 hari terakhir tidak di-cache karena datanya masih bisa bertambah.
    boleh_cache = tgl + timedelta(days=hari) < date.today() - timedelta(days=7)
    if boleh_cache and berkas.exists():
        return baca_csv_aman(berkas), True

    bbox = ",".join(str(x) for x in BBOX_KALBAR)
    url = f"{URL_DASAR}/area/csv/{map_key}/{sumber}/{bbox}/{hari}/{tgl:%Y-%m-%d}"
    for percobaan in range(1, 6):
        try:
            r = requests.get(url, timeout=120)
        except requests.RequestException as e:
            print(f"   koneksi gagal ({e}); coba lagi {10 * percobaan} detik")
            time.sleep(10 * percobaan)
            continue

        teks = r.text
        if r.status_code == 200 and (teks.startswith("latitude") or not teks.strip()):
            if boleh_cache:
                berkas.write_text(teks, encoding="utf-8")
            return baca_csv_aman(teks), False
        if "Invalid MAP_KEY" in teks:
            raise SystemExit("MAP_KEY ditolak FIRMS. Periksa isi file .env")
        if r.status_code == 429 or "limit" in teks.lower():
            print("   batas transaksi FIRMS tercapai, menunggu 60 detik...")
            time.sleep(60)
            continue
        print(f"   jawaban tak terduga (HTTP {r.status_code}): {teks[:120]!r}; coba lagi")
        time.sleep(5 * percobaan)
    raise RuntimeError(f"Gagal mengunduh {sumber} {tgl} setelah 5 percobaan")


def unduh_rentang(map_key: str, sumber: str, mulai: date, akhir: date) -> pd.DataFrame:
    if mulai > akhir:
        return pd.DataFrame()
    jumlah = (akhir - mulai).days // 5 + 1
    print(f"\n[{sumber}] {mulai} s.d. {akhir} (~{jumlah} permintaan)")
    potongan, ke, tgl = [], 0, mulai
    while tgl <= akhir:
        hari = min(5, (akhir - tgl).days + 1)
        df, dari_cache = ambil_potongan(map_key, sumber, tgl, hari)
        if len(df):
            df["sumber"] = sumber
            potongan.append(df)
        ke += 1
        if ke % 25 == 0 or tgl + timedelta(days=hari) > akhir:
            total = sum(len(p) for p in potongan)
            print(f"   {ke}/{jumlah} potongan selesai (sampai {tgl}), {total} hotspot sejauh ini")
        tgl += timedelta(days=hari)
        if not dari_cache:
            time.sleep(0.3)  # sopan terhadap server
    return pd.concat(potongan, ignore_index=True) if potongan else pd.DataFrame()


def main():
    map_key = ambil_map_key()
    tersedia = cek_ketersediaan(map_key)
    for s in (FIRMS_SUMBER_SP, FIRMS_SUMBER_NRT):
        if s not in tersedia:
            raise SystemExit(f"Sumber {s} tidak ada di daftar ketersediaan FIRMS: {list(tersedia)}")
    sp_min, sp_max = tersedia[FIRMS_SUMBER_SP]
    nrt_min, nrt_max = tersedia[FIRMS_SUMBER_NRT]
    print(f"Ketersediaan: SP {sp_min} s.d. {sp_max} | NRT {nrt_min} s.d. {nrt_max}")

    df_sp = unduh_rentang(map_key, FIRMS_SUMBER_SP, max(TANGGAL_MULAI, sp_min), sp_max)

    mulai_nrt = max(sp_max + timedelta(days=1), nrt_min)
    if nrt_min > sp_max + timedelta(days=1):
        print(f"\n⚠ Ada celah data {sp_max + timedelta(days=1)} s.d. {nrt_min - timedelta(days=1)} "
              "(SP belum ada, NRT sudah tidak tersedia). Catat sebagai keterbatasan di Bab 2.")
    df_nrt = unduh_rentang(map_key, FIRMS_SUMBER_NRT, mulai_nrt, min(date.today(), nrt_max))

    df = pd.concat([df_sp, df_nrt], ignore_index=True)
    if df.empty:
        raise SystemExit("Tidak ada hotspot yang terunduh. Periksa koneksi / MAP_KEY.")
    sebelum = len(df)
    df = df.drop_duplicates(subset=KOLOM_UNIK, keep="first")  # SP diutamakan
    df = df.sort_values(["acq_date", "acq_time"]).reset_index(drop=True)

    keluaran = DATA_OLAH / "firms_kalbar_bbox.csv"
    df.to_csv(keluaran, index=False)
    catat_log("NASA FIRMS VIIRS_SNPP_SP", f"{max(TANGGAL_MULAI, sp_min)} s.d. {sp_max}, bbox {BBOX_KALBAR}", len(df_sp))
    catat_log("NASA FIRMS VIIRS_SNPP_NRT", f"{mulai_nrt} s.d. {min(date.today(), nrt_max)}, bbox {BBOX_KALBAR}", len(df_nrt))

    print(f"\nSelesai: {len(df)} hotspot (duplikat dibuang: {sebelum - len(df)}) -> {keluaran}")
    print("Jumlah hotspot per tahun (masih kotak bbox, belum dipotong batas provinsi):")
    print(pd.to_datetime(df["acq_date"]).dt.year.value_counts().sort_index().to_string())


if __name__ == "__main__":
    main()
