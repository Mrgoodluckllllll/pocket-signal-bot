import os
import json
import urllib.request
import urllib.parse

BOT_TOKEN = os.environ["BOT_TOKEN"].strip()
TWELVE_API_KEY = os.environ["TWELVE_API_KEY"].strip()
CHAT_ID = "8896025838"

SYMBOLS = ["XAU/USD", "EUR/JPY", "USD/JPY", "GBP/JPY"]


def send_telegram(message):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    data = urllib.parse.urlencode({
        "chat_id": CHAT_ID,
        "text": message
    }).encode()
    urllib.request.urlopen(url, data=data, timeout=20)
    print("Telegram message sent")

def get_prices(symbol):
    params = urllib.parse.urlencode({
        "symbol": symbol,
        "interval": "15min",
        "outputsize": 100,
        "apikey": TWELVE_API_KEY
    })
    url = f"https://api.twelvedata.com/time_series?{params}"
    with urllib.request.urlopen(url, timeout=20) as response:
        data = json.loads(response.read().decode())

    if "values" not in data:
        print(symbol, "TwelveData error:", data)
        return []

    candles = list(reversed(data["values"]))
    return [float(c["close"]) for c in candles]

def ema(prices, period):
    k = 2 / (period + 1)
    value = prices[0]
    for price in prices[1:]:
        value = price * k + value * (1 - k)
    return value

def rsi(prices, period=14):
    gains = []
    losses = []
    for i in range(1, len(prices)):
        change = prices[i] - prices[i - 1]
        gains.append(max(change, 0))
        losses.append(max(-change, 0))

    avg_gain = sum(gains[-period:]) / period
    avg_loss = sum(losses[-period:]) / period

    if avg_loss == 0:
        return 100

    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))

for symbol in SYMBOLS:
    prices = get_prices(symbol)

    if len(prices) < 30:
        print(symbol, "Not enough price data")
        continue

    price = prices[-1]
    ema9 = ema(prices, 9)
    ema21 = ema(prices, 21)
    rsi_value = rsi(prices)
    macd = ema(prices, 12) - ema(prices, 26)
    macd_prev = ema(prices[:-1], 12) - ema(prices[:-1], 26)
    price_text = f"{price:.2f}" if symbol == "XAU/USD" else f"{price:.5f}"

    print(f"{symbol} Price={price_text} EMA9={ema9:.5f} EMA21={ema21:.5f} RSI={rsi_value:.1f}")

    signal = None
    if ema9 > ema21 and 55 <= rsi_value <= 70 and macd > macd_prev:
                signal = "🟢 ⬆️ BUY / UP"
    elif ema9 < ema21 and 30 <= rsi_value <= 45 and macd < macd_prev:
                signal = "🔴 ⬇️ SELL / Down"
    elif ema9 > ema21 and 50 <= rsi_value <= 70:
            signal = "👀 WATCH BUY / UP - No enter yet"
    elif ema9 < ema21 and 30 <= rsi_value <= 50:
            signal = "👀 WATCH SELL / Down - No enter yet"
    if signal:
        signal_key = f"{symbol} {signal}"
        try:
            last_signal = open("last_signal.txt").read().strip()
        except:
            last_signal = ""
        if signal_key == last_signal:
            print(symbol, "Same signal, skip")
            continue
        open("last_signal.txt", "w").write(signal_key)
        send_telegram(
            f"{signal}\n\n"
            f"Pair: {symbol}\n"
            f"Price: {price_text}\n"
            f"Expiry: 15 Minutes\n"
            f"RSI: {rsi_value:.1f}\n\n"
            f"⚠️ No signal is 100% sure. Use small amount first."
        )
        break
    else:
        print(symbol, "No strong signal now")
