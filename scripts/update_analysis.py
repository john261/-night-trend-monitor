#!/usr/bin/env python3
"""Fetch closed Kraken Spot candles and persist the NIGHT technical snapshot."""
from __future__ import annotations

import datetime as dt
import json
import math
import os
import statistics
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
API = "https://api.kraken.com/0"
TIMEFRAMES = {"4h": (240, 0.20), "1d": (1440, 0.50), "1w": (10080, 0.30)}
PAIRS = ("NIGHT/USD", "BTC/USD", "ETH/USD", "BNB/USD", "SOL/USD")
HEADERS = {"User-Agent": "NIGHT-Daily-Technical-Trend-Monitor/1.0", "Accept": "application/json"}


def clamp(value, low=-1.0, high=1.0):
    return max(low, min(high, value))


def get_json(path, params=None):
    query = "?" + urlencode(params) if params else ""
    request = Request(API + path + query, headers=HEADERS)
    try:
        with urlopen(request, timeout=25) as response:
            payload = json.loads(response.read().decode("utf-8"))
            errors = payload.get("error") or []
            if errors:
                raise RuntimeError("Kraken: " + "; ".join(str(error) for error in errors))
            return payload.get("result", {})
    except HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:220]
        raise RuntimeError(f"Kraken HTTP {exc.code}: {body}") from exc
    except URLError as exc:
        raise RuntimeError(f"Kraken nicht erreichbar: {exc.reason}") from exc


def fetch_klines(pair, interval, now_ms):
    result = get_json("/public/OHLC", {"pair": pair, "interval": interval, "assetVersion": 1})
    keys = [key for key in result if key != "last"]
    if not keys:
        raise RuntimeError(f"Kraken lieferte keine OHLC-Daten für {pair} ({interval}m).")
    raw = result[keys[0]]
    candles = []
    for row in raw:
        open_time = int(float(row[0]) * 1000)
        close_time = open_time + interval * 60_000 - 1
        if close_time >= now_ms:
            continue  # never score an unfinished candle
        candles.append({
            "time": open_time, "closeTime": close_time,
            "open": float(row[1]), "high": float(row[2]), "low": float(row[3]),
            "close": float(row[4]), "volume": float(row[6]),
        })
    if len(candles) < 30:
        raise RuntimeError(f"Zu wenige abgeschlossene Kraken-Kerzen für {pair} ({interval}m, {len(candles)}).")
    return candles


def fetch_ticker(pair):
    result = get_json("/public/Ticker", {"pair": pair, "assetVersion": 1})
    keys = list(result)
    if not keys:
        raise RuntimeError(f"Kraken lieferte keinen Ticker für {pair}.")
    return result[keys[0]]


def sma(values, period):
    out = [None] * len(values)
    for i in range(period - 1, len(values)):
        window = values[i - period + 1:i + 1]
        out[i] = sum(window) / period
    return out


def ema(values, period):
    out = [None] * len(values)
    if len(values) < period:
        return out
    current = sum(values[:period]) / period
    out[period - 1] = current
    alpha = 2.0 / (period + 1.0)
    for i in range(period, len(values)):
        current = values[i] * alpha + current * (1.0 - alpha)
        out[i] = current
    return out


def rma(values, period):
    out = [None] * len(values)
    valid = []
    seed_index = None
    for i, value in enumerate(values):
        if value is None:
            continue
        valid.append((i, value))
        if len(valid) == period:
            seed_index = i
            break
    if seed_index is None:
        return out
    current = sum(value for _, value in valid) / period
    out[seed_index] = current
    for i in range(seed_index + 1, len(values)):
        if values[i] is None:
            continue
        current = (current * (period - 1) + values[i]) / period
        out[i] = current
    return out


def rsi(values, period=14):
    gains = [None] * len(values)
    losses = [None] * len(values)
    for i in range(1, len(values)):
        change = values[i] - values[i - 1]
        gains[i] = max(change, 0.0)
        losses[i] = max(-change, 0.0)
    avg_gain = rma(gains, period)
    avg_loss = rma(losses, period)
    out = [None] * len(values)
    for i, gain in enumerate(avg_gain):
        loss = avg_loss[i]
        if gain is None or loss is None:
            continue
        out[i] = 100.0 if loss == 0 else 100.0 - 100.0 / (1.0 + gain / loss)
    return out


def macd(values):
    fast, slow = ema(values, 12), ema(values, 26)
    line = [None] * len(values)
    for i in range(len(values)):
        if fast[i] is not None and slow[i] is not None:
            line[i] = fast[i] - slow[i]
    first = next((i for i, value in enumerate(line) if value is not None), None)
    signal = [None] * len(values)
    if first is not None:
        signal_part = ema(line[first:], 9)
        signal[first:] = signal_part
    hist = [None if line[i] is None or signal[i] is None else line[i] - signal[i] for i in range(len(values))]
    return line, signal, hist


def bollinger(values, period=20):
    middle = sma(values, period)
    upper, lower, width = [None] * len(values), [None] * len(values), [None] * len(values)
    for i in range(period - 1, len(values)):
        window = values[i - period + 1:i + 1]
        sd = statistics.pstdev(window)
        upper[i], lower[i] = middle[i] + 2 * sd, middle[i] - 2 * sd
        width[i] = (upper[i] - lower[i]) / middle[i] if middle[i] else None
    return lower, middle, upper, width


def atr_and_adx(candles, period=14):
    tr, plus_dm, minus_dm = [None] * len(candles), [None] * len(candles), [None] * len(candles)
    for i in range(1, len(candles)):
        prev, cur = candles[i - 1], candles[i]
        tr[i] = max(cur["high"] - cur["low"], abs(cur["high"] - prev["close"]), abs(cur["low"] - prev["close"]))
        up, down = cur["high"] - prev["high"], prev["low"] - cur["low"]
        plus_dm[i] = up if up > down and up > 0 else 0.0
        minus_dm[i] = down if down > up and down > 0 else 0.0
    atr = rma(tr, period)
    pavg, mavg = rma(plus_dm, period), rma(minus_dm, period)
    dx = [None] * len(candles)
    for i in range(len(candles)):
        if atr[i] is None or atr[i] == 0 or pavg[i] is None or mavg[i] is None:
            continue
        pdi, mdi = 100 * pavg[i] / atr[i], 100 * mavg[i] / atr[i]
        dx[i] = 100 * abs(pdi - mdi) / (pdi + mdi) if pdi + mdi else 0.0
    return atr, rma(dx, period)


def stoch_rsi(rsi_values, period=14, smooth=3):
    k = [None] * len(rsi_values)
    for i in range(period - 1, len(rsi_values)):
        window = rsi_values[i - period + 1:i + 1]
        if any(value is None for value in window):
            continue
        lo, hi = min(window), max(window)
        k[i] = 0.0 if hi == lo else 100.0 * (rsi_values[i] - lo) / (hi - lo)
    d = [None] * len(k)
    for i in range(smooth - 1, len(k)):
        window = k[i - smooth + 1:i + 1]
        if all(value is not None for value in window):
            d[i] = sum(window) / smooth
    return k, d


def obv_series(candles):
    out = [0.0] * len(candles)
    for i in range(1, len(candles)):
        if candles[i]["close"] > candles[i - 1]["close"]:
            out[i] = out[i - 1] + candles[i]["volume"]
        elif candles[i]["close"] < candles[i - 1]["close"]:
            out[i] = out[i - 1] - candles[i]["volume"]
        else:
            out[i] = out[i - 1]
    return out


def pivots(candles, radius=3):
    highs, lows = [], []
    for i in range(radius, len(candles) - radius):
        high = candles[i]["high"]
        low = candles[i]["low"]
        if all(high > candles[j]["high"] for j in range(i - radius, i + radius + 1) if j != i):
            highs.append((i, high))
        if all(low < candles[j]["low"] for j in range(i - radius, i + radius + 1) if j != i):
            lows.append((i, low))
    return highs, lows


def sign(value):
    return 1.0 if value > 0 else -1.0 if value < 0 else 0.0


def pct_return(candles, bars=14):
    count = min(bars, len(candles) - 1)
    if count < 1 or candles[-1]["close"] <= 0:
        return None
    base = candles[-count - 1]["close"]
    return (candles[-1]["close"] / base - 1.0) * 100.0 if base else None


def relative_strength(coin, benchmark, bars=14):
    if not benchmark:
        return None
    coin_map = {c["time"]: c for c in coin}
    bench_map = {c["time"]: c for c in benchmark}
    shared = sorted(set(coin_map).intersection(bench_map))
    count = min(bars, len(shared) - 1)
    if count < 1:
        return None
    a0, a1 = coin_map[shared[-count - 1]]["close"], coin_map[shared[-1]]["close"]
    b0, b1 = bench_map[shared[-count - 1]]["close"], bench_map[shared[-1]]["close"]
    return ((a1 / a0 - 1.0) - (b1 / b0 - 1.0)) * 100.0 if a0 and b0 else None


def market_relative_strength(coin, asset_sets, bars=14):
    returns = [pct_return(candles, bars) for candles in asset_sets if candles]
    returns = [value for value in returns if value is not None]
    own = pct_return(coin, bars)
    if own is None or not returns:
        return None
    return own - sum(returns) / len(returns)


def cluster_zone(points, current, direction, tolerance):
    levels = [price for _, price in points if (price < current if direction == "below" else price > current)]
    if not levels:
        return None
    levels.sort()
    clusters = []
    for price in levels:
        if not clusters or price - sum(clusters[-1]) / len(clusters[-1]) > tolerance:
            clusters.append([price])
        else:
            clusters[-1].append(price)
    candidates = []
    for cluster in clusters:
        center = sum(cluster) / len(cluster)
        gap = abs(current - center) / current if current else 1
        if gap <= 0.20:
            candidates.append((len(cluster), gap, cluster))
    if not candidates:
        return None
    _, _, chosen = min(candidates, key=lambda item: (-item[0], item[1]))
    return {"low": min(chosen), "high": max(chosen), "price": sum(chosen) / len(chosen), "touches": len(chosen)}


def market_structure(candles, rsi_values):
    highs, lows = pivots(candles)
    recent_highs = [(i, p) for i, p in highs if i >= len(candles) - 90]
    recent_lows = [(i, p) for i, p in lows if i >= len(candles) - 90]
    hh = len(recent_highs) >= 2 and recent_highs[-1][1] > recent_highs[-2][1]
    lh = len(recent_highs) >= 2 and recent_highs[-1][1] < recent_highs[-2][1]
    hl = len(recent_lows) >= 2 and recent_lows[-1][1] > recent_lows[-2][1]
    ll = len(recent_lows) >= 2 and recent_lows[-1][1] < recent_lows[-2][1]
    if hh and hl:
        label, value = "Höhere Hochs / höhere Tiefs", 1.0
    elif lh and ll:
        label, value = "Tiefere Hochs / tiefere Tiefs", -1.0
    elif hh or hl:
        label, value = "Struktur verbessert", 0.4
    elif lh or ll:
        label, value = "Struktur schwächer", -0.4
    else:
        label, value = "Seitwärts / gemischt", 0.0
    prior = candles[-21:-1] if len(candles) >= 21 else candles[:-1]
    breakout = None
    if prior:
        if candles[-1]["close"] > max(c["high"] for c in prior):
            breakout = "Aufwärtsausbruch"
        elif candles[-1]["close"] < min(c["low"] for c in prior):
            breakout = "Abwärtsausbruch"
    divergence = "Keine bestätigte"
    if len(recent_lows) >= 2:
        (a, ap), (b, bp) = recent_lows[-2:]
        if rsi_values[a] is not None and rsi_values[b] is not None:
            if bp < ap and rsi_values[b] > rsi_values[a]:
                divergence, value = "Bullisch", clamp(value + 0.2)
            elif bp > ap and rsi_values[b] < rsi_values[a]:
                divergence, value = "Bearisch", clamp(value - 0.2)
    if len(recent_highs) >= 2:
        (a, ap), (b, bp) = recent_highs[-2:]
        if rsi_values[a] is not None and rsi_values[b] is not None:
            if bp > ap and rsi_values[b] < rsi_values[a]:
                divergence = "Bearisch"
                value = clamp(value - 0.2)
            elif bp < ap and rsi_values[b] > rsi_values[a]:
                divergence = "Bullisch"
                value = clamp(value + 0.2)
    return label, value, breakout, divergence, highs, lows


def analyze_timeframe(candles, btc_candles, asset_sets):
    close = [c["close"] for c in candles]
    volume = [c["volume"] for c in candles]
    current = close[-1]
    rsi_values = rsi(close)
    macd_line, macd_signal, macd_hist = macd(close)
    lower, middle, upper, bb_width = bollinger(close)
    atr_values, adx_values = atr_and_adx(candles)
    stoch_k, stoch_d = stoch_rsi(rsi_values)
    obv = obv_series(candles)
    structure_label, structure_value, breakout, divergence, high_pivots, low_pivots = market_structure(candles, rsi_values)

    ma_weights = {20: 0.15, 50: 0.20, 100: 0.25, 200: 0.40}
    sma_values = {period: sma(close, period)[-1] for period in ma_weights}
    ema_values = {period: ema(close, period)[-1] for period in ma_weights}
    pair_scores = []
    for averages in (sma_values, ema_values):
        available = [(sign(current - value), ma_weights[p]) for p, value in averages.items() if value is not None]
        if available:
            total = sum(weight for _, weight in available)
            pair_scores.append(sum(value * weight for value, weight in available) / total)
    components = {"trend": sum(pair_scores) / len(pair_scores) if pair_scores else None}
    adx = adx_values[-1]
    if components["trend"] is not None and adx is not None:
        components["trend"] = clamp(components["trend"] * clamp(adx / 25.0, 0.65, 1.25))

    rsi_now = rsi_values[-1]
    macd_now, signal_now, hist_now = macd_line[-1], macd_signal[-1], macd_hist[-1]
    stoch_now, stoch_d_now = stoch_k[-1], stoch_d[-1]
    momentum_parts = []
    if rsi_now is not None:
        momentum_parts.append((clamp((rsi_now - 50.0) / 20.0), 0.45))
        if divergence == "Bullisch":
            momentum_parts.append((0.7, 0.10))
        elif divergence == "Bearisch":
            momentum_parts.append((-0.7, 0.10))
    if macd_now is not None and signal_now is not None and hist_now is not None:
        macd_signal_value = 0.55 * sign(macd_now - signal_now) + 0.45 * sign(hist_now)
        if len(macd_line) >= 3 and all(v is not None for v in macd_line[-3:] + macd_signal[-3:]):
            crossed_up = macd_line[-2] <= macd_signal[-2] and macd_line[-1] > macd_signal[-1]
            crossed_down = macd_line[-2] >= macd_signal[-2] and macd_line[-1] < macd_signal[-1]
            if crossed_up:
                macd_signal_value = clamp(macd_signal_value + 0.25)
            elif crossed_down:
                macd_signal_value = clamp(macd_signal_value - 0.25)
        momentum_parts.append((macd_signal_value, 0.45))
    if stoch_now is not None and stoch_d_now is not None:
        momentum_parts.append((clamp((stoch_now - stoch_d_now) / 25.0), 0.10))
    components["momentum"] = (sum(v * w for v, w in momentum_parts) / sum(w for _, w in momentum_parts)) if momentum_parts else None
    components["structure"] = structure_value

    vol_avg = sma(volume, 20)[-1]
    vol_ratio = volume[-1] / vol_avg if vol_avg else None
    obv_change = (obv[-1] - obv[-21]) if len(obv) > 21 else None
    price_change = close[-1] - close[-6] if len(close) > 6 else 0.0
    volume_value = None
    if vol_ratio is not None:
        activity = clamp((vol_ratio - 1.0) / 1.0, 0.0, 1.0)
        volume_value = sign(price_change) * (0.25 + 0.75 * activity)
        if obv_change is not None:
            volume_value = clamp(0.65 * volume_value + 0.35 * sign(obv_change))
    components["volume"] = volume_value

    btc_rs = relative_strength(candles, btc_candles)
    market_rs = market_relative_strength(candles, asset_sets)
    relative_parts = [clamp(value / 10.0) for value in (btc_rs, market_rs) if value is not None]
    components["relativeStrength"] = sum(relative_parts) / len(relative_parts) if relative_parts else None

    bb_break = "Kein Ausbruch"
    volatility_value = 0.0
    if upper[-1] is not None and current > upper[-1]:
        bb_break, volatility_value = "Über oberem Band", 0.8
    elif lower[-1] is not None and current < lower[-1]:
        bb_break, volatility_value = "Unter unterem Band", -0.8
    if breakout == "Aufwärtsausbruch":
        volatility_value = max(volatility_value, 0.6)
    elif breakout == "Abwärtsausbruch":
        volatility_value = min(volatility_value, -0.6)
    components["volatility"] = volatility_value if atr_values[-1] is not None else None

    weights = {"trend": 0.30, "momentum": 0.25, "structure": 0.20, "volume": 0.10, "relativeStrength": 0.10, "volatility": 0.05}
    active = [(components[key], weights[key]) for key in weights if components[key] is not None]
    coverage = sum(weight for _, weight in active) / sum(weights.values()) if active else 0.0
    raw = sum(value * weight for value, weight in active) / sum(weight for _, weight in active) if active else None
    score = round(50 + 50 * raw) if raw is not None else None

    def last(values):
        return values[-1] if values and values[-1] is not None else None

    width_change = None
    if len(bb_width) >= 6 and bb_width[-1] is not None and bb_width[-6] is not None and bb_width[-6] != 0:
        width_change = (bb_width[-1] / bb_width[-6] - 1) * 100
    prior = candles[-21:-1] if len(candles) >= 21 else candles[:-1]
    range_high = max(c["high"] for c in prior) if prior else None
    range_low = min(c["low"] for c in prior) if prior else None
    indicators = {
        "rsi14": rsi_now,
        "macd": {"line": macd_now, "signal": signal_now, "histogram": hist_now,
                 "crossover": "bullish" if len(macd_line) >= 2 and macd_line[-2] is not None and macd_signal[-2] is not None and macd_line[-2] <= macd_signal[-2] and macd_now is not None and signal_now is not None and macd_now > signal_now else "bearish" if len(macd_line) >= 2 and macd_line[-2] is not None and macd_signal[-2] is not None and macd_line[-2] >= macd_signal[-2] and macd_now is not None and signal_now is not None and macd_now < signal_now else None},
        "bollinger": {"lower": last(lower), "middle": last(middle), "upper": last(upper), "bandwidthPct": None if last(bb_width) is None else last(bb_width) * 100, "bandwidthChangePct": width_change, "breakout": bb_break},
        "sma": {str(period): sma(close, period)[-1] for period in ma_weights},
        "ema": {str(period): ema(close, period)[-1] for period in ma_weights},
        "volumeRatio": vol_ratio,
        "obvTrend": ("steigend" if obv_change > 0 else "fallend" if obv_change < 0 else "seitwärts") if obv_change is not None else None,
        "atr14": last(atr_values), "atrPct": None if last(atr_values) is None else last(atr_values) / current * 100,
        "adx14": adx,
        "stochRsi": {"k": stoch_now, "d": stoch_d_now},
        "marketStructure": structure_label,
        "breakout": breakout or "Keiner erkannt",
        "rsiDivergence": divergence,
        "relativeStrength": {"btc14dPct": btc_rs, "market14dPct": market_rs},
        "range20": {"low": range_low, "high": range_high},
        "components": components,
        "weights": weights,
        "coverage": coverage,
    }
    return {"score": score, "coverage": coverage, "indicators": indicators, "pivots": {"highs": high_pivots, "lows": low_pivots}, "returnPct": pct_return(candles)}


def classify(score):
    if score is None:
        return "NEUTRAL"
    if score >= 60:
        return "BULLISH"
    if score <= 40:
        return "BEARISH"
    return "NEUTRAL"


def build_analysis():
    now_ms = int(time.time() * 1000)
    markets = {}
    optional_errors = {}
    for pair in PAIRS:
        pair_data = {}
        try:
            for key, (interval, _) in TIMEFRAMES.items():
                pair_data[key] = fetch_klines(pair, interval, now_ms)
            markets[pair] = pair_data
        except RuntimeError as exc:
            if pair in ("NIGHT/USD", "BTC/USD"):
                raise
            optional_errors[pair] = str(exc)
    if "NIGHT/USD" not in markets or "BTC/USD" not in markets:
        raise RuntimeError("Kraken-Kerzen für NIGHT/USD oder BTC/USD fehlen.")
    ticker = fetch_ticker("NIGHT/USD")
    hourly = fetch_klines("NIGHT/USD", 60, now_ms)
    ticker_price = float(ticker["c"][0])
    base_volume_24h = float(ticker["v"][1])
    vwap_24h = float(ticker["p"][1])
    prior_price = hourly[-25]["close"] if len(hourly) >= 25 else None
    change_24h = (ticker_price / prior_price - 1.0) * 100.0 if prior_price else None
    timeframe_results = {}
    timeframe_scores = []
    for key, (_, weight) in TIMEFRAMES.items():
        asset_sets = [markets[pair][key] for pair in markets if pair != "NIGHT/USD"]
        result = analyze_timeframe(markets["NIGHT/USD"][key], markets["BTC/USD"][key], asset_sets)
        timeframe_results[key] = {"score": result["score"], "label": classify(result["score"]), "coverage": round(result["coverage"] * 100)}
        if result["score"] is not None:
            timeframe_scores.append((result["score"], weight))
        if key == "1d":
            daily_result = result

    total_weight = sum(weight for _, weight in timeframe_scores)
    overall = round(sum(score * weight for score, weight in timeframe_scores) / total_weight) if total_weight else None
    daily = markets["NIGHT/USD"]["1d"]
    current_price = ticker_price
    history_days = max(1, round((daily[-1]["closeTime"] - daily[0]["time"]) / 86_400_000) + 1)
    week_start = now_ms - 365 * 86_400_000
    recent_year = [c for c in daily if c["time"] >= week_start]
    range_period = recent_year if len(recent_year) >= 30 else daily
    full_year = daily[-1]["closeTime"] - daily[0]["time"] >= 364 * 86_400_000
    range_label = "52 Wochen" if full_year else "gesamte verfügbare Historie"
    range52w = {"low": min(c["low"] for c in range_period), "high": max(c["high"] for c in range_period), "label": range_label}
    period_high = max(c["high"] for c in daily[-90:])
    period_low = min(c["low"] for c in daily[-90:])
    fib = {"level382": period_high - (period_high-period_low)*0.382,
           "level618": period_high - (period_high-period_low)*0.618,
           "extension1272": period_low + (period_high-period_low)*1.272,
           "swingHigh": period_high, "swingLow": period_low}
    atr = daily_result["indicators"]["atr14"]
    tolerance = max(current_price * 0.0125, (atr or 0) * 0.75)
    highs = [(i, p) for i, p in daily_result["pivots"]["highs"] if i >= len(daily) - 180]
    lows = [(i, p) for i, p in daily_result["pivots"]["lows"] if i >= len(daily) - 180]
    support = cluster_zone(lows, current_price, "below", tolerance)
    resistance = cluster_zone(highs, current_price, "above", tolerance)
    if support is None:
        fallback = min(c["low"] for c in daily[-30:])
        support = {"low": fallback, "high": fallback, "price": fallback, "touches": 0} if fallback < current_price else None
    if resistance is None:
        fallback = max(c["high"] for c in daily[-30:])
        resistance = {"low": fallback, "high": fallback, "price": fallback, "touches": 0} if fallback > current_price else None
    coverage = sum(weight * timeframe_results[key]["coverage"] for key, (_, weight) in TIMEFRAMES.items() if timeframe_results[key]["score"] is not None) / total_weight if total_weight else 0
    snapshot = {
        "status": "ok", "updatedAt": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
        "analysisDate": dt.datetime.now(dt.timezone.utc).date().isoformat(),
        "source": "Kraken Spot · NIGHT/USD", "sourceUrl": "https://api.kraken.com/0/public",
        "candleBasis": "abgeschlossene UTC-Kerzen", "symbol": "NIGHT/USD", "quoteAsset": "USD",
        "price": {"last": current_price, "change24hPct": change_24h, "quoteVolume24h": base_volume_24h * vwap_24h, "tickerAt": now_ms},
        "score": overall, "verdict": classify(overall), "support": support, "resistance": resistance,
        "timeframes": timeframe_results,
        "indicators": daily_result["indicators"],
        "coverage": {"scoreComponents": round(coverage), "byTimeframe": {key: val["coverage"] for key, val in timeframe_results.items()}},
        "historyDays": history_days, "range52w": range52w, "fibonacci": fib,
        "marketProxy": {"method": "Equal-weight return proxy: Kraken Spot benchmark pairs", "assets": [pair for pair in markets if pair != "NIGHT/USD"], "unavailable": optional_errors},
        "model": {"componentWeights": {"trend": 30, "momentum": 25, "structure": 20, "volume": 10, "relativeStrength": 10, "volatility": 5}, "timeframeWeights": {"4h": 20, "1d": 50, "1w": 30}, "scoreMeaning": "Technische Bewertung, keine statistische Kurswahrscheinlichkeit."},
        "lastError": None,
    }
    snapshot["indicators"]["range52w"] = range52w
    snapshot["indicators"]["fibonacci"] = fib
    return snapshot


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(temp, path)


def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    latest_path, history_path = DATA_DIR / "latest.json", DATA_DIR / "history.json"
    try:
        snapshot = build_analysis()
        try:
            history = json.loads(history_path.read_text(encoding="utf-8"))
            if not isinstance(history, list):
                history = []
        except (OSError, json.JSONDecodeError):
            history = []
        point = {"date": snapshot["analysisDate"], "updatedAt": snapshot["updatedAt"], "score": snapshot["score"], "verdict": snapshot["verdict"], "price": snapshot["price"]["last"], "daily": snapshot["timeframes"].get("1d", {}).get("label"), "weekly": snapshot["timeframes"].get("1w", {}).get("label")}
        history = [item for item in history if item.get("date") != point["date"]]
        history.append(point)
        history.sort(key=lambda item: item.get("date", ""))
        history = history[-730:]
        write_json(latest_path, snapshot)
        write_json(history_path, history)
        print(f"NIGHT analysis saved: {snapshot['analysisDate']} · {snapshot['verdict']} · {snapshot['score']}/100")
    except Exception as exc:
        error_text = f"{type(exc).__name__}: {exc}"
        try:
            latest = json.loads(latest_path.read_text(encoding="utf-8"))
            if latest.get("score") is not None:
                latest["status"] = "stale"
                latest["lastError"] = error_text[:400]
                latest["attemptedAt"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
                write_json(latest_path, latest)
        except (OSError, json.JSONDecodeError):
            pass
        log_path = DATA_DIR / "refresh.log"
        with log_path.open("a", encoding="utf-8") as log:
            log.write(f"{dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')} {error_text}\n")
        print(f"NIGHT analysis failed: {error_text}")
        raise


if __name__ == "__main__":
    main()
