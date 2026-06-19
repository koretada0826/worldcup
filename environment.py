"""
環境要因の補正レイヤー。

サッカーで実証的に効くとされる外的要因を、各チームの期待得点 λ に乗算補正する:
  - 標高 (altitude): 標高の高い会場では平地のチームが消耗。母国標高に慣れたチームほど有利。
  - 気温・湿度 (heat/humidity): 暑熱・高湿度は温帯/寒冷気候のチームの出力をやや下げる。
  - 大陸/連盟 (confederation): 開催大陸が母国大陸なら移動・適応・観客で小幅有利。

補正は穏当（概ね ±12% 以内）。各係数は EFFECT_* で調整可能。

気象データは Open-Meteo（無料・APIキー不要）から会場 緯度経度＋日付 で取得。
取得できない場合は手入力値、それも無ければ中立(補正なし)。
"""

from __future__ import annotations

import requests

# --- 主要代表チームのメタデータ（母国の代表的条件） -----------------------
# alt: 母国の代表的な活動標高(m), climate: hot|temperate|cold, confed: 大陸
TEAM_META = {
    "Brazil":    {"confed": "SA", "alt": 60,   "climate": "hot",       "lat": -15.8},
    "Argentina": {"confed": "SA", "alt": 25,   "climate": "temperate", "lat": -34.6},
    "Bolivia":   {"confed": "SA", "alt": 3640, "climate": "temperate", "lat": -16.5},
    "Ecuador":   {"confed": "SA", "alt": 2850, "climate": "temperate", "lat": -0.2},
    "Colombia":  {"confed": "SA", "alt": 2640, "climate": "hot",       "lat": 4.7},
    "Peru":      {"confed": "SA", "alt": 150,  "climate": "temperate", "lat": -12.0},
    "Uruguay":   {"confed": "SA", "alt": 40,   "climate": "temperate", "lat": -34.9},
    "Chile":     {"confed": "SA", "alt": 570,  "climate": "temperate", "lat": -33.4},
    "France":    {"confed": "EU", "alt": 35,   "climate": "temperate", "lat": 48.9},
    "England":   {"confed": "EU", "alt": 35,   "climate": "cold",      "lat": 51.5},
    "Spain":     {"confed": "EU", "alt": 660,  "climate": "temperate", "lat": 40.4},
    "Germany":   {"confed": "EU", "alt": 110,  "climate": "cold",      "lat": 52.5},
    "Italy":     {"confed": "EU", "alt": 40,   "climate": "temperate", "lat": 41.9},
    "Portugal":  {"confed": "EU", "alt": 90,   "climate": "temperate", "lat": 38.7},
    "Netherlands": {"confed": "EU", "alt": 5,  "climate": "cold",      "lat": 52.4},
    "Belgium":   {"confed": "EU", "alt": 40,   "climate": "cold",      "lat": 50.8},
    "Croatia":   {"confed": "EU", "alt": 120,  "climate": "temperate", "lat": 45.8},
    "Japan":     {"confed": "AS", "alt": 40,   "climate": "temperate", "lat": 35.7},
    "Korea Republic": {"confed": "AS", "alt": 40, "climate": "temperate", "lat": 37.6},
    "Saudi Arabia": {"confed": "AS", "alt": 600, "climate": "hot",      "lat": 24.7},
    "Qatar":     {"confed": "AS", "alt": 10,   "climate": "hot",       "lat": 25.3},
    "Iran":      {"confed": "AS", "alt": 1200, "climate": "hot",       "lat": 35.7},
    "Australia": {"confed": "AS", "alt": 30,   "climate": "hot",       "lat": -33.9},
    "Morocco":   {"confed": "AF", "alt": 250,  "climate": "hot",       "lat": 33.6},
    "Senegal":   {"confed": "AF", "alt": 20,   "climate": "hot",       "lat": 14.7},
    "Nigeria":   {"confed": "AF", "alt": 40,   "climate": "hot",       "lat": 9.1},
    "Ghana":     {"confed": "AF", "alt": 60,   "climate": "hot",       "lat": 5.6},
    "Cameroon":  {"confed": "AF", "alt": 700,  "climate": "hot",       "lat": 3.9},
    "USA":       {"confed": "NA", "alt": 200,  "climate": "temperate", "lat": 38.9},
    "Mexico":    {"confed": "NA", "alt": 2240, "climate": "temperate", "lat": 19.4},
    "Canada":    {"confed": "NA", "alt": 80,   "climate": "cold",      "lat": 45.4},
}

_DEFAULT_META = {"confed": None, "alt": 100, "climate": "temperate", "lat": 0.0}

# 補正の強さ（控えめ）
EFFECT_ALT = 0.10      # 標高差3000m相当で最大±10%級
EFFECT_HEAT = 0.10     # 暑熱・高湿度の不利
EFFECT_CONFED = 0.05   # ホーム大陸の小幅有利


def meta(team: str) -> dict:
    return {**_DEFAULT_META, **TEAM_META.get(team, {})}


def fetch_weather(lat: float, lon: float, date: str | None) -> dict | None:
    """Open-Meteo で会場の気温・湿度を取得（date=YYYY-MM-DD, Noneで現在予報）。"""
    try:
        if date:
            url = "https://archive-api.open-meteo.com/v1/archive"
            params = {"latitude": lat, "longitude": lon,
                      "start_date": date, "end_date": date,
                      "hourly": "temperature_2m,relative_humidity_2m",
                      "timezone": "auto"}
        else:
            url = "https://api.open-meteo.com/v1/forecast"
            params = {"latitude": lat, "longitude": lon,
                      "hourly": "temperature_2m,relative_humidity_2m",
                      "forecast_days": 1, "timezone": "auto"}
        r = requests.get(url, params=params, timeout=15)
        if r.status_code != 200:
            return None
        h = r.json().get("hourly", {})
        temps = [t for t in h.get("temperature_2m", []) if t is not None]
        hums = [x for x in h.get("relative_humidity_2m", []) if x is not None]
        if not temps:
            return None
        # 日中(キックオフ想定)の代表値として中央寄りの平均
        return {"temp": round(sum(temps) / len(temps), 1),
                "humidity": round(sum(hums) / len(hums)) if hums else None,
                "source": "open-meteo" + ("/archive" if date else "/forecast")}
    except requests.RequestException:
        return None


def _alt_factor(team_alt: float, venue_alt: float) -> float:
    """会場標高に対する適応。母国が高地のチームは平地より高地で相対的に有利。"""
    # 会場が高地(>1500m)のとき、母国標高が低いほど不利
    if venue_alt < 1200:
        return 1.0
    deficit = max(0.0, venue_alt - team_alt)       # 慣れていない上振れ分
    # 3000m の不慣れで約 -EFFECT_ALT
    return 1.0 - EFFECT_ALT * min(1.0, deficit / 3000.0)


def _heat_factor(climate: str, temp: float | None, humidity: float | None) -> float:
    if temp is None:
        return 1.0
    # 暑熱指数: 28℃超＋湿度で不利。hot気候のチームは耐性。
    heat = max(0.0, temp - 28.0) / 12.0            # 28→0, 40→1
    if humidity is not None:
        heat *= 0.6 + 0.4 * min(1.0, humidity / 80.0)
    tol = {"hot": 0.2, "temperate": 0.7, "cold": 1.0}.get(climate, 0.7)
    return 1.0 - EFFECT_HEAT * min(1.0, heat) * tol


def _confed_factor(team_confed: str | None, venue_confed: str | None) -> float:
    if not team_confed or not venue_confed:
        return 1.0
    return 1.0 + EFFECT_CONFED if team_confed == venue_confed else 1.0


def make_adjuster(env: dict | None):
    """env = {alt, temp, humidity, confed} を束ね、λ補正クロージャを返す。

    env が None なら補正なし。app から fixture ごとに渡す。
    """
    def adjust(lh: float, la: float, home: str, away: str):
        if not env:
            return lh, la, None
        mh, ma = meta(home), meta(away)
        valt = env.get("alt")
        temp = env.get("temp")
        hum = env.get("humidity")
        vconf = env.get("confed")

        fac_h = {"alt": 1.0, "heat": 1.0, "confed": 1.0}
        fac_a = {"alt": 1.0, "heat": 1.0, "confed": 1.0}
        if valt is not None:
            fac_h["alt"] = _alt_factor(mh["alt"], valt)
            fac_a["alt"] = _alt_factor(ma["alt"], valt)
        if temp is not None:
            fac_h["heat"] = _heat_factor(mh["climate"], temp, hum)
            fac_a["heat"] = _heat_factor(ma["climate"], temp, hum)
        if vconf:
            fac_h["confed"] = _confed_factor(mh["confed"], vconf)
            fac_a["confed"] = _confed_factor(ma["confed"], vconf)

        mult_h = fac_h["alt"] * fac_h["heat"] * fac_h["confed"]
        mult_a = fac_a["alt"] * fac_a["heat"] * fac_a["confed"]
        breakdown = {
            "venue": {"alt": valt, "temp": temp, "humidity": hum, "confed": vconf},
            "home": {**{k: round(v, 3) for k, v in fac_h.items()}, "total": round(mult_h, 3)},
            "away": {**{k: round(v, 3) for k, v in fac_a.items()}, "total": round(mult_a, 3)},
        }
        return lh * mult_h, la * mult_a, breakdown

    return adjust
