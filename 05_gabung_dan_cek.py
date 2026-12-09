"""
05 - Gabungkan hotspot dengan batas wilayah, hitung hotspot harian per kabupaten,
     dan tampilkan bahan untuk memutuskan definisi "lonjakan hotspot" (R1).

Butuh hasil skrip 01 dan 02 (03 opsional, hanya dicek kelengkapannya).

Hasil:
  data/olah/hotspot_kalbar.csv               (tiap hotspot + kabupaten + desa + tanggal WIB)
  data/olah/hotspot_harian_kabupaten.csv     (jumlah hotspot per kabupaten per hari, 0 bila tidak ada)
  data/olah/eksplorasi_label.csv             (persentil & persentase kejadian tiap calon definisi)

PENTING: angka persentil di sini dihitung dari SELURUH data, hanya untuk eksplorasi.
Ambang final untuk label model WAJIB dihitung dari data latih saja (Hari 2-3), supaya tidak bocor.
"""
import geopandas as gpd
import pandas as pd

from config import DATA_OLAH, KEPERCAYAAN_DIPAKAI

HORIZON = 7  # hari ke depan


def tanggal_wib(df: pd.DataFrame) -> pd.Series:
    # acq_date + acq_time FIRMS dalam UTC. Lintasan malam VIIRS (~01.30 WIB) jatuh di tanggal UTC
    # sebelumnya, jadi dikonversi ke WIB supaya cocok dengan hari cuaca (Asia/Jakarta).
    jam = df["acq_time"].astype(int).astype(str).str.zfill(4)
    waktu_utc = pd.to_datetime(df["acq_date"] + " " + jam, format="%Y-%m-%d %H%M", utc=True)
    return waktu_utc.dt.tz_convert("Asia/Jakarta").dt.date


def main():
    hotspot = pd.read_csv(DATA_OLAH / "firms_kalbar_bbox.csv")
    kab = gpd.read_file(DATA_OLAH / "kabupaten_kalbar.geojson")
    desa = gpd.read_file(DATA_OLAH / "desa_kalbar.geojson")

    hotspot["tanggal_wib"] = tanggal_wib(hotspot)
    titik = gpd.GeoDataFrame(hotspot, geometry=gpd.points_from_xy(hotspot.longitude, hotspot.latitude), crs=4326)

    titik = gpd.sjoin(titik, kab[["kode_kab", "nama_kab", "geometry"]], how="inner", predicate="within")
    titik = titik.drop(columns="index_right")
    titik = gpd.sjoin(titik, desa[["kode_desa", "nama_desa", "geometry"]], how="left", predicate="within")
    titik = titik.drop(columns="index_right")
    print(f"Hotspot di dalam Kalimantan Barat: {len(titik)} dari {len(hotspot)} (sisanya di luar provinsi)")

    pd.DataFrame(titik.drop(columns="geometry")).to_csv(DATA_OLAH / "hotspot_kalbar.csv", index=False)

    print("\nSebaran tingkat kepercayaan:")
    print(titik["confidence"].value_counts().to_string())

    # ---- Jumlah hotspot harian per kabupaten (hanya kepercayaan nominal + high) ----
    dipakai = titik[titik["confidence"].isin(KEPERCAYAAN_DIPAKAI)]
    hitung = dipakai.groupby(["kode_kab", "tanggal_wib"]).size().rename("jumlah_hotspot")

    semua_tanggal = pd.date_range(hotspot["acq_date"].min(), pd.Timestamp.today().normalize(), freq="D").date
    kerangka = pd.MultiIndex.from_product([kab["kode_kab"], semua_tanggal], names=["kode_kab", "tanggal_wib"])
    harian = hitung.reindex(kerangka, fill_value=0).reset_index()
    harian = harian.merge(kab[["kode_kab", "nama_kab"]], on="kode_kab")
    harian.to_csv(DATA_OLAH / "hotspot_harian_kabupaten.csv", index=False)

    print("\nTotal hotspot (n+h) per tahun:")
    print(harian.groupby(pd.to_datetime(harian["tanggal_wib"]).dt.year)["jumlah_hotspot"].sum().to_string())

    # ---- Bahan definisi "lonjakan" ----
    # jumlah hotspot pada hari t+1 .. t+7 (yang akan diprediksi model)
    harian = harian.sort_values(["kode_kab", "tanggal_wib"])
    harian["maju_7hari"] = harian.groupby("kode_kab")["jumlah_hotspot"].transform(
        lambda s: s[::-1].rolling(HORIZON, min_periods=HORIZON).sum()[::-1].shift(-1)
    )
    data = harian.dropna(subset=["maju_7hari"])

    ringkas = data.groupby("nama_kab")["maju_7hari"].quantile([0.75, 0.90, 0.95]).unstack()
    ringkas.columns = ["p75", "p90", "p95"]
    ambang_p90 = data.groupby("kode_kab")["maju_7hari"].transform(lambda s: s.quantile(0.90))
    ringkas["kejadian_%_jika_>p90"] = (data.assign(y=data["maju_7hari"] > ambang_p90)
                                       .groupby("nama_kab")["y"].mean() * 100).round(1)
    for tetap in (10, 25, 50):
        ringkas[f"kejadian_%_jika_>={tetap}"] = (data.assign(y=data["maju_7hari"] >= tetap)
                                                 .groupby("nama_kab")["y"].mean() * 100).round(1)
    ringkas.to_csv(DATA_OLAH / "eksplorasi_label.csv")

    print("\nJumlah hotspot 7 hari ke depan per kabupaten (persentil) dan persentase hari 'lonjakan'")
    print("untuk beberapa calon definisi. Pilih definisi yang kejadiannya kira-kira 5-20%:")
    print(ringkas.round(1).to_string())

    # ---- Cek cuaca (opsional) ----
    berkas_cuaca = DATA_OLAH / "cuaca_harian_kabupaten.csv"
    if berkas_cuaca.exists():
        cuaca = pd.read_csv(berkas_cuaca)
        print(f"\nCuaca: {len(cuaca)} baris, {cuaca['tanggal'].min()} s.d. {cuaca['tanggal'].max()}, "
              f"{cuaca['kode_kab'].nunique()} kabupaten")
    else:
        print("\nCuaca belum diunduh (jalankan 03_cuaca_openmeteo.py).")


if __name__ == "__main__":
    main()
