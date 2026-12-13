// Wi-Fi の中継。Module LLM には Wi-Fi が無いので、この本体が TCP 接続を代わりに張り、
// 中身を UART で運ぶ。中身は解釈しない。やり取りの形は assistant/relay.py の先頭を参照。
//
// Wi-Fi の名前とパスワードは wifi_config.h に書く(wifi_config.example.h を写して作る)。
// このファイルが無ければ、中継なしでビルドされる。
#pragma once

#include <Arduino.h>

#if __has_include("wifi_config.h")
#include "wifi_config.h"
#include <WiFi.h>
#include <driver/adc.h>
#include <lwip/sockets.h>
#include <esp_wifi.h>
#include "mbedtls/base64.h"
#define RELAY_ENABLED 1
#else
#define RELAY_ENABLED 0
#endif

namespace relay {

static const uint32_t BASE_BAUD = 115200;
static uint32_t baud = BASE_BAUD;
static uint32_t lastHeard = 0;   // Module LLM から正しい JSON が最後に届いた時刻

#if RELAY_ENABLED

static const int SLOTS = 4;
struct Slot {
  int id = -1;
  WiFiClient client;
  uint32_t written = 0;  // Wi-Fi へ書き終えた累計
  uint32_t acked = 0;    // そのうち Module LLM へ報告済みの分
};
static Slot slots[SLOTS];

static uint32_t rawLeft = 0;     // これから届く生データの残り
static int rawSlot = -1;         // その行き先(-1 なら捨てる)
static uint32_t rawAt = 0;
static uint32_t nextStatus = 0;
static volatile int lastReason = 0;  // 直近に Wi-Fi が切れた理由(ESP32 の番号)
static uint8_t chunk[3000];
static unsigned char encoded[4100];

static void send(const String &to, const char *object, int id, const char *data, size_t len) {
  if (to.length() == 0) return;
  Serial2.printf("{\"request_id\":\"%d\",\"work_id\":\"%s\",\"action\":\"inference\",\"object\":\"%s\",\"data\":\"",
                 id, to.c_str(), object);
  Serial2.write((const uint8_t *)data, len);
  Serial2.print("\"}\n");
}

static void sendText(const String &to, const char *object, int id, const String &text) {
  send(to, object, id, text.c_str(), text.length());
}

static Slot *find(int id) {
  for (auto &s : slots) {
    if (s.id == id) return &s;
  }
  return nullptr;
}

// 相手が送り終えて接続を閉じたか。WiFiClient::connected() は、続きのデータが届く前でも
// false を返すことがあって当てにならないので、ソケットを直接のぞいて確かめる。
// 読み残しがある間は false(呼ぶ前に available() が 0 であることを確かめておく)
static bool ended(WiFiClient &client) {
  int fd = client.fd();
  if (fd < 0) return true;
  uint8_t b;
  int n = recv(fd, &b, 1, MSG_PEEK | MSG_DONTWAIT);
  if (n > 0) return false;                 // まだデータがある
  if (n == 0) return true;                 // 相手が閉じた
  return !(errno == EWOULDBLOCK || errno == EAGAIN);  // まだ開いている / エラーで切れた
}

static void ack(const String &to, Slot &s) {
  if (s.written != s.acked) {
    s.acked = s.written;
    sendText(to, "relay.ack", s.id, String(s.written));
  }
}

static bool wifiConfigured() { return true; }
static bool wifiUp() { return WiFi.status() == WL_CONNECTED; }

static void begin() {
  // Basic は、Wi-Fi を使うとボタン A が勝手に押されたことになる不具合がある。
  // AD 変換器の電源を入れたままにすると起きない
  adc_power_acquire();
  WiFi.mode(WIFI_STA);
  WiFi.onEvent([](WiFiEvent_t, WiFiEventInfo_t info) { lastReason = info.wifi_sta_disconnected.reason; },
               ARDUINO_EVENT_WIFI_STA_DISCONNECTED);
  WiFi.setAutoReconnect(true);
  // 省電力(受信の合間に無線を休ませる)を切る。入れたままだと、やり取りのたびに数十ミリ秒待たされる
  WiFi.setSleep(false);
  // 方式は標準(11b/g/n)にしておく。本体に別の設定が保存されていても、ここで戻る
  esp_wifi_set_protocol(WIFI_IF_STA, WIFI_PROTOCOL_11B | WIFI_PROTOCOL_11G | WIFI_PROTOCOL_11N);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
}

// {"relay":{...}} を処理する。number は数値、text は文字列を取り出す関数
static void onJson(const String &to, const String &op, long id, long len, long newBaud,
                   const String &host, long port) {
  if (op == "hello") {
    if (newBaud > 0 && (uint32_t)newBaud != baud) {
      Serial2.flush();
      Serial2.updateBaudRate(newBaud);
      baud = newBaud;
    }
  } else if (op == "open") {
    Slot *s = find(-1);
    bool ok = false;
    if (s && WiFi.status() == WL_CONNECTED) {
      ok = s->client.connect(host.c_str(), port, 3000);
      if (ok) {
        s->client.setNoDelay(true);
        s->id = id;
        s->written = s->acked = 0;
      }
    }
    sendText(to, "relay.open", id, ok ? "ok" : "fail");
  } else if (op == "data") {
    Slot *s = find(id);
    rawLeft = len;
    rawSlot = s ? (int)(s - slots) : -1;
    rawAt = millis();
  } else if (op == "close") {
    Slot *s = find(id);
    if (s) {
      s->client.stop();
      s->id = -1;
    }
  }
}

// 生データの受信中なら、UART から読んで Wi-Fi へ流す。受信中だったら true
static bool pumpRaw(const String &to) {
  if (rawLeft == 0) return false;
  int n = Serial2.available();
  if (n > 0) {
    n = Serial2.read(chunk, min((uint32_t)min(n, (int)sizeof(chunk)), rawLeft));
    rawLeft -= n;
    rawAt = millis();
    if (rawSlot >= 0) {
      Slot &s = slots[rawSlot];
      s.client.write(chunk, n);
      s.written += n;   // 書けなくても進める(送り手を止めないため。切断は別に知らせる)
      if (rawLeft == 0 || s.written - s.acked >= 4096) ack(to, s);
    }
  } else if (millis() - rawAt > 2000) {
    rawLeft = 0;  // 途中で途切れた。あきらめて JSON の待ち受けに戻る
  }
  return true;
}

// Wi-Fi から届いたデータを Module LLM へ送る。定期的に状態も知らせる
static void poll(const String &to) {
  for (auto &s : slots) {
    if (s.id < 0) continue;
    // 届いている分を、まとめて送る。1 回の read で取れるのは 1.4KB ほどなので、
    // 3000 バイトたまるまで続けて読み、それを 40 ミリ秒ぶん繰り返す
    bool got = false;
    uint32_t until = millis() + 40;
    do {
      int n = 0;
      while (n < (int)sizeof(chunk)) {
        int a = s.client.available();
        if (a <= 0) break;
        n += s.client.read(chunk + n, min(a, (int)sizeof(chunk) - n));
      }
      if (n <= 0) break;
      size_t out = 0;
      mbedtls_base64_encode(encoded, sizeof(encoded), &out, chunk, n);
      send(to, "relay.data", s.id, (const char *)encoded, out);
      got = true;
    } while (millis() < until);
    if (!got && ended(s.client)) {
      sendText(to, "relay.close", s.id, "");
      s.client.stop();
      s.id = -1;
    }
  }
  // 起動して最初に繋がったら、いったん正式に切断してから繋ぎ直す。
  // 本体は電源断や書き込みで「切断の挨拶」なしに再起動することがあり、そのまま繋ぎ直すと、
  // 親機が前の接続の取り決め(まとめ送り)を持ち続けて、受信が半分以下の速さになることがある
  // (親機が同じフレームを何度も送り直す)。正式に切断すれば、親機の側も最初からやり直す
  static int fresh = 0;
  static uint32_t freshAt = 0;
  if (fresh == 0 && WiFi.status() == WL_CONNECTED) {
    WiFi.disconnect(false, false);
    fresh = 1;
    freshAt = millis() + 1000;
  } else if (fresh == 1 && millis() >= freshAt) {
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    fresh = 2;
  }
  // 15 秒たっても繋がらなければ、繋ぎ直しをやり直す(自動の再接続が止まったままになることがある)
  static uint32_t downSince = 0;
  if (WiFi.status() == WL_CONNECTED) {
    downSince = 0;
  } else if (downSince == 0) {
    downSince = millis() | 1;
  } else if (fresh != 1 && millis() - downSince > 15000) {
    downSince = millis() | 1;
    WiFi.disconnect(false, false);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  }
  uint32_t now = millis();
  if (now >= nextStatus) {
    nextStatus = now + 3000;
    bool up = WiFi.status() == WL_CONNECTED;
    char text[128];
    snprintf(text, sizeof(text), "wifi=%d ip=%s rssi=%d heap=%u low=%u baud=%u why=%d", up ? 1 : 0,
             up ? WiFi.localIP().toString().c_str() : "-", up ? WiFi.RSSI() : 0,
             (unsigned)ESP.getFreeHeap(), (unsigned)ESP.getMinFreeHeap(), (unsigned)baud, (int)lastReason);
    send(to, "relay.status", 0, text, strlen(text));
  }
}

// 速度を上げたあと Module LLM の声が聞こえなくなったら、標準の速度に戻って待つ。戻したら true
static bool watchLink() {
  if (baud != BASE_BAUD && millis() - lastHeard > 10000) {
    Serial2.flush();
    Serial2.updateBaudRate(BASE_BAUD);
    baud = BASE_BAUD;
    rawLeft = 0;
    for (auto &s : slots) {
      if (s.id >= 0) {
        s.client.stop();
        s.id = -1;
      }
    }
    return true;
  }
  return false;
}

static bool busy() {
  if (rawLeft) return true;
  for (auto &s : slots) {
    if (s.id >= 0) return true;
  }
  return false;
}

#else  // 中継なし

static bool wifiConfigured() { return false; }
static bool wifiUp() { return false; }
static void begin() {}
static void onJson(const String &, const String &, long, long, long, const String &, long) {}
static bool pumpRaw(const String &) { return false; }
static void poll(const String &) {}
static bool watchLink() { return false; }
static bool busy() { return false; }

#endif

}  // namespace relay
