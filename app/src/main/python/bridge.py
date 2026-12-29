"""Android arayuzu ile engine.py arasindaki kopru (masaustu GUI mantiginin karsiligi)."""
import html
import json
import os
import queue
import threading
import time
from datetime import datetime

import engine

STATE_MAX_AGE = 3600  # 1 saatten eski kayitli sinyaller yuklenmez
_lock = threading.Lock()
_signals = None
_pending = []


def _state_path(folder):
    return os.path.join(folder, "active_signals.json")


def _load(folder):
    try:
        path = _state_path(folder)
        if time.time() - os.path.getmtime(path) > STATE_MAX_AGE:
            return {}
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, ValueError):
        return {}


def _save(folder):
    temporary = _state_path(folder) + ".tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(_signals, handle)
    os.replace(temporary, _state_path(folder))


def invalidated(active, market):
    if not market:
        return False
    direction = active.get("direction")
    if market.get("direction") and market["direction"] != direction:
        return True
    if market.get("smooth_ha_direction") and market["smooth_ha_direction"] != direction:
        return True
    atr = market.get("atr", 0.0)
    if atr <= 0:
        return False
    close = market.get("close", 0.0)
    previous_close = market.get("previous_close", 0.0)
    wma25 = market.get("wma25", 0.0)
    wma200 = market.get("wma200", 0.0)
    previous_wma200 = market.get("previous_wma200", 0.0)
    if direction == "LONG":
        return (close < wma200 - atr * 0.25
                and previous_close < previous_wma200 - atr * 0.05
                and wma25 < wma200)
    return (close > wma200 + atr * 0.25
            and previous_close > previous_wma200 + atr * 0.05
            and wma25 > wma200)


def _apply(evaluations, eligible):
    eligible = set(eligible)
    for symbol in list(_signals):
        if symbol not in eligible:
            _signals.pop(symbol)

    for evaluation in evaluations:
        if not evaluation.get("core_valid"):
            continue  # veri hatasi gecerli sinyali silmez
        symbol = evaluation["symbol"]
        candidate = evaluation.get("result")
        market = evaluation.get("market_state")
        previous = _signals.get(symbol)

        if previous and invalidated(previous, market):
            _signals.pop(symbol)
            previous = None

        if candidate is None:
            if previous and market:
                previous["price"] = market.get("live_price", previous["price"])
                previous["phase"] = "TREND TAKİP"
            continue

        if previous and previous.get("direction") == candidate["direction"]:
            candidate["first_signal"] = previous["first_signal"]
            candidate["telegram_sent"] = previous.get("telegram_sent", False)
        else:
            candidate["telegram_sent"] = False
        _signals[symbol] = candidate


def scan(folder, listener):
    """Tek tarama yapar, sonucu JSON metni olarak dondurur."""
    global _signals
    with _lock:
        if _signals is None:
            _signals = _load(folder)

        worker = threading.Thread(target=engine.run_scan, daemon=True)
        worker.start()
        output = {"error": None, "total": 0, "errors": 0}
        while True:
            try:
                event = engine.events.get(timeout=1)
            except queue.Empty:
                if not worker.is_alive():
                    break
                continue
            kind = event[0]
            if kind == "progress":
                listener.onProgress(event[1], event[2], event[3], event[4])
            elif kind == "results":
                _, evaluations, eligible, total, errors = event
                _apply(evaluations, eligible)
                _save(folder)
                output.update(total=total, errors=errors)
            elif kind == "error":
                output["error"] = event[1]
            elif kind == "finished":
                break

        ranked = sorted(_signals.values(),
                        key=lambda item: (item["score"], item["volume"]), reverse=True)
        output["signals"] = ranked[:engine.MAX_RESULTS]
        output["active"] = len(_signals)
        output["time"] = datetime.now().strftime("%H:%M:%S")
        return json.dumps(output, ensure_ascii=False)


def _price(value):
    if value >= 1000:
        return f"{value:,.2f}"
    if value >= 1:
        return f"{value:.4f}".rstrip("0").rstrip(".")
    if value >= 0.001:
        return f"{value:.6f}".rstrip("0").rstrip(".")
    return f"{value:.8f}".rstrip("0").rstrip(".")


def telegram_text(signal):
    symbol = html.escape(str(signal.get("symbol", "")).strip().upper())
    direction = signal["direction"]
    entry = float(signal.get("price") or 0)
    if entry <= 0:
        raise ValueError("Telegram sinyali için geçerli giriş fiyatı bulunamadı.")
    if direction == "LONG":
        emoji, target, change = "🟢", entry * 1.01, "+1%"
    else:
        emoji, target, change = "🔴", entry * 0.99, "-1%"
    return (f"{emoji} <b>{symbol} 20x {direction}</b>\n"
            f"Giriş: <code>{_price(entry)}</code>\n"
            f"Çıkış ({change}): <code>{_price(target)}</code>")


def send_pending(folder, token, chat_id, min_score):
    """Esigi gecen, henuz gonderilmemis sinyalleri sirayla yollar. Hata metnini dondurur."""
    with _lock:
        settings = {"bot_token": token, "chat_id": chat_id}
        for signal in list((_signals or {}).values()):
            if signal["score"] < min_score or signal.get("telegram_sent"):
                continue
            try:
                engine.telegram_send_message(settings, telegram_text(signal))
            except Exception as exc:
                # Gonderilemeyen sinyal sonraki taramada tekrar denenir.
                message = str(exc)
                return message.replace(token, "[TOKEN]") if token else message
            signal["telegram_sent"] = True
            _save(folder)
            time.sleep(1.1)
        return ""


def send_test(token, chat_id, min_score):
    try:
        engine.telegram_send_message(
            {"bot_token": token, "chat_id": chat_id},
            "GOD MODE TELEGRAM TEST\nBağlantı başarılı.\n" f"Minimum puan: {min_score}")
        return ""
    except Exception as exc:
        message = str(exc)
        return message.replace(token, "[TOKEN]") if token else message
