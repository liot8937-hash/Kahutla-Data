"""
04 - Ambil titik permukiman (kota, desa, dusun) Kalimantan Barat dari OpenStreetMap lewat Overpass API.

Dipakai di dashboard untuk kueri ST_DWithin: "hotspot berkepercayaan tinggi dalam 3 km dari permukiman".
Hasil: data/olah/permukiman_kalbar.geojson
Atribusi: "© OpenStreetMap contributors" (lisensi ODbL).
Keterbatasan: kelengkapan data OSM di pedalaman Kalbar tidak merata.
"""
import json
import time

import requests

from config import BBOX_KALBAR, DATA_OLAH, DATA_RAW, NAMA_PROVINSI, catat_log

SERVER = ["https://overpass-api.de/api/interpreter",
          "https://overpass.kumi.systems/api/interpreter"]
JENIS = "city|town|village|hamlet|suburb"
HEADER = {"User-Agent": "Proyek-Akhir-SK3104-Karhutla/1.0 (tugas kuliah)"}


def kueri_area() -> str:
    return f"""
[out:json][timeout:180];
area["boundary"="administrative"]["admin_level"="4"]["name"="{NAMA_PROVINSI}"]->.prov;
node["place"~"^({JENIS})$"](area.prov);
out body;
"""


def kueri_bbox() -> str:
    barat, selatan, timur, utara = BBOX_KALBAR
    return f"""
[out:json][timeout:180];
node["place"~"^({JENIS})$"]({selatan},{barat},{utara},{timur});
out body;
"""


def jalankan(kueri: str) -> list:
    for server in SERVER:
        for percobaan in range(1, 4):
            try:
                r = requests.post(server, data={"data": kueri}, headers=HEADER, timeout=240)
                if r.status_code == 200:
                    return r.json().get("elements", [])
                print(f"   {server} HTTP {r.status_code}; coba lagi")
            except requests.RequestException as e:
                print(f"   {server} gagal ({e})")
            time.sleep(15 * percobaan)
    raise RuntimeError("Semua server Overpass gagal. Coba lagi beberapa menit lagi.")


def main():
    print("Mengambil permukiman OSM di dalam batas provinsi...")
    elemen = jalankan(kueri_area())
    cara = "area provinsi"
    if not elemen:
        print("Area provinsi tidak ditemukan, memakai kotak bbox (nanti dipotong di PostGIS).")
        elemen = jalankan(kueri_bbox())
        cara = "bbox"

    (DATA_RAW / "osm" / "permukiman_mentah.json").write_text(json.dumps(elemen), encoding="utf-8")

    fitur = [{
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [e["lon"], e["lat"]]},
        "properties": {
            "osm_id": e["id"],
            "nama": e.get("tags", {}).get("name"),
            "jenis": e.get("tags", {}).get("place"),
        },
    } for e in elemen if "lat" in e]

    keluaran = DATA_OLAH / "permukiman_kalbar.geojson"
    keluaran.write_text(json.dumps({"type": "FeatureCollection", "features": fitur}), encoding="utf-8")
    catat_log("OpenStreetMap (Overpass)", f"node place={JENIS}, filter {cara}", len(fitur))

    jumlah = {}
    for f in fitur:
        jumlah[f["properties"]["jenis"]] = jumlah.get(f["properties"]["jenis"], 0) + 1
    print(f"Selesai: {len(fitur)} titik permukiman -> {keluaran}")
    print(jumlah)


if __name__ == "__main__":
    main()
