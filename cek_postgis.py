"""
Diagnosis: kenapa PostgreSQL gagal memuat postgis-3.dll di Windows.
Jalankan:  python cek_postgis.py
"""
import ctypes
import glob
import os
import sys

VERSI = sys.argv[1] if len(sys.argv) > 1 else "16"
DASAR = rf"C:\Program Files\PostgreSQL\{VERSI}"
BIN, LIB = os.path.join(DASAR, "bin"), os.path.join(DASAR, "lib")

print(f"Folder PostgreSQL: {DASAR}  (ada: {os.path.isdir(DASAR)})\n")

print("1) Visual C++ Redistributable (dibutuhkan PostGIS):")
kurang_vc = []
for dll in ("vcruntime140.dll", "vcruntime140_1.dll", "msvcp140.dll"):
    ada = os.path.exists(os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", dll))
    print(f"   {dll:22s} {'ADA' if ada else 'TIDAK ADA  <-- perlu dipasang'}")
    if not ada:
        kurang_vc.append(dll)

os.add_dll_directory(BIN)
os.environ["PATH"] = BIN + os.pathsep + os.environ["PATH"]

print("\n2) Coba memuat postgis-3.dll:")
postgis = os.path.join(LIB, "postgis-3.dll")
print(f"   file ada: {os.path.exists(postgis)}")
try:
    ctypes.WinDLL(postgis)
    print("   BERHASIL dimuat -> DLL lengkap. Restart layanan PostgreSQL / laptop, lalu coba lagi.")
    gagal_postgis = False
except OSError as e:
    print(f"   GAGAL: {e}")
    gagal_postgis = True

print("\n3) DLL di folder bin yang GAGAL dimuat (calon penyebab):")
gagal = []
for path in sorted(glob.glob(os.path.join(BIN, "*.dll"))):
    try:
        ctypes.WinDLL(path)
    except OSError:
        gagal.append(os.path.basename(path))
print("   " + (", ".join(gagal) if gagal else "tidak ada, semua DLL bin bisa dimuat"))

print("\n4) File GEOS / PROJ / GDAL yang ada di bin:")
for pola in ("*geos*.dll", "*proj*.dll", "*gdal*.dll"):
    print(f"   {pola:12s}: {', '.join(os.path.basename(p) for p in glob.glob(os.path.join(BIN, pola))) or '-'}")

print("\n===== KESIMPULAN =====")
if kurang_vc:
    print("Pasang 'Microsoft Visual C++ Redistributable X64' (vc_redist.x64.exe dari situs Microsoft),")
    print("restart laptop, lalu jalankan lagi python 07_impor_postgis.py")
elif gagal_postgis and gagal:
    print("Ada DLL rusak/tidak cocok (lihat daftar no. 3). Kemungkinan sisa instalasi PostGIS 3.6 bercampur 3.5.")
    print("Copot SEMUA PostGIS lewat Control Panel -> Programs, lalu pasang ulang PostGIS 3.5 sebagai administrator.")
elif gagal_postgis:
    print("postgis-3.dll gagal walaupun DLL bin normal. Pasang ulang PostGIS 3.5 sebagai administrator,")
    print("lalu restart laptop.")
else:
    print("DLL lengkap. Restart layanan PostgreSQL (Services) atau restart laptop, lalu coba lagi.")
