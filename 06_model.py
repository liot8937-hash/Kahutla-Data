"""
06 - Model prediksi lonjakan hotspot 7 hari ke depan per kabupaten (R2).   [ORANG 1]

Butuh hasil skrip 03 dan 05:
  data/olah/hotspot_harian_kabupaten.csv
  data/olah/cuaca_harian_kabupaten.csv

Yang dikerjakan skrip ini:
  1. Fitur lag & rolling (hanya memakai informasi sampai hari t, tidak mengintip masa depan)
  2. Label: lonjakan = jumlah hotspot hari t+1..t+7 > ambang kabupaten (ambang dihitung dari DATA LATIH saja)
  3. Split kronologis dengan jeda 7 hari: LATIH | jeda | VALIDASI | jeda | UJI
  4. Baseline persistensi + Random Forest (bobot kelas) + Regresi Logistik (pembanding)
     Imputer & scaler ada di dalam Pipeline -> hanya dilatih pada data latih
  5. Tabel ambang 0,5 / 0,3 / 0,1 (Lampiran B1): TP FP FN TN, precision, recall, F1, biaya
  6. Ambang dipilih dari biaya terkecil di VALIDASI, lalu dilaporkan jujur di UJI
  7. Prediksi terbaru per kabupaten -> dipakai dashboard (Orang 3)

Hasil: data/olah/hasil_model/  (tabel_B1_*.csv, pentingnya_fitur.csv, ringkasan.txt,
       prediksi_terbaru.csv, model_rf.joblib)
"""
import json

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import confusion_matrix
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from config import DATA_OLAH

SEED = 42
HORIZON = 7

# ---------- KEPUTUSAN KELOMPOK (tulis alasannya di Bab 1 & 3) ----------
PERSENTIL_LONJAKAN = 0.90  # lonjakan = jumlah hotspot 7 hari ke depan > persentil ke-90 kabupaten itu
MIN_HOTSPOT = 5            # ...dan minimal lebih dari 5 hotspot (supaya kabupaten sepi tidak "lonjakan" karena 1 titik)
BIAYA_FP = 1               # 1 alarm palsu = patroli sia-sia (biaya relatif 1)
BIAYA_FN = 5               # 1 lonjakan terlewat = api membesar tanpa patroli (dianggap 5x lebih mahal)
AMBANG_DICOBA = [0.5, 0.3, 0.1]

LATIH_AKHIR = pd.Timestamp("2022-12-31")
VALIDASI_MULAI = LATIH_AKHIR + pd.Timedelta(days=HORIZON + 1)    # 2023-01-08 (jeda 7 hari)
VALIDASI_AKHIR = pd.Timestamp("2023-12-31")
UJI_MULAI = VALIDASI_AKHIR + pd.Timedelta(days=HORIZON + 1)      # 2024-01-08 (jeda 7 hari)
# ------------------------------------------------------------------------

FOLDER_HASIL = DATA_OLAH / "hasil_model"
FOLDER_HASIL.mkdir(parents=True, exist_ok=True)


def muat_data() -> pd.DataFrame:
    hs = pd.read_csv(DATA_OLAH / "hotspot_harian_kabupaten.csv", parse_dates=["tanggal_wib"])
    hs = hs.rename(columns={"tanggal_wib": "tanggal"})
    cuaca = pd.read_csv(DATA_OLAH / "cuaca_harian_kabupaten.csv", parse_dates=["tanggal"])
    cuaca = cuaca.drop(columns=["nama_kab"], errors="ignore")
    df = hs.merge(cuaca, on=["kode_kab", "tanggal"], how="left")
    return df.sort_values(["kode_kab", "tanggal"]).reset_index(drop=True)


def buat_fitur(df: pd.DataFrame) -> pd.DataFrame:
    g = df.groupby("kode_kab", group_keys=False)
    hs = "jumlah_hotspot"
    df["hs_hari_ini"] = df[hs]
    for n in (3, 7, 30):
        df[f"hs_{n}hari"] = g[hs].transform(lambda s, n=n: s.rolling(n, min_periods=n).sum())
    df["hs_7hari_sebelumnya"] = g["hs_7hari"].shift(HORIZON)
    df["tren_hs_7hari"] = df["hs_7hari"] - df["hs_7hari_sebelumnya"]

    df["hujan_7hari"] = g["precipitation_sum"].transform(lambda s: s.rolling(7, min_periods=7).sum())
    df["hujan_30hari"] = g["precipitation_sum"].transform(lambda s: s.rolling(30, min_periods=30).sum())

    def hari_tanpa_hujan(s: pd.Series) -> pd.Series:
        kering = (s < 1.0).astype(int)            # < 1 mm dianggap tidak hujan
        kering[s.isna()] = 0
        blok = (kering == 0).cumsum()
        hasil = kering.groupby(blok).cumsum().astype(float)
        hasil[s.isna()] = np.nan
        return hasil

    df["hari_tanpa_hujan"] = g["precipitation_sum"].transform(hari_tanpa_hujan)
    df["suhu_maks"] = df["temperature_2m_max"]
    df["suhu_maks_rata7"] = g["temperature_2m_max"].transform(lambda s: s.rolling(7, min_periods=7).mean())
    if "relative_humidity_2m_min" in df:
        df["rh_min_rata7"] = g["relative_humidity_2m_min"].transform(lambda s: s.rolling(7, min_periods=7).mean())
    if "wind_speed_10m_max" in df:
        df["angin_maks_rata7"] = g["wind_speed_10m_max"].transform(lambda s: s.rolling(7, min_periods=7).mean())
    if "et0_fao_evapotranspiration" in df:
        df["penguapan_7hari"] = g["et0_fao_evapotranspiration"].transform(lambda s: s.rolling(7, min_periods=7).sum())
    if "soil_moisture_0_to_7cm_mean" in df:
        df["tanah_rata7"] = g["soil_moisture_0_to_7cm_mean"].transform(lambda s: s.rolling(7, min_periods=7).mean())

    bulan = df["tanggal"].dt.month
    df["bulan_sin"] = np.sin(2 * np.pi * bulan / 12)
    df["bulan_cos"] = np.cos(2 * np.pi * bulan / 12)

    # Target mentah: jumlah hotspot hari t+1 .. t+7 (HANYA untuk label, tidak pernah jadi fitur)
    df["maju_7hari"] = g[hs].transform(
        lambda s: s[::-1].rolling(HORIZON, min_periods=HORIZON).sum()[::-1].shift(-1))
    return df


def daftar_fitur(df: pd.DataFrame) -> list:
    dasar = ["hs_hari_ini", "hs_3hari", "hs_7hari", "hs_30hari", "tren_hs_7hari",
             "hujan_7hari", "hujan_30hari", "hari_tanpa_hujan", "suhu_maks", "suhu_maks_rata7",
             "rh_min_rata7", "angin_maks_rata7", "penguapan_7hari", "tanah_rata7",
             "bulan_sin", "bulan_cos"]
    return [f for f in dasar if f in df.columns] + [c for c in df.columns if c.startswith("kab_")]


def tabel_ambang(y_benar, prob, prediksi_baseline) -> pd.DataFrame:
    baris = []
    kandidat = [(f"{a:.1f}".replace(".", ","), (prob >= a).astype(int)) for a in AMBANG_DICOBA]
    kandidat.append(("Baseline", prediksi_baseline.astype(int)))
    for nama, pred in kandidat:
        tn, fp, fn, tp = confusion_matrix(y_benar, pred, labels=[0, 1]).ravel()
        presisi = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        f1 = 2 * tp / (2 * tp + fp + fn) if tp + fp + fn else 0.0
        baris.append({"Ambang": nama, "TP": tp, "FP": fp, "FN": fn, "TN": tn,
                      "Precision": round(presisi, 3), "Recall": round(recall, 3), "F1": round(f1, 3),
                      "Biaya total": fp * BIAYA_FP + fn * BIAYA_FN})
    return pd.DataFrame(baris)


def main():
    df = buat_fitur(muat_data())
    kab_dummies = pd.get_dummies(df["kode_kab"], prefix="kab", dtype=float)
    df = pd.concat([df, kab_dummies], axis=1)
    fitur = daftar_fitur(df)

    # ----- Ambang lonjakan per kabupaten: dari DATA LATIH saja -----
    latih_mentah = df[(df["tanggal"] <= LATIH_AKHIR) & df["maju_7hari"].notna()]
    ambang_kab = latih_mentah.groupby("kode_kab")["maju_7hari"].quantile(PERSENTIL_LONJAKAN)
    ambang_kab = ambang_kab.clip(lower=MIN_HOTSPOT)
    df["ambang_kab"] = df["kode_kab"].map(ambang_kab)
    df["y"] = (df["maju_7hari"] > df["ambang_kab"]).astype(float)
    df.loc[df["maju_7hari"].isna(), "y"] = np.nan

    # Baseline persistensi: "kalau 7 hari terakhir sudah melewati ambang, 7 hari ke depan juga"
    df["baseline"] = (df["hs_7hari"] > df["ambang_kab"]).astype(int)

    berlabel = df.dropna(subset=["y", "hs_30hari", "hujan_30hari"])
    latih = berlabel[berlabel["tanggal"] <= LATIH_AKHIR]
    val = berlabel[(berlabel["tanggal"] >= VALIDASI_MULAI) & (berlabel["tanggal"] <= VALIDASI_AKHIR)]
    uji = berlabel[berlabel["tanggal"] >= UJI_MULAI]
    for nama, bagian in (("LATIH", latih), ("VALIDASI", val), ("UJI", uji)):
        if bagian.empty:
            raise SystemExit(f"Bagian {nama} kosong. Periksa rentang tanggal data.")
        print(f"{nama:9s}: {bagian['tanggal'].min().date()} s.d. {bagian['tanggal'].max().date()} | "
              f"{len(bagian):6d} baris | lonjakan {bagian['y'].mean() * 100:5.1f}%")

    model_rf = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("rf", RandomForestClassifier(n_estimators=300, min_samples_leaf=5, class_weight="balanced",
                                      random_state=SEED, n_jobs=-1)),
    ])
    model_lr = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("scaler", StandardScaler()),
        ("lr", LogisticRegression(class_weight="balanced", max_iter=2000, random_state=SEED)),
    ])
    model_rf.fit(latih[fitur], latih["y"].astype(int))
    model_lr.fit(latih[fitur], latih["y"].astype(int))

    ringkasan = []

    def lapor(nama_bagian, bagian):
        prob_rf = model_rf.predict_proba(bagian[fitur])[:, 1]
        prob_lr = model_lr.predict_proba(bagian[fitur])[:, 1]
        y = bagian["y"].astype(int)
        t_rf = tabel_ambang(y, prob_rf, bagian["baseline"])
        t_lr = tabel_ambang(y, prob_lr, bagian["baseline"])
        t_rf.to_csv(FOLDER_HASIL / f"tabel_B1_{nama_bagian.lower()}_random_forest.csv", index=False)
        t_lr.to_csv(FOLDER_HASIL / f"tabel_B1_{nama_bagian.lower()}_regresi_logistik.csv", index=False)
        teks = (f"\n===== {nama_bagian}: Random Forest (baris terakhir = baseline persistensi) =====\n"
                f"{t_rf.to_string(index=False)}\n"
                f"----- {nama_bagian}: Regresi Logistik (pembanding) -----\n{t_lr.to_string(index=False)}\n"
                f"Jebakan akurasi: model yang SELALU menebak 'tidak ada lonjakan' sudah "
                f"{(1 - y.mean()) * 100:.1f}% akurat, padahal tidak pernah menangkap satu lonjakan pun.")
        print(teks)
        ringkasan.append(teks)
        return t_rf

    t_val = lapor("VALIDASI", val)
    kandidat = t_val[t_val["Ambang"] != "Baseline"]
    terpilih_teks = kandidat.loc[kandidat["Biaya total"].idxmin(), "Ambang"]
    ambang_terpilih = float(terpilih_teks.replace(",", "."))
    teks = (f"\nAmbang terpilih (biaya terkecil di VALIDASI, cFP={BIAYA_FP}, cFN={BIAYA_FN}): {terpilih_teks}")
    print(teks)
    ringkasan.append(teks)
    lapor("UJI", uji)

    penting = pd.Series(model_rf.named_steps["rf"].feature_importances_, index=fitur)
    penting = penting[~penting.index.str.startswith("kab_")].sort_values(ascending=False)
    penting.rename("pentingnya").to_csv(FOLDER_HASIL / "pentingnya_fitur.csv")
    teks = "\n10 fitur terpenting Random Forest:\n" + penting.head(10).round(4).to_string()
    print(teks)
    ringkasan.append(teks)

    # ----- Model operasional: dilatih ulang dengan semua data berlabel (latih+validasi+uji) -----
    model_final = Pipeline([
        ("imputer", SimpleImputer(strategy="median")),
        ("rf", RandomForestClassifier(n_estimators=300, min_samples_leaf=5, class_weight="balanced",
                                      random_state=SEED, n_jobs=-1)),
    ])
    model_final.fit(berlabel[fitur], berlabel["y"].astype(int))
    joblib.dump({"model": model_final, "fitur": fitur, "ambang": ambang_terpilih,
                 "ambang_kab": ambang_kab.to_dict()}, FOLDER_HASIL / "model_rf.joblib")

    # ----- Prediksi terbaru: hari terakhir yang data cuacanya sudah lengkap -----
    siap = df.dropna(subset=["hujan_30hari", "hs_30hari", "suhu_maks"])
    terakhir = siap.sort_values("tanggal").groupby("kode_kab").tail(1).copy()
    terakhir["prob_lonjakan"] = model_final.predict_proba(terakhir[fitur])[:, 1].round(3)
    batas_tinggi = ambang_terpilih + (1 - ambang_terpilih) / 2
    terakhir["level"] = np.select(
        [terakhir["prob_lonjakan"] >= batas_tinggi, terakhir["prob_lonjakan"] >= ambang_terpilih],
        ["TINGGI", "SEDANG"], default="RENDAH")
    terakhir["tanggal_data"] = terakhir["tanggal"].dt.date
    terakhir["berlaku_mulai"] = (terakhir["tanggal"] + pd.Timedelta(days=1)).dt.date
    terakhir["berlaku_sampai"] = (terakhir["tanggal"] + pd.Timedelta(days=HORIZON)).dt.date
    kolom = ["kode_kab", "nama_kab", "tanggal_data", "berlaku_mulai", "berlaku_sampai",
             "prob_lonjakan", "level", "ambang_kab", "hs_7hari", "hari_tanpa_hujan", "hujan_30hari"]
    prediksi = terakhir[kolom].sort_values("prob_lonjakan", ascending=False)
    prediksi.to_csv(FOLDER_HASIL / "prediksi_terbaru.csv", index=False)
    teks = (f"\nPrediksi terbaru (data s.d. {prediksi['tanggal_data'].max()}; cuaca ERA5 tertunda ~5 hari):\n"
            f"{prediksi[['nama_kab', 'prob_lonjakan', 'level', 'berlaku_sampai']].to_string(index=False)}")
    print(teks)
    ringkasan.append(teks)

    pengaturan = {"seed": SEED, "persentil_lonjakan": PERSENTIL_LONJAKAN, "min_hotspot": MIN_HOTSPOT,
                  "biaya_fp": BIAYA_FP, "biaya_fn": BIAYA_FN, "latih_akhir": str(LATIH_AKHIR.date()),
                  "validasi": f"{VALIDASI_MULAI.date()} s.d. {VALIDASI_AKHIR.date()}",
                  "uji_mulai": str(UJI_MULAI.date()), "ambang_terpilih": ambang_terpilih, "fitur": fitur}
    (FOLDER_HASIL / "ringkasan.txt").write_text(
        json.dumps(pengaturan, indent=2, ensure_ascii=False) + "\n" + "\n".join(ringkasan), encoding="utf-8")
    print(f"\nSemua hasil tersimpan di {FOLDER_HASIL}")


if __name__ == "__main__":
    main()
