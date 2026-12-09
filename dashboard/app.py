"""
Dashboard Command Center Karhutla Kalbar (R4).   [ORANG 3]

Peta & angka dibaca dari PostGIS (BUKAN memanggil API langsung dari browser).
Jalankan dari folder karhutla-data:
    python dashboard/app.py
lalu buka http://127.0.0.1:5000

Mode putar ulang (untuk demo memakai data arsip saat musim hujan / hotspot nol):
    isi DASHBOARD_ACUAN=2023-09-20 12:00+07 di file .env  -> dashboard menampilkan label MODE PUTAR ULANG
"""
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from flask import Flask, jsonify, render_template
from psycopg2.extras import RealDictCursor

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from config import _muat_env, koneksi_db  # noqa: E402

_muat_env()
ACUAN = os.environ.get("DASHBOARD_ACUAN", "").strip() or None
WIB = timezone(timedelta(hours=7))

# Batas "segar" tiap sumber (menit). Lewat dari ini -> peringatan "data terakhir"
BATAS_SEGAR = {"firms": 360, "open-meteo": 720, "model": 8 * 1440, "node": 2}
NAMA_SUMBER = {"firms": "NASA FIRMS (hotspot)", "open-meteo": "Open-Meteo (cuaca)",
               "model": "Model prediksi", "node": "Node sensor (SIMULASI)"}

app = Flask(__name__)


def kueri(sql, params=None):
    with koneksi_db() as sambung, sambung.cursor(cursor_factory=RealDictCursor) as cur:
        cur.execute(sql, params or {})
        hasil = cur.fetchall() if cur.description else []
    sambung.close()
    return hasil


def wib(waktu):
    return waktu.astimezone(WIB).strftime("%d/%m %H:%M WIB") if waktu else "belum pernah"


def param_acuan():
    return {"acuan": ACUAN or datetime.now(timezone.utc).isoformat()}


@app.route("/")
def beranda():
    return render_template("index.html", mode_putar_ulang=ACUAN)


@app.route("/api/kabupaten")
def kabupaten():
    """Poligon kabupaten (disederhanakan supaya ringan). Dimuat sekali."""
    baris = kueri("""SELECT kode_kab, nama_kab,
                            ST_AsGeoJSON(ST_SimplifyPreserveTopology(geom, 0.003), 5)::json AS geom
                     FROM kabupaten""")
    return jsonify({"type": "FeatureCollection", "features": [
        {"type": "Feature", "geometry": b["geom"], "properties": {"kode_kab": b["kode_kab"], "nama_kab": b["nama_kab"]}}
        for b in baris]})


def status_sumber():
    baris = {b["sumber"]: b for b in kueri("SELECT * FROM status_sumber")}
    node = kueri("SELECT max(diterima_utc) AS terakhir FROM pesan_node")[0]["terakhir"]
    baris["node"] = {"sumber": "node", "terakhir_berhasil_utc": node, "pesan": None}
    sekarang = datetime.now(timezone.utc)
    hasil = []
    for kunci, nama in NAMA_SUMBER.items():
        b = baris.get(kunci, {})
        terakhir = b.get("terakhir_berhasil_utc")
        umur = (sekarang - terakhir).total_seconds() / 60 if terakhir else None
        if terakhir is None:
            keadaan = "TIDAK ADA DATA"
        elif umur > BATAS_SEGAR[kunci] or (b.get("pesan") not in (None, "OK", "prediksi_terbaru.csv")):
            keadaan = "DATA TERAKHIR"
        else:
            keadaan = "SEGAR"
        hasil.append({"kunci": kunci, "nama": nama, "keadaan": keadaan, "terakhir": wib(terakhir),
                      "umur_menit": round(umur) if umur is not None else None,
                      "error": b.get("pesan") if b.get("pesan") not in (None, "OK", "prediksi_terbaru.csv") else None})
    return hasil


@app.route("/api/data")
def data():
    p = param_acuan()
    prediksi = kueri("""
        SELECT DISTINCT ON (pr.kode_kab) pr.kode_kab, k.nama_kab, pr.prob_lonjakan, pr.level,
               pr.tanggal_data, pr.berlaku_sampai
        FROM prediksi pr JOIN kabupaten k USING (kode_kab)
        ORDER BY pr.kode_kab, pr.tanggal_data DESC""")
    for pr in prediksi:
        pr["tanggal_data"], pr["berlaku_sampai"] = str(pr["tanggal_data"]), str(pr["berlaku_sampai"])

    hotspot = kueri("""
        SELECT h.latitude, h.longitude, h.confidence, h.frp, k.nama_kab,
               to_char(h.waktu_utc AT TIME ZONE 'Asia/Jakarta', 'DD/MM HH24:MI') AS waktu_wib,
               EXISTS (SELECT 1 FROM permukiman pm
                       WHERE ST_DWithin(h.geom::geography, pm.geom::geography, 3000)) AS dekat_permukiman
        FROM hotspot h LEFT JOIN kabupaten k USING (kode_kab)
        WHERE h.kode_kab IS NOT NULL
          AND h.waktu_utc > %(acuan)s::timestamptz - interval '48 hours'
          AND h.waktu_utc <= %(acuan)s::timestamptz
        ORDER BY h.waktu_utc DESC LIMIT 5000""", p)

    # KUERI 2 (ST_Intersects): hotspot per kabupaten 7 hari
    per_kab = {b["kode_kab"]: b for b in kueri("""
        SELECT k.kode_kab, count(h.id) AS hotspot_7hari,
               count(h.id) FILTER (WHERE h.confidence = 'h') AS tinggi_7hari
        FROM kabupaten k
        LEFT JOIN hotspot h ON ST_Intersects(k.geom, h.geom)
             AND h.waktu_utc > %(acuan)s::timestamptz - interval '7 days'
             AND h.waktu_utc <= %(acuan)s::timestamptz
        GROUP BY k.kode_kab""", p)}

    # KUERI 3 (ST_Buffer): zona waspada 5 km & desa di dalamnya
    zona = kueri("""
        SELECT ST_AsGeoJSON(ST_Union(ST_Buffer(geom::geography, 5000)::geometry), 5)::json AS geom
        FROM hotspot
        WHERE kode_kab IS NOT NULL AND confidence IN ('n', 'h')
          AND waktu_utc > %(acuan)s::timestamptz - interval '48 hours'
          AND waktu_utc <= %(acuan)s::timestamptz""", p)[0]["geom"]
    desa_waspada = kueri("""
        WITH zona AS (
            SELECT ST_Union(ST_Buffer(geom::geography, 5000)::geometry) AS geom FROM hotspot
            WHERE kode_kab IS NOT NULL AND confidence IN ('n', 'h')
              AND waktu_utc > %(acuan)s::timestamptz - interval '48 hours'
              AND waktu_utc <= %(acuan)s::timestamptz)
        SELECT d.nama_desa, d.nama_kec, d.nama_kab FROM desa d JOIN zona z
        ON z.geom IS NOT NULL AND ST_Intersects(d.geom, z.geom)
        ORDER BY d.nama_kab, d.nama_desa""", p)

    node = kueri("""
        SELECT n.node_id, n.nama, n.label, ST_Y(n.geom) AS lat, ST_X(n.geom) AS lon,
               m.status, m.suhu, m.kelembapan_gambut, m.diterima_utc
        FROM node_sensor n
        LEFT JOIN LATERAL (SELECT * FROM pesan_node pn WHERE pn.node_id = n.node_id AND pn.jenis = 'data'
                           ORDER BY pn.diterima_utc DESC LIMIT 1) m ON true""")
    for n in node:
        n["terakhir"] = wib(n.pop("diterima_utc"))

    dekat = [h for h in hotspot if h["confidence"] == "h" and h["dekat_permukiman"]]
    sumber = status_sumber()

    # ----- Tabel prioritas -----
    prioritas = []
    for pr in prediksi:
        k = per_kab.get(pr["kode_kab"], {})
        prioritas.append({
            "nama_kab": pr["nama_kab"], "level": pr["level"], "prob": pr["prob_lonjakan"],
            "berlaku_sampai": str(pr["berlaku_sampai"]),
            "hotspot_7hari": k.get("hotspot_7hari", 0), "tinggi_7hari": k.get("tinggi_7hari", 0),
            "dekat_permukiman": sum(1 for h in dekat if h["nama_kab"] == pr["nama_kab"]),
        })
    urutan = {"TINGGI": 0, "SEDANG": 1, "RENDAH": 2}
    prioritas.sort(key=lambda r: (urutan.get(r["level"], 3), -r["dekat_permukiman"], -(r["prob"] or 0)))

    # ----- Alert teragregasi, 3 tingkat (AWAS > SIAGA > INFO), menjawab 5 hal -----
    alert = []
    tinggi = [r for r in prioritas if r["level"] == "TINGGI"]
    sedang = [r for r in prioritas if r["level"] == "SEDANG"]
    if dekat:
        kab = sorted({h["nama_kab"] for h in dekat})
        alert.append({"tingkat": 3, "apa": f"{len(dekat)} hotspot kepercayaan tinggi ≤ 3 km dari permukiman",
                      "dimana": ", ".join(kab), "kepastian": "Deteksi satelit (bukan titik api terkonfirmasi)",
                      "tindakan": "Kirim patroli cek lapangan ke lokasi terdekat permukiman lebih dulu",
                      "berlaku": "48 jam sejak deteksi"})
    if tinggi:
        alert.append({"tingkat": 3, "apa": f"Risiko TINGGI lonjakan hotspot di {len(tinggi)} kabupaten",
                      "dimana": ", ".join(r["nama_kab"] for r in tinggi),
                      "kepastian": "Peluang model " + ", ".join(f"{r['prob']:.0%}" for r in tinggi),
                      "tindakan": "Siagakan regu pemadam & patroli rutin", "berlaku": f"s.d. {tinggi[0]['berlaku_sampai']}"})
    for n in node:
        if n["status"] in ("BAHAYA", "WASPADA", "SENSOR_ERROR"):
            alert.append({"tingkat": 3 if n["status"] == "BAHAYA" else 2,
                          "apa": f"Node gambut: {n['status']} (SIMULASI)", "dimana": n["nama"],
                          "kepastian": f"Suhu {n['suhu']} °C, kelembapan gambut {n['kelembapan_gambut']}%",
                          "tindakan": "Verifikasi ke lokasi node", "berlaku": f"pembacaan {n['terakhir']}"})
    if sedang:
        alert.append({"tingkat": 2, "apa": f"Risiko SEDANG lonjakan hotspot di {len(sedang)} kabupaten",
                      "dimana": ", ".join(r["nama_kab"] for r in sedang), "kepastian": "Peluang model di atas ambang",
                      "tindakan": "Pantau & siapkan peringatan desa", "berlaku": f"s.d. {sedang[0]['berlaku_sampai']}"})
    if desa_waspada:
        alert.append({"tingkat": 2, "apa": f"{len(desa_waspada)} desa dalam zona waspada 5 km",
                      "dimana": ", ".join(sorted({d['nama_kab'] for d in desa_waspada})),
                      "kepastian": "Radius 5 km dari hotspot 48 jam terakhir",
                      "tindakan": "Terbitkan peringatan ke kepala desa", "berlaku": "48 jam"})
    for s in sumber:
        if s["keadaan"] != "SEGAR":
            alert.append({"tingkat": 1, "apa": f"{s['nama']}: {s['keadaan']}", "dimana": "Sistem",
                          "kepastian": f"Terakhir berhasil {s['terakhir']}" + (f" | error: {s['error']}" if s["error"] else ""),
                          "tindakan": "Angka di layar memakai data terakhir; cek koneksi/sumber", "berlaku": "sampai pulih"})

    kpi = {
        "hotspot_48j": len(hotspot),
        "dekat_permukiman": len(dekat),
        "desa_waspada": len(desa_waspada),
        "kab_tinggi": len(tinggi),
        "kab_sedang": len(sedang),
        "node_status": node[0]["status"] if node and node[0]["status"] else "TIDAK ADA DATA",
    }
    return jsonify({
        "dibuat": wib(datetime.now(timezone.utc)),
        "acuan": ACUAN, "sumber": sumber, "kpi": kpi, "prediksi": prediksi, "hotspot": hotspot,
        "zona": zona, "desa_waspada": desa_waspada[:100], "node": node, "prioritas": prioritas,
        "alert": sorted(alert, key=lambda a: -a["tingkat"]),
    })


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=False)
