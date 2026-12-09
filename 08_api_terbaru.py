"""
08 - Ambil data TERBARU dari dua Open API nyata, simpan ke PostGIS (cache).   [ORANG 3]

  1. NASA FIRMS  : hotspot VIIRS NOAA-20 NRT 2 hari terakhir (butuh FIRMS_MAP_KEY di .env)
  2. Open-Meteo  : prakiraan cuaca 7 hari per kabupaten (tanpa key)

Aturan brief R4 yang dipenuhi:
  - Peta membaca dari basis data sendiri, BUKAN memanggil API langsung dari browser
  - Cache: API tidak dipanggil lagi bila data masih segar (FIRMS 60 menit, Open-Meteo 3 jam)
  - Batas permintaan: HTTP 429 / "limit" -> tunggu lalu coba lagi, tidak membanjiri server
  - Bila API gagal: data lama TETAP dipakai, status_sumber mencatat error -> dashboard
    menampilkan "data terakhir" + peringatan, bukan peta kosong

Pemakaian:
  python 08_api_terbaru.py                 -> sekali jalan
  python 08_api_terbaru.py --loop          -> terus berjalan, cek tiap 10 menit (biarkan saat demo)
  python 08_api_terbaru.py --paksa         -> abaikan cache
  python 08_api_terbaru.py --blokir firms  -> SIMULASI sumber FIRMS gagal (uji gangguan opsional R5)
"""
import io
import sys
import time

import pandas as pd
import requests
from psycopg2.extras import execute_values

from config import BBOX_KALBAR, DATA_OLAH, FIRMS_SUMBER_NRT, ambil_map_key, koneksi_db

SEGAR_MENIT = {"firms": 60, "open-meteo": 180}
JEDA_LOOP_DETIK = 600


def status_segar(cur, sumber) -> bool:
    cur.execute("SELECT now() - terakhir_berhasil_utc < %s * interval '1 minute' FROM status_sumber WHERE sumber = %s",
                (SEGAR_MENIT[sumber], sumber))
    hasil = cur.fetchone()
    return bool(hasil and hasil[0])


def catat_status(cur, sumber, berhasil, jumlah=None, pesan=None):
    if berhasil:
        cur.execute("""INSERT INTO status_sumber (sumber, terakhir_berhasil_utc, terakhir_dicoba_utc, jumlah_baris, pesan)
                       VALUES (%s, now(), now(), %s, 'OK')
                       ON CONFLICT (sumber) DO UPDATE SET terakhir_berhasil_utc = now(), terakhir_dicoba_utc = now(),
                       jumlah_baris = EXCLUDED.jumlah_baris, pesan = 'OK'""", (sumber, jumlah))
    else:
        cur.execute("""INSERT INTO status_sumber (sumber, terakhir_dicoba_utc, pesan) VALUES (%s, now(), %s)
                       ON CONFLICT (sumber) DO UPDATE SET terakhir_dicoba_utc = now(), pesan = EXCLUDED.pesan""",
                    (sumber, pesan[:300]))


def minta(url, params=None):
    for percobaan in range(1, 4):
        r = requests.get(url, params=params, timeout=60)
        if r.status_code == 429 or "exceeding allowed transaction limit" in r.text.lower():
            print(f"   batas permintaan tercapai, menunggu {30 * percobaan} detik")
            time.sleep(30 * percobaan)
            continue
        r.raise_for_status()
        return r
    raise RuntimeError("batas permintaan API terus tercapai")


def ambil_firms(cur):
    map_key = ambil_map_key()
    bbox = ",".join(str(x) for x in BBOX_KALBAR)
    r = minta(f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/{map_key}/{FIRMS_SUMBER_NRT}/{bbox}/2")
    if not r.text.startswith("latitude"):
        raise RuntimeError(f"jawaban FIRMS tak terduga: {r.text[:120]}")
    df = pd.read_csv(io.StringIO(r.text))
    if df.empty:
        return 0
    jam = df["acq_time"].astype(int).astype(str).str.zfill(4)
    waktu = pd.to_datetime(df["acq_date"] + " " + jam, format="%Y-%m-%d %H%M", utc=True)
    baris = list(zip(waktu.dt.strftime("%Y-%m-%d %H:%M:%S+00"), df["latitude"], df["longitude"],
                     df["confidence"].astype(str), df["frp"].astype(float), df["longitude"], df["latitude"]))
    execute_values(cur, """
        INSERT INTO hotspot (waktu_utc, latitude, longitude, confidence, frp, sumber, geom) VALUES %s
        ON CONFLICT (latitude, longitude, waktu_utc) DO NOTHING""",
        baris, template="(%s, %s, %s, %s, %s, 'API_NRT', ST_SetSRID(ST_MakePoint(%s, %s), 4326))")
    cur.execute("""UPDATE hotspot h SET kode_kab = k.kode_kab FROM kabupaten k
                   WHERE h.kode_kab IS NULL AND ST_Intersects(k.geom, h.geom)""")
    return len(baris)


def ambil_open_meteo(cur):
    titik = pd.read_csv(DATA_OLAH / "titik_tengah_kabupaten.csv")
    r = minta("https://api.open-meteo.com/v1/forecast", params={
        "latitude": ",".join(titik["lat"].astype(str)),
        "longitude": ",".join(titik["lon"].astype(str)),
        "daily": "precipitation_sum,temperature_2m_max,relative_humidity_2m_min",
        "timezone": "Asia/Jakarta", "forecast_days": 7,
    })
    data = r.json()
    if isinstance(data, dict):   # satu titik -> objek, banyak titik -> daftar
        data = [data]
    baris = []
    for kode, lokasi in zip(titik["kode_kab"], data):
        d = lokasi["daily"]
        for i, tgl in enumerate(d["time"]):
            baris.append((kode, tgl, d["precipitation_sum"][i], d["temperature_2m_max"][i],
                          d["relative_humidity_2m_min"][i]))
    execute_values(cur, """
        INSERT INTO cuaca_prakiraan (kode_kab, tanggal, hujan_mm, suhu_maks, rh_min) VALUES %s
        ON CONFLICT (kode_kab, tanggal) DO UPDATE SET hujan_mm = EXCLUDED.hujan_mm,
        suhu_maks = EXCLUDED.suhu_maks, rh_min = EXCLUDED.rh_min, diambil_utc = now()""", baris)
    return len(baris)


def satu_putaran(paksa=False, blokir=()):
    with koneksi_db() as sambung, sambung.cursor() as cur:
        for sumber, fungsi in (("firms", ambil_firms), ("open-meteo", ambil_open_meteo)):
            if not paksa and sumber not in blokir and status_segar(cur, sumber):
                print(f"[{sumber}] masih segar, pakai cache (tidak memanggil API)")
                continue
            try:
                if sumber in blokir:
                    raise RuntimeError("SIMULASI: sumber diblokir untuk uji gangguan")
                jumlah = fungsi(cur)
                catat_status(cur, sumber, True, jumlah)
                print(f"[{sumber}] berhasil, {jumlah} baris")
            except Exception as e:   # sumber gagal -> data lama tetap dipakai
                sambung.rollback()
                catat_status(cur, sumber, False, pesan=str(e))
                print(f"[{sumber}] GAGAL: {e} -> dashboard memakai data terakhir")
            sambung.commit()


def main():
    argumen = sys.argv[1:]
    blokir = ()
    if "--blokir" in argumen:
        blokir = (argumen[argumen.index("--blokir") + 1],)
    if "--loop" in argumen:
        while True:
            satu_putaran("--paksa" in argumen, blokir)
            print(f"menunggu {JEDA_LOOP_DETIK // 60} menit... (Ctrl+C untuk berhenti)\n")
            time.sleep(JEDA_LOOP_DETIK)
    else:
        satu_putaran("--paksa" in argumen, blokir)


if __name__ == "__main__":
    main()
