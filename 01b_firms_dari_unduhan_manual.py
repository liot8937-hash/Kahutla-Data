"""
01b - PENGGANTI skrip 01 bila hotspot diunduh manual dari FIRMS "Download Archived Data".

Bisa membaca CSV maupun SHAPEFILE.
Cara pakai:
  1. Ekstrak ZIP dari email FIRMS.
  2. Pindahkan SEMUA filenya (.shp .shx .dbf .prj .cpg, atau .csv) ke data/raw/firms/manual/
     -> file .shp/.shx/.dbf dengan nama yang sama harus berada di folder yang sama.
  3. python 01b_firms_dari_unduhan_manual.py
Hasilnya sama dengan skrip 01 (data/olah/firms_kalbar_bbox.csv), jadi skrip 02-05 tetap jalan.

fire_archive_* = data SP (arsip, sudah divalidasi), fire_nrt_* = data terbaru (NRT).
"""
import geopandas as gpd
import pandas as pd

from config import BBOX_KALBAR, DATA_OLAH, DATA_RAW, TANGGAL_MULAI, catat_log

FOLDER = DATA_RAW / "firms" / "manual"
FOLDER.mkdir(parents=True, exist_ok=True)


def baca_berkas(path) -> pd.DataFrame:
    if path.suffix.lower() == ".shp":
        # bbox: hanya titik di kotak Kalbar yang dibaca (lebih cepat untuk file seluruh Indonesia)
        gdf = gpd.read_file(path, bbox=BBOX_KALBAR)
        df = pd.DataFrame(gdf.drop(columns="geometry"))
    else:
        df = pd.read_csv(path)

    df.columns = [c.lower() for c in df.columns]   # shapefile memakai huruf besar (LATITUDE, ACQ_DATE, ...)
    df["acq_date"] = pd.to_datetime(df["acq_date"]).dt.strftime("%Y-%m-%d")
    df["acq_time"] = pd.to_numeric(df["acq_time"]).astype(int)   # "0545" -> 545
    df["sumber"] = "SP" if "archive" in path.name.lower() else "NRT"
    return df


def main():
    berkas = sorted(list(FOLDER.glob("*.shp")) + list(FOLDER.glob("*.csv")))
    if not berkas:
        raise SystemExit(f"Belum ada file .shp / .csv di {FOLDER}. Taruh file dari email FIRMS di sana.")

    bagian = []
    for b in berkas:
        print(f"Membaca {b.name} ...")
        df = baca_berkas(b)
        print(f"   {len(df)} hotspot di kotak Kalbar")
        bagian.append(df)

    df = pd.concat(bagian, ignore_index=True)

    barat, selatan, timur, utara = BBOX_KALBAR
    df = df[df.longitude.between(barat, timur) & df.latitude.between(selatan, utara)]
    df = df[pd.to_datetime(df["acq_date"]) >= pd.Timestamp(TANGGAL_MULAI)]

    # Kolom TYPE (hanya ada di arsip): 0 = dugaan kebakaran vegetasi, 1 = gunung api,
    # 2 = sumber panas statis (industri/gas flare), 3 = lepas pantai. Yang bukan 0 dibuang.
    if "type" in df.columns:
        bukan_vegetasi = df["type"].notna() & (df["type"] != 0)
        print(f"Dibuang karena bukan kebakaran vegetasi (TYPE != 0): {int(bukan_vegetasi.sum())}")
        df = df[~bukan_vegetasi]

    # SP diutamakan bila titik yang sama ada di SP dan NRT
    df = df.sort_values("sumber", key=lambda s: s.map({"SP": 0, "NRT": 1}))
    sebelum = len(df)
    df = df.drop_duplicates(subset=["latitude", "longitude", "acq_date", "acq_time"], keep="first")
    df = df.sort_values(["acq_date", "acq_time"]).reset_index(drop=True)

    keluaran = DATA_OLAH / "firms_kalbar_bbox.csv"
    df.to_csv(keluaran, index=False)
    catat_log("NASA FIRMS VIIRS NOAA-20 (unduh manual Archive Download)",
              f"{df['acq_date'].min()} s.d. {df['acq_date'].max()}, file: {', '.join(b.name for b in berkas)}", len(df))

    print(f"\nSelesai: {len(df)} hotspot (duplikat dibuang: {sebelum - len(df)}) -> {keluaran}")
    print(f"Rentang tanggal: {df['acq_date'].min()} s.d. {df['acq_date'].max()}")
    print("Jumlah per sumber:", df["sumber"].value_counts().to_dict())
    print("Jumlah hotspot per tahun (kotak bbox, belum dipotong batas provinsi):")
    print(pd.to_datetime(df["acq_date"]).dt.year.value_counts().sort_index().to_string())


if __name__ == "__main__":
    main()
