-- =====================================================================
--  Tiga kueri PostGIS wajib (R4) - masing-masing menjawab satu keputusan.   [ORANG 3]
--  Jalankan di pgAdmin (Query Tool) pada database "karhutla".
--
--  WAKTU ACUAN: bawaannya now(). Bulan Desember musim hujan, hotspot di Kalbar bisa nol.
--  Untuk latihan/demo dengan data arsip, ganti now() menjadi misalnya
--  timestamptz '2023-09-20 12:00+07'  (tulis di laporan bahwa itu MODE PUTAR ULANG).
--
--  Untuk membuktikan indeks dipakai: taruh  EXPLAIN ANALYZE  di depan kueri,
--  lalu cari tulisan "Index Scan using ..._gix" di hasilnya (tangkap layar untuk Bab 5).
-- =====================================================================


-- KUERI 1 - ST_DWithin (geography, meter)
-- Keputusan: hotspot berkepercayaan TINGGI mana yang harus didatangi patroli DULUAN
--            karena berada dalam 3 km dari permukiman?
SELECT h.id,
       h.waktu_utc AT TIME ZONE 'Asia/Jakarta'            AS waktu_wib,
       k.nama_kab,
       h.frp,
       p.nama                                             AS permukiman_terdekat,
       p.jenis,
       round(ST_Distance(h.geom::geography, p.geom::geography)) AS jarak_meter
FROM hotspot h
JOIN LATERAL (
    SELECT p.nama, p.jenis, p.geom
    FROM permukiman p
    WHERE ST_DWithin(h.geom::geography, p.geom::geography, 3000)
    ORDER BY h.geom::geography <-> p.geom::geography
    LIMIT 1
) p ON true
LEFT JOIN kabupaten k ON k.kode_kab = h.kode_kab
WHERE h.confidence = 'h'
  AND h.waktu_utc >  now() - interval '48 hours'
  AND h.waktu_utc <= now()
ORDER BY jarak_meter;


-- KUERI 2 - ST_Intersects
-- Keputusan: kabupaten mana yang paling banyak hotspot 7 hari terakhir
--            -> ke mana sumber daya (regu, logistik) ditempatkan lebih dulu?
SELECT k.kode_kab,
       k.nama_kab,
       count(h.id)                                     AS hotspot_7hari,
       count(h.id) FILTER (WHERE h.confidence = 'h')   AS kepercayaan_tinggi
FROM kabupaten k
LEFT JOIN hotspot h
       ON ST_Intersects(k.geom, h.geom)
      AND h.waktu_utc >  now() - interval '7 days'
      AND h.waktu_utc <= now()
GROUP BY k.kode_kab, k.nama_kab
ORDER BY hotspot_7hari DESC;


-- KUERI 3 - ST_Buffer
-- Keputusan: desa mana yang perlu menerima PERINGATAN karena masuk zona waspada
--            (radius 5 km dari hotspot nominal/tinggi 48 jam terakhir)?
WITH zona AS (
    SELECT ST_Union(ST_Buffer(h.geom::geography, 5000)::geometry) AS geom
    FROM hotspot h
    WHERE h.confidence IN ('n', 'h')
      AND h.waktu_utc >  now() - interval '48 hours'
      AND h.waktu_utc <= now()
)
SELECT d.kode_desa, d.nama_desa, d.nama_kec, d.nama_kab
FROM desa d
JOIN zona z ON z.geom IS NOT NULL AND ST_Intersects(d.geom, z.geom)
ORDER BY d.nama_kab, d.nama_desa;


-- ---------------------------------------------------------------------
-- Bantuan uji gangguan R5 (Orang 2): bandingkan jumlah baris sebelum & sesudah putus link
-- Kalau "total_baris" = "id_unik", berarti TIDAK ADA duplikat.
SELECT jenis,
       count(*)           AS total_baris,
       count(DISTINCT id) AS id_unik,
       min(seq)           AS seq_pertama,
       max(seq)           AS seq_terakhir
FROM pesan_node
GROUP BY jenis;

-- Cek ada seq yang LOMPAT (data hilang). Hasil kosong = tidak ada yang hilang.
SELECT s AS seq_hilang
FROM generate_series((SELECT min(seq) FROM pesan_node WHERE jenis = 'data'),
                     (SELECT max(seq) FROM pesan_node WHERE jenis = 'data')) s
WHERE s NOT IN (SELECT seq FROM pesan_node WHERE jenis = 'data');
