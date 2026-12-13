// Module LLM に重ねた M5Stack 本体(Basic / Gray、Core2)に顔を表示する。
//
// Module LLM 上のアシスタントが、UART で 1 行の JSON を送ってくる:
//   {"face":{"state":"speaking","emotion":"happy","text":"今日の天気は","pc":"1","to":"kws.1000"}}
// state  : idle / listening / thinking / speaking
// emotion: normal / happy / angry / sad / whisper
// text   : 聞き取った言葉。考え中と話し中のあいだ、吹き出しに出す
// pc     : "1" なら PC の LLM と VOICEVOX の声で答えられる状態。頭に枝豆の飾りを付ける
// to     : ボタンが押されたときに送り返す宛先
// 話し中は、口の動きも届く。受け取った瞬間から 80 ミリ秒ごとに 1 つずつ再生する:
//   {"lips":{"levels":"0258974210"}}     0 = 閉じる 〜 9 = 大きく開く
// それ以外の JSON(StackFlow 自身のメッセージ)は無視する。
//
// wifi_config.h があれば、Wi-Fi の中継も行う(relay.h)。Module LLM が有線 LAN なしで
// PC と通信できるよう、この本体が TCP 接続を代わりに張る。
//
// ボタン: A = 聞き取りを始める(聞き取り中なら、そこで確定) / C = 中止
// 押すと、次の JSON を UART で送る。アシスタントがこれを拾う:
//   {"request_id":"button","work_id":"kws.1000","action":"inference",
//    "object":"button.press","data":"A"}

#include <M5Unified.h>
#include <Avatar.h>

#include "relay.h"

using namespace m5avatar;

static Avatar avatar;

// PC で答えられる状態か(頭の飾りを出す)。顔を描くタスクからも読む
static volatile bool pcReady = false;

// 頭の飾りと Wi-Fi の印。顔の部品(口)に重ねて描くことで、顔と同じ画面更新に乗せる
class Charm final : public Drawable {
 public:
  explicit Charm(Drawable *mouth) : mouth(mouth) {}

  void draw(M5Canvas *canvas, BoundingRect rect, DrawContext *ctx) override {
    mouth->draw(canvas, rect, ctx);
    bool color = ctx->getColorDepth() != 1;
    int dy = (int)(min(1.0f, ctx->getBreath()) * 3);  // 顔の呼吸の上下に合わせる
    if (pcReady) {
      // さやは毎回描くと重いので、最初に 1 度だけ小さな絵にしておき、それを貼る
      for (int i = 0; i < 2; i++) {
        if (!cache[i]) {
          cache[i] = new M5Canvas();
          cache[i]->setColorDepth(8);
          if (cache[i]->createSprite(POD_W, POD_H)) {
            cache[i]->fillSprite(0);
            pod(cache[i], i == 1, 0, true);
          }
        }
        if (cache[i]->getBuffer()) {
          cache[i]->pushSprite(canvas, i == 0 ? POD_X : 320 - POD_X - POD_W, dy, 0);
        }
      }
    }
    wifiMark(canvas, 160, 26, color);
  }

 private:
  Drawable *mouth;
  M5Canvas *cache[2] = {nullptr, nullptr};  // 左右のさやの絵
  static const int POD_X = 24, POD_W = 116, POD_H = 60;  // さやの絵を貼る位置と大きさ

  // 枝豆のさや。頭の中央寄りの根元から外へ伸び、先が細くなって上へ跳ねる。
  // 曲線に沿って円を並べて胴を作り、上側に豆 3 粒ぶんのふくらみを足す
  static void pod(M5Canvas *canvas, bool mirror, int dy, bool color) {
    static const int STEPS = 16;
    static const uint8_t RADIUS[STEPS + 1] = {6, 8, 10, 11, 12, 12, 12, 12, 11, 10, 9, 8, 6, 5, 4, 3, 2};
    static const float BEAN_AT[3] = {0.16f, 0.38f, 0.58f};
    static const uint8_t BEAN_R[3] = {9, 10, 9};
    uint16_t edge = color ? canvas->color565(40, 110, 40) : 1;
    uint16_t body = color ? canvas->color565(140, 220, 80) : 1;
    uint16_t shine = color ? canvas->color565(205, 245, 150) : 0;
    int side = mirror ? 1 : -1;
    for (int pass = 0; pass < 2; pass++) {
      int extra = pass == 0 ? 2 : 0;
      uint16_t c = pass == 0 ? edge : body;
      for (int i = 0; i <= STEPS; i++) {
        int x, y;
        point((float)i / STEPS, mirror, dy, &x, &y);
        canvas->fillCircle(x, y, RADIUS[i] + extra, c);
      }
      for (int i = 0; i < 3; i++) {
        int x, y;
        point(BEAN_AT[i], mirror, dy, &x, &y);
        canvas->fillCircle(x + side * 2, y - 7, BEAN_R[i] + extra, c);
      }
    }
    for (int i = 0; i < 3; i++) {
      int x, y;
      point(BEAN_AT[i], mirror, dy, &x, &y);
      canvas->fillEllipse(x + side * 3, y - 10, 4, 2, shine);
    }
  }

  // さやの中心線(2 次ベジェ曲線)の上の点。mirror なら左右を反転する
  static void point(float t, bool mirror, int dy, int *x, int *y) {
    static const float PX[3] = {128, 62, 30};
    static const float PY[3] = {30, 58, 6};
    float u = 1 - t;
    float fx = u * u * PX[0] + 2 * t * u * PX[1] + t * t * PX[2];
    float fy = u * u * PY[0] + 2 * t * u * PY[1] + t * t * PY[2];
    int local = (int)fx - POD_X;  // さやの絵の中での位置
    *x = mirror ? POD_W - 1 - local : local;
    *y = (int)fy + dy;
  }

  // Wi-Fi の印。繋がっていれば扇形、設定はあるが繋がっていなければ×を重ねる
  static void wifiMark(M5Canvas *canvas, int x, int y, bool color) {
    if (!relay::wifiConfigured()) return;
    bool up = relay::wifiUp();
    uint16_t on = color ? (up ? canvas->color565(255, 255, 255) : canvas->color565(110, 110, 110)) : 1;
    for (int r = 6; r <= 18; r += 6) canvas->drawArc(x, y, r, r - 2, 225, 315, on);
    canvas->fillCircle(x, y, 2, on);
    if (!up) {
      uint16_t off = color ? canvas->color565(255, 70, 70) : 1;
      for (int t = -1; t <= 1; t++) {
        canvas->drawLine(x - 12 + t, y - 20, x + 12 + t, y + 2, off);
        canvas->drawLine(x + 12 + t, y - 20, x - 12 + t, y + 2, off);
      }
    }
  }
};

static String state = "idle";
static String emotion = "normal";
static uint32_t lastChange = 0;
static String target;  // ボタンの宛先。アシスタントから届くまでは空

// 聞き取った言葉。吹き出しに収まらない長さなら、横に流して見せる
static const int BALLOON_CHARS = 12;      // 吹き出しに一度に出す文字数
static String heard;
static int heardChars = 0;                // heard の文字数(バイト数ではない)
static int scrollAt = 0;
static uint32_t nextScroll = 0;
static char balloon[BALLOON_CHARS * 4 + 1];  // Avatar に渡す文字列(場所を動かさない)

// UTF-8 の文字列から、from 文字目から count 文字ぶんを balloon に写す
static void fillBalloon(const String &text, int from, int count) {
  const char *p = text.c_str();
  int index = 0, out = 0;
  while (*p && index < from + count) {
    int len = ((*p & 0x80) == 0) ? 1 : ((*p & 0xE0) == 0xC0) ? 2 : ((*p & 0xF0) == 0xE0) ? 3 : 4;
    if (index >= from) {
      for (int i = 0; i < len && p[i]; i++) balloon[out++] = p[i];
    }
    p += len;
    index++;
  }
  balloon[out] = 0;
}

static int countChars(const String &text) {
  int n = 0;
  for (const char *p = text.c_str(); *p; p++) {
    if ((*p & 0xC0) != 0x80) n++;
  }
  return n;
}

static void showHeard() {
  scrollAt = 0;
  nextScroll = millis() + 1500;  // 先頭をしばらく見せてから流す
  fillBalloon(heard, 0, BALLOON_CHARS);
  avatar.setSpeechText(balloon);
}

// 口の動き。届いていない間(端末内の声で話すとき)は、それらしく動かす
static const uint32_t LIP_STEP_MS = 80;
static char lips[401];
static int lipCount = 0;
static uint32_t lipStart = 0;
static bool lipSync = false;   // この発話で口の動きが届いたか
static int lipShown = -1;

// 受信中の JSON(波かっこの対応で 1 個を切り出す)
static String buffer;
static int depth = 0;

// "key":"value" の value を取り出す。無ければ空文字。
static String field(const String &json, const char *key) {
  String pattern = String("\"") + key + "\"";
  int at = json.indexOf(pattern);
  if (at < 0) return "";
  int open = json.indexOf('"', json.indexOf(':', at) + 1);
  int close = json.indexOf('"', open + 1);
  if (open < 0 || close < 0) return "";
  return json.substring(open + 1, close);
}

// "key":123 の数値を取り出す。無ければ 0。
static long number(const String &json, const char *key) {
  String pattern = String("\"") + key + "\"";
  int at = json.indexOf(pattern);
  if (at < 0) return 0;
  at = json.indexOf(':', at);
  if (at < 0) return 0;
  return json.substring(at + 1).toInt();
}

static void apply() {
  lastChange = millis();
  if (state != "speaking") {
    lipSync = false;
    lipCount = 0;
  }
  lipShown = -1;
  avatar.setMouthOpenRatio(0);
  if (state == "listening") {
    avatar.setExpression(Expression::Neutral);
    avatar.setSpeechText("きいてるよ");
  } else if (state == "thinking") {
    avatar.setExpression(Expression::Doubt);
    if (heard.length()) showHeard();
    else avatar.setSpeechText("かんがえちゅう");
  } else if (state == "speaking") {
    if (heard.length()) showHeard();
    else avatar.setSpeechText("");
    if (emotion == "happy") avatar.setExpression(Expression::Happy);
    else if (emotion == "angry") avatar.setExpression(Expression::Angry);
    else if (emotion == "sad") avatar.setExpression(Expression::Sad);
    else avatar.setExpression(Expression::Neutral);
  } else {
    avatar.setExpression(Expression::Neutral);
    avatar.setSpeechText("");
  }
}

static void handle(const String &json) {
  if (json.indexOf("\"relay\"") >= 0) {
    relay::lastHeard = millis();
    String to = field(json, "to");
    if (to.length()) target = to;
    relay::onJson(target, field(json, "op"), number(json, "id"), number(json, "len"),
                  number(json, "baud"), field(json, "host"), number(json, "port"));
    return;
  }
  if (json.indexOf("\"lips\"") >= 0) {
    relay::lastHeard = millis();
    String levels = field(json, "levels");
    lipCount = min((int)levels.length(), (int)sizeof(lips) - 1);
    memcpy(lips, levels.c_str(), lipCount);
    lipStart = millis();
    lipSync = true;
    return;
  }
  if (json.indexOf("\"face\"") < 0) return;
  relay::lastHeard = millis();
  String s = field(json, "state");
  if (s.length() == 0) return;
  String e = field(json, "emotion");
  if (e.length() == 0) e = "normal";
  String to = field(json, "to");
  // 同じ状態が定期的に送り直されてくるので、変わったときだけ描き直す
  pcReady = field(json, "pc") == "1";
  String text = field(json, "text");
  bool sameFace = (s == state) && (e == emotion);
  bool changed = !sameFace || (text != heard) || (to.length() && to != target);
  if (to.length()) target = to;
  state = s;
  emotion = e;
  if (text != heard) {
    heard = text;
    heardChars = countChars(heard);
  }
  if (changed) apply();
}

static void sendButton(const char *name) {
  if (target.length() == 0) {  // アシスタントがまだ起動していない
    avatar.setSpeechText("じゅんびちゅう");
    lastChange = millis();
    return;
  }
  Serial2.printf("{\"request_id\":\"button\",\"work_id\":\"%s\",\"action\":\"inference\","
                 "\"object\":\"button.press\",\"data\":\"%s\"}\n", target.c_str(), name);
}

static void readUart() {
  while (true) {
    // 中継の生データを受信中なら、JSON としては読まずに Wi-Fi へ流す
    if (relay::pumpRaw(target)) {
      if (!Serial2.available()) return;
      continue;
    }
    if (!Serial2.available()) return;
    char c = (char)Serial2.read();
    if (c == '{') {
      if (depth == 0) buffer = "";
      depth++;
    }
    if (depth > 0) {
      buffer += c;
      if (buffer.length() > 512) {  // 顔のメッセージではない。捨てる
        buffer = "";
        depth = 0;
        continue;
      }
      if (c == '}' && --depth == 0) {
        handle(buffer);
        buffer = "";
      }
    }
  }
}

void setup() {
  auto cfg = M5.config();
  M5.begin(cfg);

  // Module LLM と繋がる UART のピンは、本体の種類で違う
  int rx = 16, tx = 17;  // Basic / Gray
  switch (M5.getBoard()) {
    case m5::board_t::board_M5StackCore2: rx = 13; tx = 14; break;
    case m5::board_t::board_M5StackCoreS3: rx = 18; tx = 17; break;
    default: break;
  }
  Serial2.setRxBufferSize(32768);  // 中継で速度を上げたときに取りこぼさないよう、大きめに取る
  Serial2.begin(relay::BASE_BAUD, SERIAL_8N1, rx, tx);
  relay::begin();

  avatar.setSpeechFont(&fonts::efontJA_16);
  Face *face = avatar.getFace();
  face->setMouth(new Charm(face->getMouth()));
  avatar.init(8);  // 飾りに色を付けるので、1bit(白黒)ではなく 8bit で描く
  apply();
}

void loop() {
  M5.update();
  if (M5.BtnA.wasPressed()) sendButton("A");
  if (M5.BtnC.wasPressed()) sendButton("C");
  readUart();
  relay::poll(target);
  if (relay::watchLink()) {  // UART の速度を標準に戻した。読みかけは捨てる
    buffer = "";
    depth = 0;
  }

  uint32_t now = millis();
  if (heardChars > BALLOON_CHARS && (state == "thinking" || state == "speaking") && now >= nextScroll) {
    // 長い言葉は 1 文字ずつ流し、最後まで行ったら先頭に戻る
    bool atEnd = scrollAt + BALLOON_CHARS >= heardChars;
    scrollAt = atEnd ? 0 : scrollAt + 1;
    bool nowEnd = scrollAt + BALLOON_CHARS >= heardChars;
    nextScroll = now + ((scrollAt == 0 || nowEnd) ? 1500 : 250);
    fillBalloon(heard, scrollAt, BALLOON_CHARS);
    avatar.setSpeechText(balloon);
  }
  if (state == "speaking" && lipSync) {
    // 届いた声の大きさに合わせて口を動かす。列が終わったら閉じる
    int index = (now - lipStart) / LIP_STEP_MS;
    int level = (index < lipCount) ? lips[index] - '0' : 0;
    if (level != lipShown) {
      lipShown = level;
      float scale = (emotion == "whisper") ? 0.4f : 1.0f;
      avatar.setMouthOpenRatio(constrain(level, 0, 9) / 9.0f * scale);
    }
  } else if (state == "speaking") {
    // 声の大きさが届かないとき(端末内の声)は、それらしく動かす
    static uint32_t nextMouth = 0;
    if (now >= nextMouth) {
      float open = (emotion == "whisper") ? random(5, 35) / 100.0f : random(15, 100) / 100.0f;
      avatar.setMouthOpenRatio(open);
      nextMouth = now + random(70, 160);
    }
  } else if (state == "idle" && now - lastChange > 5UL * 60UL * 1000UL) {
    avatar.setExpression(Expression::Sleepy);  // 5 分話しかけられないと眠そうにする
  }
  // 中継でデータを運んでいる間は、顔の描画より通信を優先する(描画は合間に進む)
  static bool hurry = false;
  bool busy = relay::busy();
  if (busy != hurry) {
    hurry = busy;
    vTaskPrioritySet(NULL, busy ? 2 : 1);
  }
  delay(busy ? 1 : 10);
}
