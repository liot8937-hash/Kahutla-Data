// =====================================================================
//  SIMULASI node sensor karhutla - offline-first + MQTT QoS 1 (Wokwi)
//  Proyek Akhir SK3104 - Jalur B (Karhutla)
//
//  Fitur (sesuai brief R3 & R5):
//   - Baca suhu (DHT22) + kelembapan gambut (potensiometer)  -> SIMULASI
//   - Evaluasi & alarm LOKAL (LED + buzzer), tidak bergantung internet
//   - Setiap pembacaan diberi ID unik + waktu UTC (NTP) lalu ditulis ke BUFFER
//   - Antrean keluar berprioritas: ALARM -> data TERBARU -> RIWAYAT (terlama dulu)
//   - Kirim lewat MQTT QoS 1; pesan dihapus dari buffer HANYA setelah PUBACK
//   - Sambung ulang dengan backoff bertahap 1, 2, 4, ... maks 60 detik
//   - Buffer penuh: buang telemetri TERLAMA, alarm yang belum terkirim tidak dibuang
//   - Duty cycle: sampling tiap PERIODE_MS (asumsi aktif AKTIF_MS, untuk Lampiran B3)
//   - Tombol "PUTUS LINK" (GPIO13) untuk demo uji gangguan
//
//  Penerima (Node-RED / Python / PostgreSQL) WAJIB membuang duplikat berdasarkan
//  field "id" (idempoten), karena QoS 1 = "minimal sekali", bisa terkirim dua kali.
// =====================================================================
#include <WiFi.h>
#include <MQTT.h>      // library "MQTT" by Joel Gaehwiler -> mendukung publish QoS 1
#include <time.h>
#include "DHTesp.h"

// ---------- Topik (ganti "kelompok10" bila perlu) ----------
const char* TOPIK_DATA  = "karhutla/kelompok10/data";
const char* TOPIK_ALARM = "karhutla/kelompok10/alarm";

const char* NODE_ID     = "NODE-GAMBUT-01";
const char* WIFI_SSID   = "Wokwi-GUEST";
const char* WIFI_PASS   = "";
const char* MQTT_BROKER = "broker.hivemq.com";
const int   MQTT_PORT   = 1883;

// ---------- Pin ----------
const int PIN_DHT    = 15;
const int PIN_POT    = 34;
const int LED_MERAH  = 2;
const int LED_HIJAU  = 4;
const int PIN_BUZZER = 18;
const int PIN_TOMBOL = 13;   // pushbutton ke GND (INPUT_PULLUP)

// ---------- Ambang ----------
const float BATAS_SUHU   = 35.0;
const int   BATAS_KERING = 30;

// ---------- Duty cycle (SIMULASI) ----------
// Node "bangun" tiap PERIODE_MS untuk membaca sensor. AKTIF_MS adalah asumsi lama
// aktif per siklus untuk perhitungan power budget (D = AKTIF_MS / PERIODE_MS).
const unsigned long PERIODE_MS = 5000;
const unsigned long AKTIF_MS   = 500;    // D = 10 %

// ---------- Backoff sambung ulang ----------
const unsigned long BACKOFF_AWAL_MS = 1000;
const unsigned long BACKOFF_MAKS_MS = 60000;

// ---------- Buffer lokal ----------
const int BUF_N   = 200;   // jumlah slot (alarm + telemetri berbagi satu buffer)
const int MSG_LEN = 300;   // ukuran maksimum satu pesan (byte)

struct Slot {
  bool terisi;
  bool alarm;
  unsigned long seq;
  char pesan[MSG_LEN];
};
Slot buf[BUF_N];

DHTesp dht;
WiFiClient wifiClient;
MQTTClient mqtt(512);      // buffer paket MQTT 512 byte (pesan kita < 300 byte)

unsigned long nomorUrut        = 0;
unsigned long jumlahDibuang    = 0;
unsigned long awalSiklus       = 0;
unsigned long tundaBackoff     = BACKOFF_AWAL_MS;
unsigned long waktuCobaBerikut = 0;
bool linkDiputus      = false;   // diatur oleh tombol
bool kirimTerbaruDulu = false;   // true sesaat setelah tersambung (ulang)
bool ntpDimulai       = false;
String statusTerakhir = "NORMAL";

// =====================================================================
//  BUFFER
// =====================================================================
int hitungBuffer(bool alarm) {
  int n = 0;
  for (int i = 0; i < BUF_N; i++)
    if (buf[i].terisi && buf[i].alarm == alarm) n++;
  return n;
}

bool simpanKeBuffer(bool alarm, unsigned long seq, const char* pesan) {
  int idx = -1;
  for (int i = 0; i < BUF_N; i++) {
    if (!buf[i].terisi) { idx = i; break; }
  }

  if (idx < 0) {
    // Buffer penuh: buang TELEMETRI TERLAMA. Alarm tidak pernah dibuang.
    unsigned long seqMin = 0;
    for (int i = 0; i < BUF_N; i++) {
      if (!buf[i].alarm && (idx < 0 || buf[i].seq < seqMin)) {
        idx = i;
        seqMin = buf[i].seq;
      }
    }
    if (idx < 0) {
      // Semua slot berisi alarm yang belum terkirim (sangat jarang, karena alarm
      // hanya dibuat saat status BERUBAH). Alarm lama tetap disimpan.
      Serial.println("[BUFFER] PENUH oleh alarm! Alarm lama dipertahankan, alarm lokal tetap aktif.");
      return false;
    }
    jumlahDibuang++;
    Serial.printf("[BUFFER] penuh -> telemetri lama seq %lu dibuang\n", buf[idx].seq);
  }

  buf[idx].terisi = true;
  buf[idx].alarm  = alarm;
  buf[idx].seq    = seq;
  strncpy(buf[idx].pesan, pesan, MSG_LEN - 1);
  buf[idx].pesan[MSG_LEN - 1] = '\0';
  return true;
}

// Urutan prioritas: 1) alarm terlama, 2) data terbaru (sekali setelah tersambung),
// 3) riwayat dari yang terlama.
int pilihBerikutnya() {
  int idx = -1;
  unsigned long terbaik = 0;

  for (int i = 0; i < BUF_N; i++) {
    if (buf[i].terisi && buf[i].alarm && (idx < 0 || buf[i].seq < terbaik)) {
      idx = i;
      terbaik = buf[i].seq;
    }
  }
  if (idx >= 0) return idx;

  for (int i = 0; i < BUF_N; i++) {
    if (!buf[i].terisi || buf[i].alarm) continue;
    bool lebihBaik = kirimTerbaruDulu ? (buf[i].seq > terbaik) : (buf[i].seq < terbaik);
    if (idx < 0 || lebihBaik) {
      idx = i;
      terbaik = buf[i].seq;
    }
  }
  return idx;
}

// Kirim maksimal 5 pesan per putaran loop supaya tombol & alarm tetap responsif.
void kirimAntrean() {
  for (int n = 0; n < 5 && mqtt.connected(); n++) {
    int i = pilihBerikutnya();
    if (i < 0) return;   // antrean kosong

    const char* topik = buf[i].alarm ? TOPIK_ALARM : TOPIK_DATA;
    // QoS 1: publish() baru mengembalikan true setelah menerima PUBACK dari broker
    if (mqtt.publish(topik, buf[i].pesan, false, 1)) {
      Serial.printf("[ACK] %-5s seq %lu terkirim -> dihapus dari buffer\n",
                    buf[i].alarm ? "ALARM" : "data", buf[i].seq);
      if (!buf[i].alarm) kirimTerbaruDulu = false;
      buf[i].terisi = false;
    } else {
      Serial.printf("[GAGAL] seq %lu tanpa ACK (err %d) -> tetap di buffer\n",
                    buf[i].seq, mqtt.lastError());
      mqtt.disconnect();  // paksa sambung ulang lewat jalur backoff
      return;
    }
  }
}

// =====================================================================
//  KONEKSI (WiFi, NTP, MQTT dengan backoff)
// =====================================================================
void kelolaKoneksi() {
  if (WiFi.status() != WL_CONNECTED) return;

  if (!ntpDimulai) {
    configTime(0, 0, "pool.ntp.org", "time.google.com");  // waktu UTC
    ntpDimulai = true;
    Serial.println("[NTP] sinkronisasi waktu dimulai");
  }

  if (linkDiputus || mqtt.connected()) return;
  if ((long)(millis() - waktuCobaBerikut) < 0) return;   // belum waktunya mencoba

  String clientId = String(NODE_ID) + "-" + String(random(0xffff), HEX);
  Serial.print("[MQTT] menyambung ke broker... ");
  if (mqtt.connect(clientId.c_str())) {
    Serial.println("BERHASIL");
    tundaBackoff = BACKOFF_AWAL_MS;
    kirimTerbaruDulu = true;
    Serial.printf("[MQTT] antrean menunggu: %d alarm, %d data\n",
                  hitungBuffer(true), hitungBuffer(false));
  } else {
    Serial.printf("GAGAL (err %d), coba lagi dalam %lu detik\n",
                  mqtt.lastError(), tundaBackoff / 1000);
    waktuCobaBerikut = millis() + tundaBackoff;
    tundaBackoff = min(tundaBackoff * 2, BACKOFF_MAKS_MS);
  }
}

// =====================================================================
//  TOMBOL UJI GANGGUAN
// =====================================================================
void cekTombol() {
  static int keadaanLama = HIGH;
  static unsigned long waktuUbah = 0;
  int keadaan = digitalRead(PIN_TOMBOL);

  if (keadaan != keadaanLama && millis() - waktuUbah > 50) {
    waktuUbah = millis();
    keadaanLama = keadaan;
    if (keadaan == LOW) {   // tombol ditekan
      linkDiputus = !linkDiputus;
      if (linkDiputus) {
        mqtt.disconnect();
        Serial.println("\n>>> [UJI] LINK DIPUTUS lewat tombol <<<\n");
      } else {
        tundaBackoff = BACKOFF_AWAL_MS;
        waktuCobaBerikut = 0;
        Serial.println("\n>>> [UJI] LINK DIPULIHKAN lewat tombol <<<\n");
      }
    }
  }
}

// =====================================================================
//  PENGUKURAN
// =====================================================================
void tulisWaktuUTC(char* out, size_t n) {
  time_t sekarang = time(nullptr);
  if (sekarang < 1700000000) {   // NTP belum sinkron
    snprintf(out, n, "null");
    return;
  }
  struct tm t;
  gmtime_r(&sekarang, &t);
  strftime(out, n, "\"%Y-%m-%dT%H:%M:%SZ\"", &t);
}

const char* teksLink() {
  if (linkDiputus) return "DIPUTUS";
  return mqtt.connected() ? "ONLINE" : "OFFLINE";
}

void bangunDanUkur() {
  // 1. Baca sensor
  TempAndHumidity d = dht.getTempAndHumidity();
  int gambut = map(analogRead(PIN_POT), 0, 4095, 0, 100);
  bool sensorOk = !isnan(d.temperature);

  // 2. Evaluasi LOKAL
  String status;
  if (!sensorOk) {
    status = "SENSOR_ERROR";
  } else {
    bool panas  = d.temperature > BATAS_SUHU;
    bool kering = gambut < BATAS_KERING;
    status = (panas && kering) ? "BAHAYA" : (panas || kering) ? "WASPADA" : "NORMAL";
  }

  // 3. Alarm lokal (tidak bergantung internet)
  bool normal = (status == "NORMAL");
  digitalWrite(LED_HIJAU, normal);
  digitalWrite(LED_MERAH, !normal);
  if (status == "BAHAYA") tone(PIN_BUZZER, 1000); else noTone(PIN_BUZZER);

  // 4. Susun pesan telemetri (ID unik + waktu)
  nomorUrut++;
  char waktu[32];
  tulisWaktuUTC(waktu, sizeof(waktu));
  char suhuStr[12];
  if (sensorOk) snprintf(suhuStr, sizeof(suhuStr), "%.1f", d.temperature);
  else          snprintf(suhuStr, sizeof(suhuStr), "null");

  char pesan[MSG_LEN];
  snprintf(pesan, sizeof(pesan),
    "{\"id\":\"%s-%lu\",\"node\":\"%s\",\"seq\":%lu,\"waktu_utc\":%s,\"waktu_ms\":%lu,"
    "\"suhu\":%s,\"kelembapan_gambut\":%d,\"status\":\"%s\",\"label\":\"SIMULASI\"}",
    NODE_ID, nomorUrut, NODE_ID, nomorUrut, waktu, millis(),
    suhuStr, gambut, status.c_str());
  simpanKeBuffer(false, nomorUrut, pesan);

  // 5. Alarm dibuat hanya saat status BERUBAH (termasuk kembali NORMAL)
  if (status != statusTerakhir) {
    char alarm[MSG_LEN];
    snprintf(alarm, sizeof(alarm),
      "{\"id\":\"%s-%lu-ALARM\",\"node\":\"%s\",\"seq\":%lu,\"waktu_utc\":%s,\"waktu_ms\":%lu,"
      "\"status\":\"%s\",\"status_sebelumnya\":\"%s\",\"suhu\":%s,\"kelembapan_gambut\":%d,"
      "\"label\":\"SIMULASI\"}",
      NODE_ID, nomorUrut, NODE_ID, nomorUrut, waktu, millis(),
      status.c_str(), statusTerakhir.c_str(), suhuStr, gambut);
    simpanKeBuffer(true, nomorUrut, alarm);
    Serial.printf("[ALARM] status %s -> %s (masuk antrean prioritas)\n",
                  statusTerakhir.c_str(), status.c_str());
    statusTerakhir = status;
  }

  Serial.printf("[UKUR] #%lu suhu=%s gambut=%d%% status=%s | link=%s | buffer: %d alarm, %d data | dibuang=%lu\n",
                nomorUrut, suhuStr, gambut, status.c_str(), teksLink(),
                hitungBuffer(true), hitungBuffer(false), jumlahDibuang);
}

// =====================================================================
void setup() {
  Serial.begin(115200);
  dht.setup(PIN_DHT, DHTesp::DHT22);
  pinMode(LED_MERAH, OUTPUT);
  pinMode(LED_HIJAU, OUTPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  pinMode(PIN_TOMBOL, INPUT_PULLUP);
  memset(buf, 0, sizeof(buf));

  Serial.println("=== SIMULASI node sensor karhutla (offline-first, MQTT QoS 1) ===");
  Serial.printf("Duty cycle: aktif %lu ms tiap %lu ms (D = %.0f%%)\n",
                AKTIF_MS, PERIODE_MS, 100.0 * AKTIF_MS / PERIODE_MS);
  Serial.printf("Buffer: %d slot x %d byte\n", BUF_N, MSG_LEN);
  Serial.println("Tekan tombol PUTUS LINK untuk uji gangguan.\n");

  WiFi.begin(WIFI_SSID, WIFI_PASS, 6);   // tidak ditunggu: alarm lokal langsung jalan
  mqtt.begin(MQTT_BROKER, MQTT_PORT, wifiClient);
  mqtt.setOptions(10, true, 2000);       // keepAlive 10 s, clean session, timeout 2 s
}

void loop() {
  cekTombol();
  kelolaKoneksi();

  if (mqtt.connected()) {
    mqtt.loop();
    kirimAntrean();
  }

  // Duty cycle: bangun dan ukur tiap PERIODE_MS
  if (millis() - awalSiklus >= PERIODE_MS) {
    awalSiklus = millis();
    bangunDanUkur();
  }

  delay(10);
}
