# Masaustu surumunden otomatik ayrildi: indikator, skor ve tarama kodu degistirilmedi.
import requests
import json
import os
from pathlib import Path
import threading
import queue
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime

# ============================================================
# GOD MODE BITGET SCANNER - 5M GOD POWER ENGINE
# Phase 1: 5-minute chart only.
# Direction: WMA25 / WMA200 alignment.
# Score: WMA + WMA200 proximity + WMA25 price location +
#        Smooth Heikin Ashi (EMA25/EMA50), RSI, MACD, ADX, ATR, CCI, volume, Bollinger.
# Phase 2 (15m confirmation) is intentionally not included yet.
# ============================================================

APP_NAME = "GOD MODE BITGET SCANNER"
BASE_URL = "https://api.bitget.com"
PRODUCT_TYPE = "USDT-FUTURES"
TIMEFRAME = "5m"

WMA_FAST = 25
WMA_SLOW = 200
MIN_VOLUME = 1_000_000
SCAN_INTERVAL = 60
MAX_WORKERS = 12
CANDLE_LIMIT = 300
MAX_RESULTS = 150
MIN_WMA200_DISTANCE_ATR = 1.50
API_MIN_INTERVAL = 0.065  # ~15.4 request starts/sec, below the 20/sec limit

# Brighter but still low-glare dark trading-terminal palette.
BG = "#222222"  # RGB(34, 34, 34) – master theme background
PANEL = "#222222"
PANEL_ALT = "#222222"
WHITE = "#F1F5FA"
GREEN = "#00E68A"
RED = "#FF4F70"
YELLOW = "#FFD166"
BLUE = "#20B8FF"
CYAN = "#45D6FF"
MUTED = "#AEB9C8"
HEADER_BG = "#222222"
TABLE_TOOLBAR = "#222222"

# High-contrast strength badges: colored cell background + white bold text.
STRENGTH_BG = {
    "ZAYIF": "#56616D",       # slate
    "ORTA": "#956B1D",        # amber
    "GÜÇLÜ": "#176FA8",       # Bitget-like blue
    "ÇOK GÜÇLÜ": "#147A4B",   # vivid green
}
TABLE_ROW_MIN_HEIGHT = 25

SCORE_WEIGHTS = {
    "wma_trend": 20,
    "wma200_zone": 12,
    "wma25_position": 8,
    "smooth_ha": 12,
    "rsi": 8,
    "macd": 8,
    "adx": 8,
    "atr": 5,
    "cci": 7,
    "volume": 6,
    "bollinger": 6,
}
assert sum(SCORE_WEIGHTS.values()) == 100

events = queue.Queue()
_rate_lock = threading.Lock()
_last_request_started = 0.0

TELEGRAM_DEFAULTS = {
    "enabled": False,
    "bot_token": "",
    "chat_id": "",
    "min_score": 80,
}


def telegram_settings_path():
    """Return a per-user settings path; never store credentials in the EXE folder."""
    base = Path(os.environ.get("APPDATA") or (Path.home() / ".config"))
    folder = base / "GOD_MODE"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / "telegram_settings.json"


def load_telegram_settings():
    settings = dict(TELEGRAM_DEFAULTS)
    try:
        path = telegram_settings_path()
        if path.exists():
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                settings.update({key: loaded.get(key, value) for key, value in TELEGRAM_DEFAULTS.items()})
    except (OSError, ValueError, TypeError):
        pass
    settings["enabled"] = bool(settings.get("enabled", False))
    settings["bot_token"] = str(settings.get("bot_token", "")).strip()
    settings["chat_id"] = str(settings.get("chat_id", "")).strip()
    try:
        settings["min_score"] = max(0, min(100, int(settings.get("min_score", 80))))
    except (ValueError, TypeError):
        settings["min_score"] = 80
    return settings


def save_telegram_settings(settings):
    """Atomically save Telegram settings in the current Windows user's profile."""
    safe = {
        "enabled": bool(settings.get("enabled", False)),
        "bot_token": str(settings.get("bot_token", "")).strip(),
        "chat_id": str(settings.get("chat_id", "")).strip(),
        "min_score": max(0, min(100, int(settings.get("min_score", 80)))),
    }
    path = telegram_settings_path()
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(safe, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(path)


def telegram_send_message(settings, message):
    """Send one compact HTML-formatted Telegram message using the official Bot API."""
    token = str(settings.get("bot_token", "")).strip()
    chat_id = str(settings.get("chat_id", "")).strip()
    if not token or ":" not in token:
        raise ValueError("Bot Token eksik veya biçimi geçersiz.")
    if not chat_id:
        raise ValueError("Chat ID boş bırakılamaz.")

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    response = requests.post(
        url,
        json={
            "chat_id": chat_id,
            "text": str(message)[:4096],
            "parse_mode": "HTML",
            "disable_web_page_preview": True,
        },
        timeout=15,
        headers={"User-Agent": "GOD-MODE-BITGET-SCANNER"},
    )
    response.raise_for_status()
    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError("Telegram geçerli JSON yanıtı döndürmedi.") from exc
    if not payload.get("ok"):
        raise RuntimeError(payload.get("description", "Telegram mesajı gönderilemedi."))
    return True


def wait_for_api_slot():
    global _last_request_started
    with _rate_lock:
        now = time.monotonic()
        delay = API_MIN_INTERVAL - (now - _last_request_started)
        if delay > 0:
            time.sleep(delay)
        _last_request_started = time.monotonic()


def api_get(path, params=None):
    url = BASE_URL + path
    last_error = None
    for attempt in range(3):
        wait_for_api_slot()
        try:
            response = requests.get(
                url,
                params=params,
                timeout=15,
                headers={"User-Agent": "GOD-MODE-BITGET-SCANNER"}
            )
            if response.status_code == 429 or response.status_code >= 500:
                last_error = RuntimeError(f"Bitget HTTP {response.status_code}")
                if attempt < 2:
                    time.sleep(0.8 * (attempt + 1))
                    continue
                raise last_error
            response.raise_for_status()
            payload = response.json()
            if payload.get("code") != "00000":
                raise RuntimeError(payload.get("msg", "Bitget API error"))
            return payload.get("data", [])
        except (requests.RequestException, ValueError) as exc:
            last_error = exc
            if attempt < 2:
                time.sleep(0.4 * (attempt + 1))
            else:
                raise
    raise RuntimeError(str(last_error or "Bitget API request failed"))


def get_tickers():
    return api_get(
        "/api/v2/mix/market/tickers",
        {"productType": PRODUCT_TYPE}
    )


def get_contracts():
    return api_get(
        "/api/v2/mix/market/contracts",
        {"productType": PRODUCT_TYPE}
    )


def get_candles(symbol):
    data = api_get(
        "/api/v2/mix/market/candles",
        {
            "symbol": symbol,
            "productType": PRODUCT_TYPE,
            "granularity": TIMEFRAME,
            "limit": str(CANDLE_LIMIT)
        }
    )
    candles = []
    for row in data:
        if len(row) < 5:
            continue
        try:
            close_price = float(row[4])
            base_volume = float(row[5]) if len(row) > 5 else 0.0
            quote_volume = (
                float(row[6]) if len(row) > 6
                else base_volume * close_price
            )
            candles.append({
                "time": int(row[0]),
                "open": float(row[1]),
                "high": float(row[2]),
                "low": float(row[3]),
                "close": close_price,
                "volume": max(0.0, quote_volume)
            })
        except (ValueError, TypeError, IndexError):
            continue
    candles.sort(key=lambda item: item["time"])
    # Use completed candles only; the currently forming 5m candle is excluded.
    if len(candles) > 1:
        candles = candles[:-1]
    return candles


# ============================================================
# INDICATORS
# ============================================================

def ema(values, period):
    if len(values) < period:
        return []
    multiplier = 2.0 / (period + 1)
    result = [None] * (period - 1)
    current = sum(values[:period]) / period
    result.append(current)
    for value in values[period:]:
        current = (value - current) * multiplier + current
        result.append(current)
    return result


def wma(values, period):
    if len(values) < period:
        return []
    weights = list(range(1, period + 1))
    denominator = sum(weights)
    result = [None] * (period - 1)
    for index in range(period - 1, len(values)):
        section = values[index - period + 1:index + 1]
        result.append(
            sum(price * weight for price, weight in zip(section, weights))
            / denominator
        )
    return result


def rsi(values, period=14):
    if len(values) <= period:
        return []
    gains = []
    losses = []
    for index in range(1, len(values)):
        change = values[index] - values[index - 1]
        gains.append(max(change, 0.0))
        losses.append(max(-change, 0.0))

    average_gain = sum(gains[:period]) / period
    average_loss = sum(losses[:period]) / period

    def calculate(gain, loss):
        if loss == 0:
            return 100.0
        relative_strength = gain / loss
        return 100.0 - (100.0 / (1.0 + relative_strength))

    result = [None] * period
    result.append(calculate(average_gain, average_loss))
    for index in range(period, len(gains)):
        average_gain = (
            average_gain * (period - 1) + gains[index]
        ) / period
        average_loss = (
            average_loss * (period - 1) + losses[index]
        ) / period
        result.append(calculate(average_gain, average_loss))
    return result


def atr_adx(candles, period=14):
    """Return aligned ATR, ADX, +DI and -DI arrays (one value per candle)."""
    count = len(candles)
    if count <= period * 2:
        return [], [], [], []

    true_ranges = [None] * count
    plus_dm = [None] * count
    minus_dm = [None] * count
    for index in range(1, count):
        current = candles[index]
        previous = candles[index - 1]
        true_ranges[index] = max(
            current["high"] - current["low"],
            abs(current["high"] - previous["close"]),
            abs(current["low"] - previous["close"])
        )
        up_move = current["high"] - previous["high"]
        down_move = previous["low"] - current["low"]
        plus_dm[index] = up_move if up_move > down_move and up_move > 0 else 0.0
        minus_dm[index] = down_move if down_move > up_move and down_move > 0 else 0.0

    atr_values = [None] * count
    plus_di_values = [None] * count
    minus_di_values = [None] * count
    dx_values = [None] * count
    adx_values = [None] * count

    smooth_tr = sum(true_ranges[1:period + 1])
    smooth_plus = sum(plus_dm[1:period + 1])
    smooth_minus = sum(minus_dm[1:period + 1])

    for index in range(period, count):
        if index > period:
            smooth_tr = smooth_tr - (smooth_tr / period) + true_ranges[index]
            smooth_plus = smooth_plus - (smooth_plus / period) + plus_dm[index]
            smooth_minus = smooth_minus - (smooth_minus / period) + minus_dm[index]
        atr_value = smooth_tr / period
        atr_values[index] = atr_value
        if smooth_tr > 0:
            plus_di = 100.0 * smooth_plus / smooth_tr
            minus_di = 100.0 * smooth_minus / smooth_tr
        else:
            plus_di = 0.0
            minus_di = 0.0
        plus_di_values[index] = plus_di
        minus_di_values[index] = minus_di
        denominator = plus_di + minus_di
        dx_values[index] = (
            100.0 * abs(plus_di - minus_di) / denominator
            if denominator > 0 else 0.0
        )

    first_adx_index = period * 2 - 1
    if first_adx_index < count:
        valid_dx = [
            value for value in dx_values[period:first_adx_index + 1]
            if value is not None
        ]
        if valid_dx:
            current_adx = sum(valid_dx) / len(valid_dx)
            adx_values[first_adx_index] = current_adx
            for index in range(first_adx_index + 1, count):
                current_adx = (
                    current_adx * (period - 1) + dx_values[index]
                ) / period
                adx_values[index] = current_adx

    return atr_values, adx_values, plus_di_values, minus_di_values


def macd(values, fast_period=12, slow_period=26, signal_period=9):
    fast_values = ema(values, fast_period)
    slow_values = ema(values, slow_period)
    if not fast_values or not slow_values:
        return [], [], []
    line = []
    for fast_value, slow_value in zip(fast_values, slow_values):
        line.append(
            fast_value - slow_value
            if fast_value is not None and slow_value is not None
            else None
        )
    valid = [value for value in line if value is not None]
    if len(valid) < signal_period:
        return line, [], []
    signal_valid = ema(valid, signal_period)
    signal = [None] * (len(line) - len(signal_valid)) + signal_valid
    histogram = [
        (line[index] - signal[index])
        if line[index] is not None and signal[index] is not None else None
        for index in range(len(line))
    ]
    return line, signal, histogram


def cci(candles, period=20):
    if len(candles) < period:
        return []
    typical = [
        (item["high"] + item["low"] + item["close"]) / 3.0
        for item in candles
    ]
    result = [None] * (period - 1)
    for index in range(period - 1, len(candles)):
        window = typical[index - period + 1:index + 1]
        average = sum(window) / period
        mean_deviation = sum(abs(value - average) for value in window) / period
        if mean_deviation == 0:
            result.append(0.0)
        else:
            result.append((typical[index] - average) / (0.015 * mean_deviation))
    return result


def bollinger(values, period=20, deviation=2.0):
    if len(values) < period:
        return [], [], []
    middle_values = [None] * (period - 1)
    upper_values = [None] * (period - 1)
    lower_values = [None] * (period - 1)
    for index in range(period - 1, len(values)):
        window = values[index - period + 1:index + 1]
        middle = sum(window) / period
        variance = sum((value - middle) ** 2 for value in window) / period
        standard_deviation = variance ** 0.5
        middle_values.append(middle)
        upper_values.append(middle + deviation * standard_deviation)
        lower_values.append(middle - deviation * standard_deviation)
    return middle_values, upper_values, lower_values


def pine_ema(values, period):
    """TradingView-style recursive EMA, seeded with the first source value."""
    if not values:
        return []
    alpha = 2.0 / (period + 1.0)
    result = [float(values[0])]
    current = float(values[0])
    for value in values[1:]:
        current = float(value) * alpha + current * (1.0 - alpha)
        result.append(current)
    return result


def smooth_heikin_ashi(candles, smooth_length=25, second_length=50):
    """Reproduce the supplied SMOOTH script's double-smoothed Heikin Ashi.

    First smooth OHLC with EMA(25), build recursive Heikin Ashi candles,
    then smooth HA OHLC again with EMA(50). TradingView's color rule is:
    red/SHORT when o2 > c2, otherwise green/LONG.
    """
    if not candles:
        return [], [], [], [], []

    opens = [item["open"] for item in candles]
    highs = [item["high"] for item in candles]
    lows = [item["low"] for item in candles]
    closes = [item["close"] for item in candles]

    o = pine_ema(opens, smooth_length)
    c = pine_ema(closes, smooth_length)
    h = pine_ema(highs, smooth_length)
    l = pine_ema(lows, smooth_length)

    ha_close = [(o[i] + h[i] + l[i] + c[i]) / 4.0 for i in range(len(candles))]
    ha_open = [0.0] * len(candles)
    ha_high = [0.0] * len(candles)
    ha_low = [0.0] * len(candles)

    # Mirrors: haopen := na(haopen[1]) ? (o + c) / 2 :
    #          (haopen[1] + haclose[1]) / 2
    ha_open[0] = (o[0] + c[0]) / 2.0
    for i in range(1, len(candles)):
        ha_open[i] = (ha_open[i - 1] + ha_close[i - 1]) / 2.0

    for i in range(len(candles)):
        ha_high[i] = max(h[i], ha_open[i], ha_close[i])
        ha_low[i] = min(l[i], ha_open[i], ha_close[i])

    o2 = pine_ema(ha_open, second_length)
    c2 = pine_ema(ha_close, second_length)
    # These two are not needed for the color decision, but are calculated
    # to keep the supplied smoothed-candle calculation complete.
    _h2 = pine_ema(ha_high, second_length)
    _l2 = pine_ema(ha_low, second_length)

    directions = [
        "SHORT" if o2[i] > c2[i] else "LONG"
        for i in range(len(candles))
    ]
    return directions, o2, c2, _h2, _l2

def get_spread(ticker):
    try:
        bid = float(ticker.get("bidPr", 0))
        ask = float(ticker.get("askPr", 0))
        if bid <= 0 or ask <= 0:
            return None
        midpoint = (bid + ask) / 2.0
        return ((ask - bid) / midpoint) * 100.0
    except (ValueError, TypeError):
        return None


# ============================================================
# 5M ANALYSIS + UNIFIED GOD POWER
# ============================================================

def strength_label(score, price_side_ok):
    if score < 40:
        return "ZAYIF"
    if score < 60:
        return "ORTA"
    if score < 80 or not price_side_ok:
        return "GÜÇLÜ"
    return "ÇOK GÜÇLÜ"


def wma200_proximity_points(distance_atr):
    if distance_atr <= 0.25:
        return 12
    if distance_atr <= 0.50:
        return 10
    if distance_atr <= 0.75:
        return 7
    if distance_atr <= 1.00:
        return 4
    if distance_atr <= MIN_WMA200_DISTANCE_ATR:
        return 2
    return 0


def analyze_5m(candles):
    """Calculate all indicators from 5m completed candles only."""
    if len(candles) < WMA_SLOW + 30:
        return None

    closes = [item["close"] for item in candles]
    volumes = [item["volume"] for item in candles]

    wma25_values = wma(closes, WMA_FAST)
    wma200_values = wma(closes, WMA_SLOW)
    ema9_values = ema(closes, 9)
    ema21_values = ema(closes, 21)
    rsi_values = rsi(closes, 14)
    atr_values, adx_values, plus_di_values, minus_di_values = atr_adx(candles, 14)
    macd_line, macd_signal, macd_histogram = macd(closes)
    cci_values = cci(candles, 20)
    bb_middle, bb_upper, bb_lower = bollinger(closes, 20, 2.0)
    smooth_ha_directions, smooth_ha_open, smooth_ha_close, smooth_ha_high, smooth_ha_low = smooth_heikin_ashi(candles, 25, 50)

    arrays = [
        wma25_values, wma200_values, ema9_values, ema21_values,
        rsi_values, atr_values, adx_values, plus_di_values,
        minus_di_values, macd_line, macd_signal, macd_histogram,
        cci_values, bb_middle, bb_upper, bb_lower,
        smooth_ha_directions, smooth_ha_open, smooth_ha_close,
        smooth_ha_high, smooth_ha_low
    ]
    if any(not values for values in arrays):
        return None

    index = len(closes) - 1
    previous = index - 1
    latest_values = [
        wma25_values[index], wma200_values[index],
        wma25_values[previous], wma200_values[previous],
        ema9_values[index], ema21_values[index],
        rsi_values[index], atr_values[index], adx_values[index],
        plus_di_values[index], minus_di_values[index],
        macd_line[index], macd_signal[index], macd_histogram[index],
        cci_values[index], bb_middle[index], bb_upper[index], bb_lower[index],
        smooth_ha_directions[index], smooth_ha_open[index], smooth_ha_close[index]
    ]
    if any(value is None for value in latest_values):
        return None

    direction = (
        "LONG" if wma25_values[index] > wma200_values[index]
        else "SHORT" if wma25_values[index] < wma200_values[index]
        else "NEUTRAL"
    )
    if direction == "NEUTRAL":
        return None

    smooth_ha_direction = smooth_ha_directions[index]

    close = closes[index]
    previous_close = closes[previous]
    current_atr = atr_values[index]
    if current_atr <= 0:
        return None

    # Current WMA25/200 alignment is the active crossover regime. A fresh
    # crossover candle is labelled separately, but the trend remains valid
    # after that candle until the opposite crossover occurs.
    fresh_cross = (
        wma25_values[previous] <= wma200_values[previous]
        and wma25_values[index] > wma200_values[index]
        if direction == "LONG" else
        wma25_values[previous] >= wma200_values[previous]
        and wma25_values[index] < wma200_values[index]
    )
    price_side_ok = (
        close > wma25_values[index]
        if direction == "LONG" else close < wma25_values[index]
    )
    distance_atr = abs(close - wma200_values[index]) / current_atr
    signed_distance_atr = (close - wma200_values[index]) / current_atr

    average_volume = (
        sum(volumes[-21:-1]) / 20.0 if len(volumes) >= 21 else 0.0
    )
    volume_ratio = volumes[-1] / average_volume if average_volume > 0 else 0.0
    atr_percent = current_atr / close * 100.0 if close else 0.0

    if direction == "LONG":
        wma25_status = "FİYAT 25 ÜSTÜ" if price_side_ok else "WMA25 ALTINDA"
    else:
        wma25_status = "FİYAT 25 ALTI" if price_side_ok else "WMA25 ÜSTÜNDE"

    if distance_atr <= 1.0:
        zone_status = "YAKIN / ONAY" if price_side_ok else "YAKIN / ZAYIF"
    elif distance_atr <= MIN_WMA200_DISTANCE_ATR:
        zone_status = "MESAFE VAR" if price_side_ok else "25 KONUMU ZAYIF"
    else:
        zone_status = "WMA200 UZAK"

    return {
        "direction": direction,
        "fresh_cross": fresh_cross,
        "price_side_ok": price_side_ok,
        "wma25_status": wma25_status,
        "zone_status": zone_status,
        "price": close,
        "previous_close": previous_close,
        "open": candles[index]["open"],
        "high": candles[index]["high"],
        "low": candles[index]["low"],
        "wma25": wma25_values[index],
        "wma200": wma200_values[index],
        "previous_wma25": wma25_values[previous],
        "previous_wma200": wma200_values[previous],
        "distance_atr": distance_atr,
        "signed_distance_atr": signed_distance_atr,
        "rsi": rsi_values[index],
        "macd": macd_line[index],
        "macd_signal": macd_signal[index],
        "macd_histogram": macd_histogram[index],
        "previous_macd_histogram": macd_histogram[previous],
        "adx": adx_values[index],
        "plus_di": plus_di_values[index],
        "minus_di": minus_di_values[index],
        "atr": current_atr,
        "atr_percent": atr_percent,
        "smooth_ha": smooth_ha_direction,
        "smooth_ha_open": smooth_ha_open[index],
        "smooth_ha_close": smooth_ha_close[index],
        "cci": cci_values[index],
        "bb_middle": bb_middle[index],
        "bb_upper": bb_upper[index],
        "bb_lower": bb_lower[index],
        "volume_ratio": volume_ratio,
        "volume_current": volumes[-1],
        "time_ms": candles[index]["time"]
    }


def score_rsi(value, direction):
    if direction == "LONG":
        if 55 <= value <= 68:
            return 8
        if 50 <= value < 55 or 68 < value <= 73:
            return 6
        if 45 <= value < 50 or 73 < value <= 78:
            return 3
    else:
        if 32 <= value <= 45:
            return 8
        if 45 < value <= 50 or 27 <= value < 32:
            return 6
        if 22 <= value < 27 or 50 < value <= 55:
            return 3
    return 0


def score_macd(snapshot, direction):
    line = snapshot["macd"]
    signal = snapshot["macd_signal"]
    histogram = snapshot["macd_histogram"]
    previous_histogram = snapshot["previous_macd_histogram"]
    if direction == "LONG":
        if line > signal:
            return 8 if histogram >= previous_histogram else 6
    else:
        if line < signal:
            return 8 if histogram <= previous_histogram else 6
    return 0


def score_adx(snapshot, direction):
    di_aligned = (
        snapshot["plus_di"] > snapshot["minus_di"]
        if direction == "LONG"
        else snapshot["minus_di"] > snapshot["plus_di"]
    )
    if not di_aligned:
        return 0
    adx_value = snapshot["adx"]
    if adx_value >= 25:
        return 8
    if adx_value >= 20:
        return 6
    if adx_value >= 15:
        return 4
    return 2


def score_atr(atr_percent):
    if 0.15 <= atr_percent <= 2.50:
        return 5
    if 0.08 <= atr_percent < 0.15 or 2.50 < atr_percent <= 4.0:
        return 3
    if 0.05 <= atr_percent < 0.08 or 4.0 < atr_percent <= 5.0:
        return 1
    return 0


def score_cci(value, direction):
    if direction == "LONG":
        if value >= 100:
            return 7
        if value >= 0:
            return 5
        if value >= -100:
            return 2
    else:
        if value <= -100:
            return 7
        if value <= 0:
            return 5
        if value <= 100:
            return 2
    return 0


def score_volume(ratio):
    if ratio >= 1.50:
        return 6
    if ratio >= 1.20:
        return 4
    if ratio >= 1.00:
        return 2
    return 0


def score_bollinger(snapshot, direction):
    price = snapshot["price"]
    middle = snapshot["bb_middle"]
    upper = snapshot["bb_upper"]
    lower = snapshot["bb_lower"]
    if direction == "LONG":
        if middle < price <= upper:
            return 6
        if price > upper:
            return 4
        if lower <= price <= middle:
            return 2
    else:
        if lower <= price < middle:
            return 6
        if price < lower:
            return 4
        if middle <= price <= upper:
            return 2
    return 0


def bollinger_label(snapshot):
    price = snapshot["price"]
    if price > snapshot["bb_upper"]:
        return "ÜST BANT"
    if price < snapshot["bb_lower"]:
        return "ALT BANT"
    if price >= snapshot["bb_middle"]:
        return "ORTA-ÜST"
    return "ORTA-ALT"


def calculate_god_power(symbol, ticker, snapshot):
    if snapshot is None:
        return None
    direction = snapshot["direction"]
    distance = snapshot["distance_atr"]

    # HARD DIRECTION GATE: a red Smooth HA state rejects every LONG candidate;
    # a green state rejects every SHORT candidate. No opposite signal can pass.
    if snapshot.get("smooth_ha") != direction:
        return None

    # The 5m WMA25/200 regime must exist. Keep nearby candidates up to 1.5 ATR;
    # candidates on the wrong side of WMA25 remain visible but lose strength.
    if distance > MIN_WMA200_DISTANCE_ATR:
        return None

    scores = {}
    scores["wma_trend"] = SCORE_WEIGHTS["wma_trend"]

    raw_zone_score = wma200_proximity_points(distance)
    if snapshot["price_side_ok"]:
        scores["wma200_zone"] = raw_zone_score
    else:
        # WMA200 may be nearby, but price hasn't confirmed the WMA25 side yet.
        scores["wma200_zone"] = round(raw_zone_score * 0.35)

    scores["wma25_position"] = (
        SCORE_WEIGHTS["wma25_position"] if snapshot["price_side_ok"] else 0
    )
    # A candidate reaches scoring only after the hard Smooth HA gate passes.
    scores["smooth_ha"] = SCORE_WEIGHTS["smooth_ha"]
    scores["rsi"] = score_rsi(snapshot["rsi"], direction)
    scores["macd"] = score_macd(snapshot, direction)
    scores["adx"] = score_adx(snapshot, direction)
    scores["atr"] = score_atr(snapshot["atr_percent"])
    scores["cci"] = score_cci(snapshot["cci"], direction)
    scores["volume"] = score_volume(snapshot["volume_ratio"])
    scores["bollinger"] = score_bollinger(snapshot, direction)

    raw_score = sum(scores.values())
    # A symbol below WMA25 (LONG) or above WMA25 (SHORT) cannot be VERY STRONG.
    score = min(raw_score, 79) if not snapshot["price_side_ok"] else raw_score
    score = max(0, min(100, int(score)))
    strength = strength_label(score, snapshot["price_side_ok"])

    try:
        volume_24h = float(
            ticker.get("usdtVolume") or ticker.get("quoteVolume") or 0
        )
    except (ValueError, TypeError):
        volume_24h = 0.0
    try:
        live_price = float(ticker.get("lastPr") or 0)
    except (ValueError, TypeError):
        live_price = 0.0

    cross_label = (
        f"YENİ {direction}" if snapshot["fresh_cross"]
        else f"AKTİF {direction}"
    )
    return {
        "symbol": symbol,
        "direction": direction,
        "cross_label": cross_label,
        "fresh_cross": snapshot["fresh_cross"],
        "phase": snapshot["zone_status"],
        "wma25_status": snapshot["wma25_status"],
        "strength": strength,
        "score": score,
        "raw_score": raw_score,
        "score_parts": scores,
        "price_side_ok": snapshot["price_side_ok"],
        "price": live_price if live_price > 0 else snapshot["price"],
        "candle_close": snapshot["price"],
        "wma25": snapshot["wma25"],
        "wma200": snapshot["wma200"],
        "wma200_distance": snapshot["signed_distance_atr"],
        "wma200_distance_abs": distance,
        "rsi": snapshot["rsi"],
        "macd_state": "POZİTİF" if (
            snapshot["macd"] > snapshot["macd_signal"]
        ) else "NEGATİF",
        "adx": snapshot["adx"],
        "atr": snapshot["atr_percent"],
        "smooth_ha": "YEŞİL" if snapshot["smooth_ha"] == "LONG" else "KIRMIZI",
        "smooth_ha_direction": snapshot["smooth_ha"],
        "cci": snapshot["cci"],
        "volume_ratio": snapshot["volume_ratio"],
        "bollinger_state": bollinger_label(snapshot),
        "volume": volume_24h,
        "spread": get_spread(ticker),
        "first_signal": datetime.now().strftime("%H:%M:%S"),
        "time": datetime.now().strftime("%H:%M:%S")
    }


# ============================================================
# 5M SCANNER
# ============================================================

def analyze_symbol_5m(symbol, ticker):
    try:
        candles = get_candles(symbol)
        snapshot = analyze_5m(candles)
        if snapshot is None:
            return {
                "symbol": symbol,
                "core_valid": False,
                "result": None,
                "market_state": None,
                "errors": 0
            }

        result = calculate_god_power(symbol, ticker, snapshot)
        try:
            live_price = float(ticker.get("lastPr") or snapshot["price"])
        except (ValueError, TypeError):
            live_price = snapshot["price"]

        market_state = {
            "direction": snapshot["direction"],
            "smooth_ha_direction": snapshot["smooth_ha"],
            "close": snapshot["price"],
            "previous_close": snapshot["previous_close"],
            "wma25": snapshot["wma25"],
            "wma200": snapshot["wma200"],
            "previous_wma25": snapshot["previous_wma25"],
            "previous_wma200": snapshot["previous_wma200"],
            "atr": snapshot["atr"],
            "live_price": live_price,
        }
        return {
            "symbol": symbol,
            "core_valid": True,
            "result": result,
            "market_state": market_state,
            "errors": 0
        }
    except Exception as exc:
        return {
            "symbol": symbol,
            "core_valid": False,
            "result": None,
            "market_state": None,
            "errors": 1,
            "error": str(exc)
        }


def run_scan():
    try:
        events.put(("status", "Bitget bağlantısı kuruluyor..."))
        tickers = get_tickers()
        contracts = get_contracts()
        ticker_map = {
            item.get("symbol"): item
            for item in tickers if item.get("symbol")
        }

        symbols = []
        for contract in contracts:
            symbol = contract.get("symbol")
            status = str(contract.get("symbolStatus", "normal")).lower()
            quote_coin = contract.get("quoteCoin", "USDT")
            if not symbol or quote_coin != "USDT" or status != "normal":
                continue
            ticker = ticker_map.get(symbol)
            if not ticker:
                continue
            try:
                volume_24h = float(
                    ticker.get("usdtVolume") or ticker.get("quoteVolume") or 0
                )
            except (ValueError, TypeError):
                volume_24h = 0.0
            if volume_24h >= MIN_VOLUME:
                symbols.append((symbol, ticker))

        eligible_symbols = [symbol for symbol, _ticker in symbols]
        total = len(symbols)
        events.put(("status", f"{total} coin 5 dakikalık grafikte taranıyor..."))

        evaluations = []
        completed = 0
        errors = 0
        found = 0
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            future_map = {
                executor.submit(analyze_symbol_5m, symbol, ticker): symbol
                for symbol, ticker in symbols
            }
            for future in as_completed(future_map):
                completed += 1
                try:
                    evaluation = future.result()
                    evaluations.append(evaluation)
                    errors += evaluation.get("errors", 0)
                    if evaluation.get("result") is not None:
                        found += 1
                except Exception:
                    errors += 1
                    evaluations.append({
                        "symbol": future_map[future],
                        "core_valid": False,
                        "result": None,
                        "market_state": None,
                        "errors": 1
                    })
                events.put(("progress", completed, total, found, errors))

        events.put(("results", evaluations, eligible_symbols, total, errors))
    except Exception as exc:
        events.put(("error", str(exc)))
    finally:
        events.put(("finished",))
