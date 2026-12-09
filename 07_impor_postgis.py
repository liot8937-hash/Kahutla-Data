"""
07 - Buat database + tabel PostGIS, lalu masukkan data hasil skrip 01b-06.   [ORANG 3]

Sebelum menjalankan:
  - PostgreSQL + PostGIS sudah terinstal
  - File .env berisi PG_HOST, PG_PORT, PG_DB, PG_USER, PG_PASSWORD
Yang dimasukkan:
  kabupaten_kalbar.geojson, desa_kalbar.geojson, permukiman_kalbar.geojson,
  hotspot_kalbar.csv, dan (bila sudah ada dari Orang 1) hasil_model/prediksi_terbaru.csv
Aman dijalankan berulang: data yang sudah ada dilewati / diperbarui, tidak dobel.

Pemakaian:
  python 07_impor_postgis.py              -> semua
  python 07_impor_postgis.py prediksi     -> hanya memperbarui prediksi (setelah Orang 1 menjalankan 06)
"""
import json
import os
import sys

import pandas as pd
import psycopg2
from psycopg2.extras import execute_values

from config import DATA_OLAH, ROOT, _muat_env, koneksi_db


def pastikan_database_ada():
    _muat_env()
    nama_db = os.environ.get("PG_DB", "karhutla")
    try:
        koneksi_db().close()
        return
    except psycopg2.OperationalError as e:
        if "does not exist" not in str(e):
            raise SystemExit(f"Gagal tersambung ke PostgreSQL: {e}\nPeriksa PG_PASSWORD di file .env "
                             "dan pastikan layanan PostgreSQL berjalan.")
    print(f"Database '{nama_db}' belum ada, membuat...")
    sambung = psycopg2.connect(host=os.environ.get("PG_HOST", "localhost"),
                               port=int(os.environ.get("PG_PORT", "5432")), dbname="postgres",
                               user=os.environ.get("PG_USER", "postgres"),
                               password=os.environ.get("PG_PASSWORD", ""))
    sambung.autocommit = True
    sambung.cursor().execute(f'CREATE DATABASE "{nama_db}"')
    sambung.close()


def jalankan_skema(cur):
    cur.execute((ROOT / "sql" / "01_skema.sql").read_text(encoding="utf-8"))
    print("Skema tabel siap (kabupaten, desa, permukiman, hotspot, prediksi, cuaca_prakiraan, "
          "node_sensor, pesan_node, status_sumber)")


def baca_geojson(nama):
    berkas = DATA_OLAH / nama
    if not berkas.exists():
        raise SystemExit(f"{berkas} belum ada. Jalankan skrip 02/04 dulu.")
    return json.loads(berkas.read_text(encoding="utf-8"))["features"]


def impor_kabupaten_desa(cur):
    baris = [(f["properties"]["kode_kab"], f["properties"]["nama_kab"], f["properties"].get("jenis"),
              json.dumps(f["geometry"])) for f in baca_geojson("kabupaten_kalbar.geojson")]
    execute_values(cur, """
        INSERT INTO kabupaten (kode_kab, nama_kab, jenis, geom) VALUES %s
        ON CONFLICT (kode_kab) DO UPDATE SET nama_kab = EXCLUDED.nama_kab, geom = EXCLUDED.geom""",
        baris, template="(%s, %s, %s, ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326)))")
    print(f"kabupaten : {len(baris)}")

    baris = [(p["kode_desa"], p["nama_desa"], p["nama_kec"], p["kode_kab"], p["nama_kab"], json.dumps(f["geometry"]))
             for f in baca_geojson("desa_kalbar.geojson") for p in [f["properties"]]]
    execute_values(cur, """
        INSERT INTO desa (kode_desa, nama_desa, nama_kec, kode_kab, nama_kab, geom) VALUES %s
        ON CONFLICT (kode_desa) DO NOTHING""",
        baris, template="(%s, %s, %s, %s, %s, ST_Multi(ST_SetSRID(ST_GeomFromGeoJSON(%s), 4326)))",
        page_size=500)
    print(f"desa      : {len(baris)}")


def impor_permukiman(cur):
    baris = [(f["properties"]["osm_id"], f["properties"].get("nama"), f["properties"].get("jenis"),
              f["geometry"]["coordinates"][0], f["geometry"]["coordinates"][1])
             for f in baca_geojson("permukiman_kalbar.geojson")]
    execute_values(cur, """
        INSERT INTO permukiman (osm_id, nama, jenis, geom) VALUES %s ON CONFLICT (osm_id) DO NOTHING""",
        baris, template="(%s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326))", page_size=2000)
    # Buang permukiman di luar Kalbar (bila diambil lewat bbox)
    cur.execute("""DELETE FROM permukiman p WHERE NOT EXISTS
                   (SELECT 1 FROM kabupaten k WHERE ST_Intersects(k.geom, p.geom))""")
    print(f"permukiman: {len(baris)} (yang di luar Kalbar dibuang: {cur.rowcount})")


def impor_hotspot(cur):
    berkas = DATA_OLAH / "hotspot_kalbar.csv"
    if not berkas.exists():
        raise SystemExit(f"{berkas} belum ada. Jalankan skrip 05 dulu.")
    df = pd.read_csv(berkas)
    jam = df["acq_time"].astype(int).astype(str).str.zfill(4)
    df["waktu_utc"] = pd.to_datetime(df["acq_date"] + " " + jam, format="%Y-%m-%d %H%M", utc=True)
    baris = list(zip(df["waktu_utc"].dt.strftime("%Y-%m-%d %H:%M:%S+00"), df["latitude"], df["longitude"],
                     df["confidence"].astype(str), df["frp"].astype(float), df["sumber"].astype(str),
                     df["kode_kab"], df["longitude"], df["latitude"]))
    execute_values(cur, """
        INSERT INTO hotspot (waktu_utc, latitude, longitude, confidence, frp, sumber, kode_kab, geom) VALUES %s
        ON CONFLICT (latitude, longitude, waktu_utc) DO NOTHING""",
        baris, template="(%s, %s, %s, %s, %s, %s, %s, ST_SetSRID(ST_MakePoint(%s, %s), 4326))", page_size=5000)
    print(f"hotspot   : {len(baris)} baris diproses (arsip FIRMS)")


def impor_prediksi(cur):
    berkas = DATA_OLAH / "hasil_model" / "prediksi_terbaru.csv"
    if not berkas.exists():
        print("prediksi  : belum ada (menunggu Orang 1 menjalankan 06_model.py)")
        return
    df = pd.read_csv(berkas)
    baris = list(df[["kode_kab", "tanggal_data", "berlaku_mulai", "berlaku_sampai", "prob_lonjakan", "level"]]
                 .itertuples(index=False, name=None))
    execute_values(cur, """
        INSERT INTO prediksi (kode_kab, tanggal_data, berlaku_mulai, berlaku_sampai, prob_lonjakan, level) VALUES %s
        ON CONFLICT (kode_kab, tanggal_data) DO UPDATE
        SET prob_lonjakan = EXCLUDED.prob_lonjakan, level = EXCLUDED.level, dibuat_utc = now()""", baris)
    cur.execute("""INSERT INTO status_sumber (sumber, terakhir_berhasil_utc, terakhir_dicoba_utc, jumlah_baris, pesan)
                   VALUES ('model', now(), now(), %s, 'prediksi_terbaru.csv')
                   ON CONFLICT (sumber) DO UPDATE SET terakhir_berhasil_utc = now(), terakhir_dicoba_utc = now(),
                   jumlah_baris = EXCLUDED.jumlah_baris, pesan = EXCLUDED.pesan""", (len(baris),))
    print(f"prediksi  : {len(baris)} kabupaten")


def main():
    pastikan_database_ada()
    with koneksi_db() as sambung, sambung.cursor() as cur:
        jalankan_skema(cur)
        if len(sys.argv) > 1 and sys.argv[1] == "prediksi":
            impor_prediksi(cur)
        else:
            impor_kabupaten_desa(cur)
            impor_permukiman(cur)
            impor_hotspot(cur)
            impor_prediksi(cur)
        cur.execute("ANALYZE")
    print("\nSelesai. Cek di pgAdmin: database 'karhutla' -> Schemas -> public -> Tables")


if __name__ == "__main__":
    main()
