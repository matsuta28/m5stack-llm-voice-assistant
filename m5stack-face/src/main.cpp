// Module LLM に重ねた M5Stack 本体(Basic / Gray、Core2)に顔を表示する。
//
// Module LLM 上のアシスタントが、UART で 1 行の JSON を送ってくる:
//   {"face":{"state":"speaking","emotion":"happy","to":"kws.1000"}}
// state  : idle / listening / thinking / speaking
// emotion: normal / happy / angry / sad / whisper
// to     : ボタンが押されたときに送り返す宛先
// それ以外の JSON(StackFlow 自身のメッセージ)は無視する。
//
// ボタン: A = 聞き取りを始める(聞き取り中なら、そこで確定) / C = 中止
// 押すと、次の JSON を UART で送る。アシスタントがこれを拾う:
//   {"request_id":"button","work_id":"kws.1000","action":"inference",
//    "object":"button.press","data":"A"}

#include <M5Unified.h>
#include <Avatar.h>

using namespace m5avatar;

static Avatar avatar;

static String state = "idle";
static String emotion = "normal";
static uint32_t lastChange = 0;
static String target;  // ボタンの宛先。アシスタントから届くまでは空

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

static void apply() {
  lastChange = millis();
  avatar.setMouthOpenRatio(0);
  if (state == "listening") {
    avatar.setExpression(Expression::Neutral);
    avatar.setSpeechText("きいてるよ");
  } else if (state == "thinking") {
    avatar.setExpression(Expression::Doubt);
    avatar.setSpeechText("かんがえちゅう");
  } else if (state == "speaking") {
    avatar.setSpeechText("");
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
  if (json.indexOf("\"face\"") < 0) return;
  String s = field(json, "state");
  if (s.length() == 0) return;
  String e = field(json, "emotion");
  if (e.length() == 0) e = "normal";
  String to = field(json, "to");
  // 同じ状態が定期的に送り直されてくるので、変わったときだけ描き直す
  bool changed = (s != state) || (e != emotion) || (to.length() && to != target);
  if (to.length()) target = to;
  state = s;
  emotion = e;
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
  while (Serial2.available()) {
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
  Serial2.begin(115200, SERIAL_8N1, rx, tx);

  avatar.setSpeechFont(&fonts::efontJA_16);
  avatar.init();
  apply();
}

void loop() {
  M5.update();
  if (M5.BtnA.wasPressed()) sendButton("A");
  if (M5.BtnC.wasPressed()) sendButton("C");
  readUart();

  uint32_t now = millis();
  if (state == "speaking") {
    // 口パク。声の大きさは分からないので、それらしく動かす
    static uint32_t nextMouth = 0;
    if (now >= nextMouth) {
      float open = (emotion == "whisper") ? random(5, 35) / 100.0f : random(15, 100) / 100.0f;
      avatar.setMouthOpenRatio(open);
      nextMouth = now + random(70, 160);
    }
  } else if (state == "idle" && now - lastChange > 5UL * 60UL * 1000UL) {
    avatar.setExpression(Expression::Sleepy);  // 5 分話しかけられないと眠そうにする
  }
  delay(10);
}
