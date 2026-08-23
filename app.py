import threading
import time
from flask import Flask, render_template, jsonify
import pandas as pd
from pybit.unified_trading import HTTP
from ta.momentum import RSIIndicator
from ta.trend import EMAIndicator
from ta.volatility import AverageTrueRange

app = Flask(__name__)

# ==========================================
# API WE SAZLAMALAR (DOGEUSDT Futures)
# ==========================================
API_KEY = "wambH6rqNILcWnDPdq"
API_SECRET = "VFrw9sdY4ngQVHczpxhqEGyQLWDOBpeWaH51"

USE_TESTNET = False
SYMBOL = "DOGEUSDT"
CATEGORY = "linear"

session = HTTP(
    testnet=USE_TESTNET,
    api_key=API_KEY,
    api_secret=API_SECRET,
    domain="bytick",
    timeout=10,
)

try:
    session.set_leverage(
        category=CATEGORY, symbol=SYMBOL, buyLeverage="10", sellLeverage="10"
    )
except Exception:
    pass

# Global maglumat saklaýjylar (Web interfeýs üçin)
bot_status = {
    "symbol": SYMBOL,
    "current_price": 0.0,
    "rsi": 0.0,
    "state": "GARAŞYLÝAR",
    "in_position": False,
    "position_type": None,
    "entry_price": 0.0,
    "stop_loss": 0.0,
    "take_profit": 0.0,
    "pnl_pct": 0.0,
    "trades_history": [],  # Ýapylan sdelkalar
}


def analyze_market():
    """Gowulandyrylan Analiz: EMA 9/21, EMA 200 (Trend), RSI, Volume, ATR."""
    response = session.get_kline(
        category=CATEGORY, symbol=SYMBOL, interval="3", limit=200
    )
    df = pd.DataFrame(response["result"]["list"]).iloc[:, :6]
    df.columns = ["timestamp", "open", "high", "low", "close", "volume"]
    df[["open", "high", "low", "close", "volume"]] = df[
        ["open", "high", "low", "close", "volume"]
    ].astype(float)
    df = df.iloc[::-1].reset_index(drop=True)

    current_price = df["close"].iloc[-1]
    current_volume = df["volume"].iloc[-1]
    avg_volume = df["volume"].iloc[-20:].mean()

    # Indikatorlar
    rsi = RSIIndicator(close=df["close"], window=14).rsi().iloc[-1]
    ema_fast = (
        EMAIndicator(close=df["close"], window=9).ema_indicator().iloc[-1]
    )
    ema_slow = (
        EMAIndicator(close=df["close"], window=21).ema_indicator().iloc[-1]
    )
    ema_trend = (
        EMAIndicator(close=df["close"], window=200).ema_indicator().iloc[-1]
    )
    atr = (
        AverageTrueRange(
            high=df["high"], low=df["low"], close=df["close"], window=14
        )
        .average_true_range()
        .iloc[-1]
    )

    recent_high = df["high"].iloc[-12:-2].max()
    recent_low = df["low"].iloc[-12:-2].min()

    is_bos_up = current_price > recent_high
    is_bos_down = current_price < recent_low
    prev_close = df["close"].iloc[-2]

    # Trend Filtri (EMA 200 üstünde bolsa diňe LONG, aşagynda SHORT)
    is_main_uptrend = current_price > ema_trend
    is_main_downtrend = current_price < ema_trend

    # Göwrüm Tassyklamasy (Volume Breakout)
    has_volume = current_volume > avg_volume

    is_green_impulse = (current_price > prev_close) and (ema_fast > ema_slow)
    is_red_impulse = (current_price < prev_close) and (ema_fast < ema_slow)

    # Berk Signallar
    long_signal = (
        (is_bos_up or is_green_impulse)
        and (42 <= rsi <= 68)
        and is_main_uptrend
        and has_volume
    )
    short_signal = (
        (is_bos_down or is_red_impulse)
        and (32 <= rsi <= 58)
        and is_main_downtrend
        and has_volume
    )

    state = (
        "STRONG BULLISH (LONG)"
        if long_signal
        else ("STRONG BEARISH (SHORT)" if short_signal else "WAITING")
    )
    return current_price, rsi, atr, long_signal, short_signal, state


def get_usdt_balance():
    try:
        res = session.get_wallet_balance(accountType="UNIFIED", coin="USDT")
        coins = res["result"]["list"][0]["coin"]
        for c in coins:
            if c["coin"] == "USDT":
                return float(c["walletBalance"])
    except Exception:
        pass
    return 0.0


def open_position(current_price, atr, side):
    global bot_status
    usdt_bal = get_usdt_balance()

    if usdt_bal < 0.5:
        return

    trade_margin = usdt_bal * 0.80
    position_value_usd = trade_margin * 10
    doge_qty = int(position_value_usd / current_price)

    if doge_qty < 10:
        doge_qty = 10

    if side == "Buy":
        sl = round(current_price - (1.2 * atr), 5)
        tp = round(current_price + (2.4 * atr), 5)
        pos_title = "LONG"
    else:
        sl = round(current_price + (1.2 * atr), 5)
        tp = round(current_price - (2.4 * atr), 5)
        pos_title = "SHORT"

    try:
        session.place_order(
            category=CATEGORY,
            symbol=SYMBOL,
            side=side,
            orderType="Market",
            qty=str(doge_qty),
            takeProfit=str(tp),
            stopLoss=str(sl),
            timeInForce="GoodTillCancel",
        )

        bot_status["in_position"] = True
        bot_status["position_type"] = pos_title
        bot_status["entry_price"] = current_price
        bot_status["stop_loss"] = sl
        bot_status["take_profit"] = tp
    except Exception as e:
        print(f"Error opening position: {e}")


def close_position(current_price, reason="Signal"):
    global bot_status
    try:
        res = session.get_positions(category=CATEGORY, symbol=SYMBOL)
        list_pos = res["result"]["list"]
        for p in list_pos:
            size = float(p["size"])
            if size > 0:
                close_side = (
                    "Sell" if bot_status["position_type"] == "LONG" else "Buy"
                )
                session.place_order(
                    category=CATEGORY,
                    symbol=SYMBOL,
                    side=close_side,
                    orderType="Market",
                    qty=str(size),
                    reduceOnly=True,
                )

                if bot_status["position_type"] == "LONG":
                    pnl = (
                        (current_price - bot_status["entry_price"])
                        / bot_status["entry_price"]
                    ) * 100 * 10
                else:
                    pnl = (
                        (bot_status["entry_price"] - current_price)
                        / bot_status["entry_price"]
                    ) * 100 * 10

                # Sdelka taryxyna goşmak
                bot_status["trades_history"].insert(
                    0,
                    {
                        "time": time.strftime("%H:%M:%S"),
                        "type": bot_status["position_type"],
                        "entry": bot_status["entry_price"],
                        "exit": current_price,
                        "pnl": round(pnl, 2),
                        "reason": reason,
                    },
                )

                bot_status["in_position"] = False
                bot_status["position_type"] = None
                bot_status["entry_price"] = 0.0
                bot_status["stop_loss"] = 0.0
                bot_status["take_profit"] = 0.0
                bot_status["pnl_pct"] = 0.0
    except Exception as e:
        print(f"Error closing position: {e}")


def bot_loop():
    """Botyň arka fonda bökdençsiz işleýän döwresi."""
    global bot_status
    while True:
        try:
            current_price, rsi, atr, long_signal, short_signal, state = (
                analyze_market()
            )

            bot_status["current_price"] = current_price
            bot_status["rsi"] = round(rsi, 1)
            bot_status["state"] = state

            if bot_status["in_position"]:
                if bot_status["position_type"] == "LONG":
                    pnl = (
                        (current_price - bot_status["entry_price"])
                        / bot_status["entry_price"]
                    ) * 100 * 10
                else:
                    pnl = (
                        (bot_status["entry_price"] - current_price)
                        / bot_status["entry_price"]
                    ) * 100 * 10
                bot_status["pnl_pct"] = round(pnl, 2)

                if (
                    bot_status["position_type"] == "LONG"
                    and short_signal
                ):
                    close_position(current_price, reason="Aşak Trend Signaly")
                elif (
                    bot_status["position_type"] == "SHORT"
                    and long_signal
                ):
                    close_position(
                        current_price, reason="Ýokary Trend Signaly"
                    )

            else:
                if long_signal:
                    open_position(current_price, atr, side="Buy")
                elif short_signal:
                    open_position(current_price, atr, side="Sell")

            time.sleep(3)
        except Exception as e:
            print(f"Loop Exception: {e}")
            time.sleep(3)


# Boty aýratyn Thread hökmünde başlatmak
threading.Thread(target=bot_loop, daemon=True).start()


# ==========================================
# FLASK WEB ROUTELARY
# ==========================================
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/data")
def get_data():
    return jsonify(bot_status)


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)