// Wi-Fi の中継を使うときだけ必要。このファイルを wifi_config.h という名前で写し、
// 自分の Wi-Fi の名前とパスワードに書き換えてから書き込む。
// wifi_config.h は Git に入らない(.gitignore に入れてある)。
// ESP32 は 2.4GHz の Wi-Fi にしか繋がらない。
#pragma once

#define WIFI_SSID "ここに Wi-Fi の名前"
#define WIFI_PASSWORD "ここにパスワード"
