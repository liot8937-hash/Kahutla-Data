"""
02 - Siapkan batas kabupaten/kota dan desa Kalimantan Barat dari GADM 4.1.

LANGKAH MANUAL dulu:
  1. Buka https://gadm.org/download_country.html  -> pilih Indonesia
  2. Unduh "GeoJSON" level 2 (kabupaten/kota) dan level 4 (desa)
  3. Ekstrak ke folder data/raw/batas/ sehingga ada:
        data/raw/batas/gadm41_IDN_2.json
        data/raw/batas/gadm41_IDN_4.json

Hasil:
  data/olah/kabupaten_kalbar.geojson
  data/olah/desa_kalbar.geojson
  data/olah/titik_tengah_kabupaten.csv   (dipakai skrip cuaca)

Lisensi GADM: bebas untuk penggunaan akademik/nonkomersial. Cantumkan sumbernya.
Catatan jujur: batas desa GADM bisa tidak memuat desa hasil pemekaran terbaru.
"""
import geopandas as gpd
import pandas as pd

from config import DATA_OLAH, DATA_RAW, NAMA_PROVINSI, catat_log


def normalisasi(teks) -> str:
    # GADM menulis nama Indonesia tanpa spasi, misalnya "KalimantanBarat"
    return str(teks).replace(" ", "").lower()


def cari_berkas(level: int):
    """Cari file GADM walaupun tersimpan di dalam folder hasil 'Extract All' atau masih berupa ZIP."""
    import zipfile
    folder = DATA_RAW / "batas"
    nama = f"gadm41_IDN_{level}.json"

    # 1) file .json asli (di folder batas atau di subfolder mana pun di dalamnya)
    for p in sorted(folder.rglob(nama)):
        if p.is_file():
            return p

    # 2) masih berupa ZIP -> ekstrak otomatis
    for p in sorted(folder.rglob("*.zip")):
        with zipfile.ZipFile(p) as z:
            isi = [n for n in z.namelist() if n.endswith(nama)]
            if isi:
                tujuan = folder / f"_ekstrak_level{level}"
                print(f"Mengekstrak {nama} dari {p.name} ...")
                z.extract(isi[0], tujuan)
                return tujuan / isi[0]

    raise SystemExit(
        f"File {nama} tidak ditemukan di {folder} (juga tidak di subfolder atau ZIP).\n"
        f"Unduh GeoJSON level {level} Indonesia dari https://gadm.org/download_country.html "
        "lalu taruh di data/raw/batas/"
    )


def baca_level(level: int) -> gpd.GeoDataFrame:
    berkas = cari_berkas(level)
    print(f"Membaca {berkas} (bisa agak lama untuk level 4)...")
    gdf = gpd.read_file(berkas)
    gdf = gdf[gdf["NAME_1"].map(normalisasi) == normalisasi(NAMA_PROVINSI)]
    if gdf.empty:
        raise SystemExit(f"Tidak menemukan {NAMA_PROVINSI} di kolom NAME_1 file {berkas.name}")
    return gdf.to_crs(4326)


import re

# GADM menulis nama tanpa spasi & masih memakai nama lama "Pontianak" untuk Kabupaten Mempawah (berganti 2014)
NAMA_KAB_RAPI = {"Pontianak": "Mempawah", "KotaPontianak": "Kota Pontianak", "Singkawang": "Kota Singkawang"}


def rapikan_nama(nama) -> str:
    nama = str(nama)
    if nama in NAMA_KAB_RAPI:
        return NAMA_KAB_RAPI[nama]
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", nama)   # "KapuasHulu" -> "Kapuas Hulu"


def main():
    kab = baca_level(2)
    kab = kab.rename(columns={"GID_2": "kode_kab", "NAME_2": "nama_kab", "TYPE_2": "jenis"})
    kab["nama_kab"] = kab["nama_kab"].map(rapikan_nama)
    kab = kab[["kode_kab", "nama_kab", "jenis", "geometry"]].reset_index(drop=True)
    kab.to_file(DATA_OLAH / "kabupaten_kalbar.geojson", driver="GeoJSON")
    print(f"Kabupaten/kota Kalbar: {len(kab)} (seharusnya 14)")
    print(kab[["kode_kab", "nama_kab", "jenis"]].to_string(index=False))

    # Titik di dalam poligon (bukan centroid biasa, supaya pasti berada di dalam wilayah)
    titik = kab.representative_point()
    tengah = pd.DataFrame({
        "kode_kab": kab["kode_kab"],
        "nama_kab": kab["nama_kab"],
        "lat": titik.y.round(4),
        "lon": titik.x.round(4),
    })
    tengah.to_csv(DATA_OLAH / "titik_tengah_kabupaten.csv", index=False)

    desa = baca_level(4)
    desa = desa.rename(columns={"GID_4": "kode_desa", "NAME_4": "nama_desa",
                                "NAME_3": "nama_kec", "GID_2": "kode_kab", "NAME_2": "nama_kab"})
    desa = desa[["kode_desa", "nama_desa", "nama_kec", "kode_kab", "nama_kab", "geometry"]]
    for kolom in ("nama_desa", "nama_kec"):
        desa[kolom] = desa[kolom].map(lambda n: re.sub(r"(?<=[a-z])(?=[A-Z])", " ", str(n)))
    desa["nama_kab"] = desa["nama_kab"].map(rapikan_nama)
    desa.to_file(DATA_OLAH / "desa_kalbar.geojson", driver="GeoJSON")
    print(f"\nDesa/kelurahan Kalbar: {len(desa)}")

    catat_log("GADM 4.1 level 2", f"kabupaten/kota {NAMA_PROVINSI}", len(kab))
    catat_log("GADM 4.1 level 4", f"desa/kelurahan {NAMA_PROVINSI}", len(desa))
    print("Selesai -> data/olah/kabupaten_kalbar.geojson, desa_kalbar.geojson, titik_tengah_kabupaten.csv")


if __name__ == "__main__":
    main()
