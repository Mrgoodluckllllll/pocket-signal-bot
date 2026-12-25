import os
import json
import sys
import traceback
import urllib.request
import urllib.parse
from datetime import datetime, timezone, timedelta
BOT_TOKEN = os.environ["BOT_TOKEN"].strip()
TWELVE_API_KEY = os.environ["TWELVE_API_KEY"].strip()
TICKERALL_API_KEY = os.environ["TICKERALL_API_KEY"].strip()
MT5_LOGIN = int(os.environ["MT5_LOGIN"])
MT5_PASSWORD = os.environ["MT5_PASSWORD"].strip()
MT5_SERVER = os.environ["MT5_SERVER"].strip()
CHAT_ID = "8896025838"
MODE = os.environ.get("MODE", "trade").strip().lower()
SYMBOLS = ["GBP/USD", "XAU/USD"]
import time
def send_telegram(message):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    data = urllib.parse.urlencode({"chat_id": CHAT_ID, "text": message}).encode()
    urllib.request.urlopen(url, data=data, timeout=20)
    print("Telegram message sent")
def error_alert(exc_type, exc, tb):
    try:
        send_telegram(f"⚠️ BOT ERROR\n\nMode: {MODE}\n{exc_type.__name__}: {exc}")
    except Exception:
        pass
    traceback.print_exception(exc_type, exc, tb)
sys.excepthook = error_alert
_SESSION_CACHE = None
def tickerall_session():
    global _SESSION_CACHE
    if _SESSION_CACHE:
        headers, account_id = _SESSION_CACHE
        return dict(headers), account_id
    headers = {"Authorization": f"Bearer {TICKERALL_API_KEY}", "Content-Type": "application/json"}
    req = urllib.request.Request("https://api.tickerall.com/v1/sessions", data=json.dumps({"broker": "mt5", "server": MT5_SERVER, "account": MT5_LOGIN, "password": MT5_PASSWORD}).encode(), headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=60) as r:
        session = json.loads(r.read().decode())
    print("TickerAll session:", session)
    if session.get("isDemo") is False:
        raise Exception("No be demo account, blocked")
    _SESSION_CACHE = (dict(headers), session["accountId"])
    return headers, session["accountId"]
def tickerall_get(headers, account_id, path):
    req = urllib.request.Request(f"https://api.tickerall.com/v1/accounts/{account_id}/{path}", headers=headers)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode())
def diagnostic_log(label, data):
    try:
        print(f"DIAGNOSTIC {label} type:", type(data).__name__)
        if isinstance(data, dict):
            print(f"DIAGNOSTIC {label} keys:", list(data.keys()))
            for key, value in data.items():
                if isinstance(value, list) and value and isinstance(value[0], dict):
                    print(f"DIAGNOSTIC {label}.{key} first item keys:", list(value[0].keys()))
                    print(f"DIAGNOSTIC {label}.{key} first item:", value[0])
        elif isinstance(data, list) and data and isinstance(data[0], dict):
            print(f"DIAGNOSTIC {label} first item keys:", list(data[0].keys()))
            print(f"DIAGNOSTIC {label} first item:", data[0])
    except Exception as e:
        print("Diagnostic error:", e)
def manage_breakeven():
    try:
        headers, account_id = tickerall_session()
        positions = tickerall_get(headers, account_id, "positions")
        print("Manager positions raw:", positions)
        diagnostic_log("positions", positions)
        try:
            account_info = tickerall_get(headers, account_id, "")
            print("DIAGNOSTIC account raw:", account_info)
            diagnostic_log("account", account_info)
        except Exception as e:
            print("DIAGNOSTIC account error:", e)
        if isinstance(positions, dict):
            positions = positions.get("positions", [])
        print("Manager positions:", positions)
        for p in positions:
            ticket = p.get("ticket") or p.get("id") or p.get("positionId")
            side = str(p.get("side") or p.get("type") or p.get("direction") or "").upper()
            entry = float(p.get("openPrice") or p.get("entryPrice") or p.get("priceOpen") or p.get("open_price") or 0)
            current = float(p.get("currentPrice") or p.get("priceCurrent") or p.get("marketPrice") or p.get("current_price") or 0)
            sl = float(p.get("stopLoss") or p.get("sl") or 0)
            if not ticket or not entry or not current or not sl:
                print("Manager skip, missing field:", p)
                continue
            risk = abs(entry - sl)
            is_buy = "BUY" in side or side == "0"
            hit = current >= entry + risk if is_buy else current <= entry - risk
            already = sl >= entry if is_buy else sl <= entry
            print("Manager check:", p.get("symbol"), side, entry, current, sl, "hit:", hit, "already BE:", already)
            if hit and not already:
                req = urllib.request.Request(f"https://api.tickerall.com/v1/accounts/{account_id}/positions/{ticket}", data=json.dumps({"stopLoss": round(entry, 5)}).encode(), headers=headers, method="PATCH")
                with urllib.request.urlopen(req, timeout=60) as r:
                    print("Breakeven result:", r.read().decode())
                send_telegram(f"🛡️ BREAKEVEN SET\n\nPair: {p.get('symbol')}\nEntry: {entry}\nSL don move go entry. Risk-free now.")
    except Exception as e:
        print("Manager error:", e)
def session_open(symbol):
    lagos = datetime.now(timezone.utc) + timedelta(hours=1)
    if lagos.weekday() >= 5:
        return False
    if symbol == "XAU/USD":
        return 9 <= lagos.hour < 20
    return 8 <= lagos.hour < 20
def today_profits(headers, account_id):
    history = tickerall_get(headers, account_id, "history")
    print("History raw:", history)
    diagnostic_log("history", history)
    trades = history.get("history") or history.get("trades") or history.get("data") or history.get("items") or [] if isinstance(history, dict) else history
    today = (datetime.now(timezone.utc) + timedelta(hours=1)).date().isoformat()
    utc_today = datetime.now(timezone.utc).date().isoformat()
    profits = []
    for t in trades:
        if not isinstance(t, dict):
            continue
        raw = t.get("closeTime") or t.get("closedAt") or t.get("close_time") or t.get("brokerCloseTime") or t.get("time") or ""
        date_text = str(raw)[:10]
        if isinstance(raw, (int, float)):
            ts = raw / 1000 if raw > 10000000000 else raw
            date_text = (datetime.fromtimestamp(ts, timezone.utc) + timedelta(hours=1)).date().isoformat()
        if date_text in (today, utc_today):
            profits.append(float(t.get("profit", t.get("netProfit", t.get("pnl", 0))) or 0) + float(t.get("swap", 0) or 0) + float(t.get("commission", 0) or 0))
    return profits
def daily_limit_hit():
    try:
        headers, account_id = tickerall_session()
        profits = today_profits(headers, account_id)
        losses = sum(1 for p in profits if p < 0)
        print(f"Daily guard: trades {len(profits)}, losses {losses}, profit {sum(profits):+.2f}")
        return losses >= 3 or len(profits) >= 4
    except Exception as e:
        print("Daily guard error, block for safety:", e)
        return True
def parse_time(raw):
    if isinstance(raw, (int, float)):
        ts = raw / 1000 if raw > 10000000000 else raw
        return datetime.fromtimestamp(ts, timezone.utc)
    text = str(raw).replace("Z", "+00:00")
    dt = datetime.fromisoformat(text)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
def cooldown_active():
    try:
        headers, account_id = tickerall_session()
        positions = tickerall_get(headers, account_id, "positions")
        if isinstance(positions, dict):
            positions = positions.get("positions", [])
        history = tickerall_get(headers, account_id, "history")
        diagnostic_log("cooldown_history", history)
        trades = history.get("history") or history.get("trades") or history.get("data") or history.get("items") or [] if isinstance(history, dict) else history
        times = []
        for t in list(positions) + list(trades):
            if not isinstance(t, dict):
                continue
            raw = t.get("openTime") or t.get("openedAt") or t.get("open_time") or t.get("brokerOpenTime") or t.get("closeTime") or t.get("closedAt") or t.get("time")
            if raw:
                try:
                    times.append(parse_time(raw))
                except Exception:
                    pass
        if not times:
            return False
        age = (datetime.now(timezone.utc) - max(times)).total_seconds()
        print(f"Cooldown check: last trade {int(age/60)} mins ago")
        return age < 1800
    except Exception as e:
        print("Cooldown check error, block for safety:", e)
        return True
def daily_report():
    headers, account_id = tickerall_session()
    profits = today_profits(headers, account_id)
    wins = sum(1 for p in profits if p > 0)
    losses = sum(1 for p in profits if p < 0)
    positions = tickerall_get(headers, account_id, "positions")
    if isinstance(positions, dict):
        positions = positions.get("positions", [])
    lagos_today = (datetime.now(timezone.utc) + timedelta(hours=1)).date().isoformat()
    send_telegram(f"📊 DAILY REPORT - {lagos_today}\n\nClosed trades: {len(profits)}\nWins: {wins}\nLosses: {losses}\nTotal profit: {sum(profits):+.2f} USD\nStill open: {len(positions)}")
def place_trade(symbol, signal, sl, tp, score):
    import uuid
    headers, account_id = tickerall_session()
    headers["Idempotency-Key"] = str(uuid.uuid4())
    def post(url, payload):
        req = urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode())
    positions = tickerall_get(headers, account_id, "positions")
    diagnostic_log("place_trade_positions", positions)
    if isinstance(positions, dict):
        positions = positions.get("positions", [])
    base = symbol.replace("/", "")
    if any(str(p.get("symbol", "")).replace("/", "").startswith(base) for p in positions):
        print(f"Skip {symbol}: trade already open")
        return {"skipped": "already_open", "symbol": symbol}
    if positions and score < 9:
        print(f"Skip {symbol}: another trade open and score {score}/10 below 9")
        return {"skipped": "another_trade_open", "symbol": symbol}
    order = post(f"https://api.tickerall.com/v1/accounts/{account_id}/orders", {"type": "market", "symbol": symbol.replace("/", ""), "side": "BUY" if "BUY" in signal else "SELL", "volume": 0.01, "stopLoss": round(sl, 5), "takeProfit": round(tp, 5), "comment": "PocketSignalBot"})
    print("Trade result:", order)
    diagnostic_log("trade_result", order)
    return order
def news_block(symbol):
    try:
        req = urllib.request.Request("https://nfs.faireconomy.media/ff_calendar_thisweek.json", headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as r:
            events = json.loads(r.read().decode())
    except Exception as e:
        print("News calendar error, allow signal:", e)
        return None
    currencies = ["USD", "GBP"] if symbol == "GBP/USD" else ["USD"]
    now = datetime.now(timezone.utc)
    for event in events:
        if event.get("impact") != "High" or event.get("country") not in currencies:
            continue
        try:
            event_time = datetime.fromisoformat(event["date"].replace("Z", "+00:00"))
        except Exception:
            continue
        minutes = abs((event_time - now).total_seconds()) / 60
        if minutes <= 30:
            return f"{event.get('country')} {event.get('title')} in {int((event_time-now).total_seconds()/60)} mins"
    return None
def get_candles(symbol, interval="15min"):
    params = urllib.parse.urlencode({"symbol": symbol, "interval": interval, "outputsize": 2000 if interval == "15min" else 200, "apikey": TWELVE_API_KEY, "timezone": "UTC"})
    url = f"https://api.twelvedata.com/time_series?{params}"
    with urllib.request.urlopen(url, timeout=20) as r:
        data = json.loads(r.read().decode())
    if "values" not in data:
        raise Exception(f"TwelveData error {symbol} {interval}: {data}")
    return list(reversed(data["values"]))
def resample(candles, minutes):
    groups = {}
    order = []
    for c in candles:
        dt = parse_time(c["datetime"])
        bucket = dt.replace(minute=(dt.minute // minutes) * minutes if minutes < 60 else 0, second=0, microsecond=0)
        if minutes >= 60:
            bucket = bucket.replace(hour=(dt.hour // (minutes // 60)) * (minutes // 60))
        key = bucket.isoformat()
        if key not in groups:
            groups[key] = {"datetime": key, "open": c["open"], "high": float(c["high"]), "low": float(c["low"]), "close": c["close"], "volume": float(c.get("volume") or 0)}
            order.append(key)
        else:
            groups[key]["high"] = max(groups[key]["high"], float(c["high"]))
            groups[key]["low"] = min(groups[key]["low"], float(c["low"]))
            groups[key]["close"] = c["close"]
            groups[key]["volume"] += float(c.get("volume") or 0)
    return [groups[k] for k in order]
def ema(prices, period):
    k = 2 / (period + 1)
    v = prices[0]
    for p in prices[1:]:
        v = p * k + v * (1 - k)
    return v
def ema_series(prices, period):
    k = 2 / (period + 1)
    result = [prices[0]]
    for p in prices[1:]:
        result.append(p * k + result[-1] * (1 - k))
    return result
def macd_histogram(prices):
    ema12 = ema_series(prices, 12)
    ema26 = ema_series(prices, 26)
    macd_line = [a - b for a, b in zip(ema12, ema26)]
    signal_line = ema_series(macd_line, 9)
    histogram = [a - b for a, b in zip(macd_line, signal_line)]
    return histogram[-1], histogram[-2]
def rsi(prices, period=14):
    gains = [max(prices[i]-prices[i-1], 0) for i in range(1, len(prices))]
    losses = [max(prices[i-1]-prices[i], 0) for i in range(1, len(prices))]
    avg_gain = sum(gains[:period]) / period
    avg_loss = sum(losses[:period]) / period
    for i in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[i]) / period
        avg_loss = (avg_loss * (period - 1) + losses[i]) / period
    if avg_loss == 0:
        return 100
    return 100 - (100 / (1 + avg_gain / avg_loss))
def atr_list(candles, period=10):
    ranges = []
    for i in range(1, len(candles)):
        high = float(candles[i]["high"])
        low = float(candles[i]["low"])
        prev_close = float(candles[i-1]["close"])
        ranges.append(max(high-low, abs(high-prev_close), abs(low-prev_close)))
    result = []
    for i, value in enumerate(ranges):
        if i < period:
            result.append(sum(ranges[:i+1]) / (i+1))
        elif i == period:
            result.append(sum(ranges[1:period+1]) / period)
        else:
            result.append((result[-1] * (period - 1) + value) / period)
    return result
def supertrend_direction(candles, period=10, multiplier=3):
    atrs = atr_list(candles, period)
    direction = 1
    final_upper = None
    final_lower = None
    for i in range(1, len(candles)):
        high = float(candles[i]["high"])
        low = float(candles[i]["low"])
        close = float(candles[i]["close"])
        mid = (high + low) / 2
        basic_upper = mid + multiplier * atrs[i-1]
        basic_lower = mid - multiplier * atrs[i-1]
        prev_close = float(candles[i-1]["close"])
        if final_upper is None:
            final_upper, final_lower = basic_upper, basic_lower
        else:
            final_upper = basic_upper if basic_upper < final_upper or prev_close > final_upper else final_upper
            final_lower = basic_lower if basic_lower > final_lower or prev_close < final_lower else final_lower
        if close > final_upper:
            direction = 1
        elif close < final_lower:
            direction = -1
    return direction
def adx(candles, period=14):
    trs, plus_dm, minus_dm = [], [], []
    for i in range(1, len(candles)):
        high, low = float(candles[i]["high"]), float(candles[i]["low"])
        prev_high, prev_low = float(candles[i-1]["high"]), float(candles[i-1]["low"])
        prev_close = float(candles[i-1]["close"])
        up, down = high - prev_high, prev_low - low
        plus_dm.append(up if up > down and up > 0 else 0)
        minus_dm.append(down if down > up and down > 0 else 0)
        trs.append(max(high-low, abs(high-prev_close), abs(low-prev_close)))
    def wilder(values):
        result = [sum(values[:period])]
        for v in values[period:]:
            result.append(result[-1] - result[-1] / period + v)
        return result
    tr_smooth, plus_smooth, minus_smooth = wilder(trs), wilder(plus_dm), wilder(minus_dm)
    dx_values = []
    for tr, plus, minus in zip(tr_smooth, plus_smooth, minus_smooth):
        if tr == 0:
            continue
        plus_di = 100 * plus / tr
        minus_di = 100 * minus / tr
        if plus_di + minus_di:
            dx_values.append(100 * abs(plus_di - minus_di) / (plus_di + minus_di))
    if len(dx_values) < period:
        return dx_values[-1] if dx_values else 0
    value = sum(dx_values[:period]) / period
    for dx in dx_values[period:]:
        value = (value * (period - 1) + dx) / period
    return value
def vwap(candles, period=50):
    lagos_today = (datetime.now(timezone.utc) + timedelta(hours=1)).date()
    today_candles = []
    for c in candles:
        try:
            candle_lagos_date = (parse_time(c["datetime"]) + timedelta(hours=1)).date()
            if candle_lagos_date == lagos_today:
                today_candles.append(c)
        except Exception:
            pass
    use = today_candles if len(today_candles) >= 10 else candles[-period:]
    total_pv = 0
    total_volume = 0
    for c in use:
        typical = (float(c["high"]) + float(c["low"]) + float(c["close"])) / 3
        volume = float(c.get("volume") or 0)
        total_pv += typical * volume
        total_volume += volume
    print("VWAP candles:", len(use), "Total volume:", total_volume)
    if total_volume > 0:
        return total_pv / total_volume
    print("VWAP warning: TwelveData volume na 0, using average fallback")
    return sum((float(c["high"]) + float(c["low"]) + float(c["close"])) / 3 for c in use) / len(use)
def fvg_direction(candles, lookback=20):
    fvg_up = False
    fvg_down = False
    start = max(2, len(candles) - lookback)
    for i in range(start, len(candles)):
        gap_bottom = float(candles[i-2]["high"])
        gap_top = float(candles[i]["low"])
        if gap_top > gap_bottom:
            filled = any(float(c["low"]) <= gap_bottom for c in candles[i+1:])
            if not filled:
                fvg_up, fvg_down = True, False
        gap_top_down = float(candles[i-2]["low"])
        gap_bottom_down = float(candles[i]["high"])
        if gap_bottom_down < gap_top_down:
            filled = any(float(c["high"]) >= gap_top_down for c in candles[i+1:])
            if not filled:
                fvg_up, fvg_down = False, True
    return fvg_up, fvg_down
if MODE != "report":
    manage_breakeven()
    minute = datetime.now(timezone.utc).minute
    if MODE != "force" and minute % 15 not in (3, 4, 5, 6, 7):
        exit(print(f"Manager only run, minute {minute}, signal check skip"))
    if MODE != "force" and cooldown_active():
        exit(print("Cooldown active"))
    if MODE != "force" and daily_limit_hit():
        exit(print("Daily limit hit, bot rest till tomorrow"))
if MODE == "report":
    daily_report()
    exit()
for symbol in SYMBOLS:
    if MODE != "force" and not session_open(symbol):
        print(symbol, "Session closed, skip")
        continue
    candles = get_candles(symbol, "15min")
    try:
        candle_time = parse_time(candles[-1]["datetime"])
        candle_age = (datetime.now(timezone.utc) - candle_time).total_seconds() / 60
        print(symbol, "Last candle:", candles[-1]["datetime"], "Age mins:", round(candle_age, 1))
        if MODE != "force" and candle_age > 45:
            print(symbol, "Market close / stale candle block, skip")
            continue
    except Exception as e:
        print(symbol, "Candle time check error:", e)
    candles_1h = resample(candles, 60)
    candles_4h = resample(candles, 240)
    candles_5m = get_candles(symbol, "5min")
    candles = candles[-200:]
    if len(candles) < 100 or len(candles_1h) < 60 or len(candles_4h) < 60 or len(candles_5m) < 60:
        continue
    live_price = float(candles[-1]["close"])
    candles = candles[:-1]
    candles_1h = candles_1h[:-1]
    candles_4h = candles_4h[:-1]
    candles_5m = candles_5m[:-1]
    prices = [float(c["close"]) for c in candles]
    prices_1h = [float(c["close"]) for c in candles_1h]
    prices_4h = [float(c["close"]) for c in candles_4h]
    prices_5m = [float(c["close"]) for c in candles_5m]
    price = live_price
    ema9, ema21, ema50 = ema(prices,9), ema(prices,21), ema(prices,50)
    trend_1h_up = prices_1h[-1] > ema(prices_1h, 50)
    trend_1h_down = prices_1h[-1] < ema(prices_1h, 50)
    trend_4h_up = prices_4h[-1] > ema(prices_4h, 50)
    trend_4h_down = prices_4h[-1] < ema(prices_4h, 50)
    trend_5m_up = prices_5m[-1] > ema(prices_5m, 21) and ema(prices_5m,9) > ema(prices_5m,21)
    trend_5m_down = prices_5m[-1] < ema(prices_5m, 21) and ema(prices_5m,9) < ema(prices_5m,21)
    rsi_value = rsi(prices)
    macd_hist, macd_hist_prev = macd_histogram(prices)
    atr_value = atr_list(candles, 14)[-1]
    adx_value = adx(candles)
    st_direction = supertrend_direction(candles)
    vwap_value = vwap(candles)
    swing_high = max(float(c["high"]) for c in candles[-21:-1])
    swing_low = min(float(c["low"]) for c in candles[-21:-1])
    bos_up = float(candles[-1]["close"]) > swing_high
    bos_down = float(candles[-1]["close"]) < swing_low
    fvg_up, fvg_down = fvg_direction(candles)
    smc_up = bos_up or fvg_up
    smc_down = bos_down or fvg_down
    buy_score = sum([ema9 > ema21, price > ema50, 55 <= rsi_value <= 70, macd_hist > 0 and macd_hist > macd_hist_prev, adx_value >= 25, st_direction == 1, trend_1h_up and trend_4h_up, trend_5m_up, price > vwap_value, smc_up])
    sell_score = sum([ema9 < ema21, price < ema50, 30 <= rsi_value <= 45, macd_hist < 0 and macd_hist < macd_hist_prev, adx_value >= 25, st_direction == -1, trend_1h_down and trend_4h_down, trend_5m_down, price < vwap_value, smc_down])
    decimals = 2 if symbol == "XAU/USD" else 5
    fmt = lambda x: f"{x:.{decimals}f}"
    signal = None
    score = 0
    if buy_score >= 7:
        signal, score = "🟢 BUY", buy_score
        recent_low = min(float(c["low"]) for c in candles[-6:])
        sl = min(price - (atr_value * 1.2), recent_low - (atr_value * 0.2))
        risk = price - sl
        tp1 = price + (risk * 1.5)
        tp2 = price + (risk * 2.5)
    elif sell_score >= 7:
        signal, score = "🔴 SELL", sell_score
        recent_high = max(float(c["high"]) for c in candles[-6:])
        sl = max(price + (atr_value * 1.2), recent_high + (atr_value * 0.2))
        risk = sl - price
        tp1 = price - (risk * 1.5)
        tp2 = price - (risk * 2.5)
    print(symbol, fmt(price), "BUY:", buy_score, "SELL:", sell_score, "ADX:", round(adx_value,1), "RSI:", round(rsi_value,1), "MACD_HIST:", round(macd_hist,5), "4H:", "UP" if trend_4h_up else "DOWN", "1H:", "UP" if trend_1h_up else "DOWN", "5M:", "UP" if trend_5m_up else "DOWN" if trend_5m_down else "FLAT", "SMC_UP:", smc_up, "SMC_DOWN:", smc_down, "BOS_UP:", bos_up, "BOS_DOWN:", bos_down, "FVG_UP:", fvg_up, "FVG_DOWN:", fvg_down, "ATR:", fmt(atr_value), "EMA21:", fmt(ema21), "DIST:", round(abs(price - ema21) / atr_value, 2), "VWAP:", fmt(vwap_value))
    if signal and "BUY" in signal and smc_down:
        print(symbol, "SMC block: BUY signal but SMC_DOWN dey, no fight structure")
        signal = None
    if signal and "SELL" in signal and smc_up:
        print(symbol, "SMC block: SELL signal but SMC_UP dey, no fight structure")
        signal = None
    if signal and "BUY" in signal and not ((trend_1h_up and trend_4h_up and trend_5m_up and (smc_up or score >= 8)) or (score >= 8 and adx_value >= 35 and smc_up and trend_5m_up and (trend_4h_up or trend_1h_up)) or (score >= 7 and adx_value >= 40 and trend_1h_up and trend_4h_up and not trend_5m_down and not smc_down)):
        print(symbol, "Confirmation block: BUY confirmation no complete")
        signal = None
    if signal and "SELL" in signal and not ((trend_1h_down and trend_4h_down and trend_5m_down and (smc_down or score >= 8)) or (score >= 8 and adx_value >= 35 and smc_down and trend_5m_down and (trend_4h_down or trend_1h_down)) or (score >= 7 and adx_value >= 40 and trend_1h_down and trend_4h_down and not trend_5m_up and not smc_up)):
        print(symbol, "Confirmation block: SELL confirmation no complete")
        signal = None
    if signal and (adx_value < 25 or ("BUY" in signal and rsi_value > 80) or ("SELL" in signal and rsi_value < 20)):
        print(symbol, "Filter block:", signal, "ADX:", round(adx_value,1), "RSI:", round(rsi_value,1))
        signal = None
    chase_limit = 1.5 if score >= 9 and adx_value >= 40 else 1.25 if score >= 8 and adx_value >= 40 else 1.0
    if signal and abs(price - ema21) > atr_value * chase_limit:
        print(symbol, "Entry block: price don run far from EMA21, no chase", "DIST:", round(abs(price - ema21) / atr_value, 2), "LIMIT:", chase_limit)
        signal = None
    if signal and "BUY" in signal and price < swing_high < tp1:
        print(symbol, "Entry block: swing high resistance dey before TP1", fmt(swing_high))
        signal = None
    if signal and "SELL" in signal and tp1 < swing_low < price:
        print(symbol, "Entry block: swing low support dey before TP1", fmt(swing_low))
        signal = None
    if signal:
        blocked_news = news_block(symbol)
        if blocked_news:
            print(symbol, "News block:", blocked_news)
            signal = None
    if signal:
        trade = place_trade(symbol, signal, sl, tp1, score)
        if isinstance(trade, dict) and trade.get("skipped"):
            print(symbol, "Trade skipped:", trade.get("skipped"))
            signal = None
        else:
            send_telegram(f"{signal} - FOREX SIGNAL\n\nPair: {symbol}\nTimeframe: 15 Minutes\nConfirmation: 4H + 1H + 5M + SMC\nStrength: {score}/10\n📰 News: Clear, no high-impact news near\n\nEntry: {fmt(price)}\nStop Loss: {fmt(sl)}\nTake Profit 1: {fmt(tp1)}\nTake Profit 2: {fmt(tp2)}\n\nRSI: {rsi_value:.1f}\nADX: {adx_value:.1f}\n\n⚠️ No signal is 100% sure. Use proper risk management.")
    if signal:
        break
