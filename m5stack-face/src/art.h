// ドット絵のデータ。1 文字がドット 1 個(画面の 4×4 点)。'.' は透明。
// o=ふち b=さやの緑 h=つや s=かげ p=ほっぺ g=角のかざり w=Wi-Fi の印
#pragma once

static const char *const ART_POD[] = {
    "..................",
    "..............ooo.",
    "...........ooobbo.",
    "..........ohbbbo..",
    ".........obhbbbo..",
    "........obbbbbbo..",
    ".......obbbbbbso..",
    "......ohhbbbooo...",
    "......obbbbo......",
    "....oobbbbbo......",
    "...obbbbbbso......",
    "..obhbbbboo.......",
    "..obbbbbo.........",
    "..obbbsso.........",
    "..obbboo..........",
    ".obooo............",
    ".oo...............",
};
static const int ART_POD_ROWS = 17;

static const char *const ART_SPROUT[] = {
    ".oo.....oo.",
    "obbo...obbo",
    "obhbo.obhbo",
    ".obbbobbbo.",
    "..oobbboo..",
    "....obo....",
    "....obo....",
    "....obo....",
    ".....o.....",
};
static const int ART_SPROUT_ROWS = 9;

static const char *const ART_CORNER[] = {
    "gggg.g",
    "g.....",
    "g.g...",
    "g.....",
    "......",
    "g.....",
};
static const int ART_CORNER_ROWS = 6;

static const char *const ART_CHEEK[] = {
    ".ppppp.",
    "ppppppp",
    ".ppppp.",
};
static const int ART_CHEEK_ROWS = 3;

static const char *const ART_WIFI[] = {
    ".wwwww.",
    "w.....w",
    "..www..",
    ".w...w.",
    "...w...",
};
static const int ART_WIFI_ROWS = 5;
