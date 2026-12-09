-- =====================================================================
--  Skema basis data PostGIS - Proyek Akhir SK3104 Jalur B (Karhutla)   [ORANG 3]
--  Aturan brief R4: SRID 4326, indeks GiST, waktu disimpan UTC (timestamptz), tampil WIB.
--  Aman dijalankan berulang (IF NOT EXISTS). Dijalankan otomatis oleh 07_impor_postgis.py
-- =====================================================================
CREATE EXTENSION IF NOT EXISTS postgis;

-- ---------- Batas wilayah & permukiman (data nyata: GADM, OSM) ----------
CREATE TABLE IF NOT EXISTS kabupaten (
    kode_kab  text PRIMARY KEY,
    nama_kab  text NOT NULL,
    jenis     text,
    geom      geometry(MultiPolygon, 4326) NOT NULL
);
CREATE INDEX IF NOT EXISTS kabupaten_geom_gix ON kabupaten USING gist (geom);

CREATE TABLE IF NOT EXISTS desa (
    kode_desa text PRIMARY KEY,
    nama_desa text,
    nama_kec  text,
    kode_kab  text,
    nama_kab  text,
    geom      geometry(MultiPolygon, 4326) NOT NULL
);
CREATE INDEX IF NOT EXISTS desa_geom_gix ON desa USING gist (geom);

CREATE TABLE IF NOT EXISTS permukiman (
    osm_id bigint PRIMARY KEY,
    nama   text,
    jenis  text,
    geom   geometry(Point, 4326) NOT NULL
);
CREATE INDEX IF NOT EXISTS permukiman_geom_gix ON permukiman USING gist (geom);
-- indeks geography: dipakai ST_DWithin(..., meter)
CREATE INDEX IF NOT EXISTS permukiman_geog_gix ON permukiman USING gist ((geom::geography));

-- ---------- Hotspot NASA FIRMS (data nyata: arsip + terbaru dari API) ----------
CREATE TABLE IF NOT EXISTS hotspot (
    id          bigserial PRIMARY KEY,
    waktu_utc   timestamptz NOT NULL,
    latitude    double precision NOT NULL,
    longitude   double precision NOT NULL,
    confidence  text,            -- l / n / h
    frp         real,            -- fire radiative power (MW)
    sumber      text,            -- SP / NRT / API_NRT
    kode_kab    text,            -- diisi lewat ST_Intersects dengan tabel kabupaten
    geom        geometry(Point, 4326) NOT NULL,
    UNIQUE (latitude, longitude, waktu_utc)   -- anti-duplikat
);
CREATE INDEX IF NOT EXISTS hotspot_geom_gix  ON hotspot USING gist (geom);
CREATE INDEX IF NOT EXISTS hotspot_geog_gix  ON hotspot USING gist ((geom::geography));
CREATE INDEX IF NOT EXISTS hotspot_waktu_idx ON hotspot (waktu_utc);

-- ---------- Luaran model (dari Orang 1: data/olah/hasil_model/prediksi_terbaru.csv) ----------
CREATE TABLE IF NOT EXISTS prediksi (
    kode_kab       text NOT NULL,
    tanggal_data   date NOT NULL,
    berlaku_mulai  date,
    berlaku_sampai date,
    prob_lonjakan  real,
    level          text,          -- RENDAH / SEDANG / TINGGI
    model          text DEFAULT 'RandomForest',
    dibuat_utc     timestamptz DEFAULT now(),
    PRIMARY KEY (kode_kab, tanggal_data)
);

-- ---------- Cache prakiraan cuaca (Open API: Open-Meteo) ----------
CREATE TABLE IF NOT EXISTS cuaca_prakiraan (
    kode_kab     text NOT NULL,
    tanggal      date NOT NULL,
    hujan_mm     real,
    suhu_maks    real,
    rh_min       real,
    diambil_utc  timestamptz DEFAULT now(),
    PRIMARY KEY (kode_kab, tanggal)
);

-- ---------- Node sensor SIMULASI (Wokwi -> MQTT -> Node-RED; Orang 2) ----------
CREATE TABLE IF NOT EXISTS node_sensor (
    node_id text PRIMARY KEY,
    nama    text,
    label   text DEFAULT 'SIMULASI',
    geom    geometry(Point, 4326)
);
CREATE INDEX IF NOT EXISTS node_sensor_geom_gix ON node_sensor USING gist (geom);
-- Lokasi node rekaan di lahan gambut Kubu Raya (SIMULASI, bukan lokasi alat sungguhan)
INSERT INTO node_sensor (node_id, nama, geom)
VALUES ('NODE-GAMBUT-01', 'Node gambut Kubu Raya (SIMULASI)', ST_SetSRID(ST_MakePoint(109.40, -0.20), 4326))
ON CONFLICT (node_id) DO NOTHING;

CREATE TABLE IF NOT EXISTS pesan_node (
    id                text PRIMARY KEY,     -- ID unik dari node -> duplikat otomatis ditolak (idempoten)
    node_id           text,
    seq               bigint,
    jenis             text CHECK (jenis IN ('data', 'alarm')),
    waktu_node_utc    timestamptz,          -- waktu pembacaan di node (bisa kosong bila NTP belum sinkron)
    diterima_utc      timestamptz DEFAULT now(),
    suhu              real,
    kelembapan_gambut real,
    status            text,
    status_sebelumnya text,
    label             text,
    payload           jsonb
);
CREATE INDEX IF NOT EXISTS pesan_node_diterima_idx ON pesan_node (diterima_utc);

-- ---------- Kesegaran tiap sumber data (untuk "data terakhir" di dashboard) ----------
CREATE TABLE IF NOT EXISTS status_sumber (
    sumber                 text PRIMARY KEY,
    terakhir_berhasil_utc  timestamptz,
    terakhir_dicoba_utc    timestamptz,
    jumlah_baris           integer,
    pesan                  text
);
