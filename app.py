import csv
import json
import os
import sys
import threading
import time
from datetime import datetime
from flask import Flask, Response, render_template_string
import numpy as np
import pandas as pd
from pybit.unified_trading import HTTP
from ta.volatility import AverageTrueRange

# ==========================================
# 0. WEB TERMINAL BUFFER & LOGGING
# ==========================================
log_buffer = []
max_log_lines = 100  # Ekran üçin iň sonky 100 setir log


class WebLogger:

    def __init__(self):
        self.terminal = sys.stdout

    def write(self, message):
        self.terminal.write(message)
        if message.strip():
            now = datetime.now().strftime("%H:%M:%S")
            # Setirleri saklamak
            log_buffer.append(f"[{now}] {message.strip()}")
            if len(log_buffer) > max_log_lines:
                log_buffer.pop(0)

    def flush(self):
        self.terminal.flush()


sys.stdout = WebLogger()

# ==========================================
# 1. FLASK WEB SERVER (TERMINAL DASHBOARD)
# ==========================================
app = Flask(__name__)

HTML_TEMPLATE = """
<!DOCTYPE html>
<html lang="tk">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>SMC Trading Bot - Live Terminal</title>
    <style>
        body {
            background-color: #0d1117;
            color: #c9d1d9;
            font-family: 'Courier New', Courier, monospace;
            padding: 20px;
            margin: 0;
        }
        .header {
            background: #161b22;
            padding: 15px 20px;
            border-radius: 6px;
            border: 1px solid #30363d;
            margin-bottom: 20px;
        }
        h2 { color: #58a6ff; margin: 0 0 10px 0; font-size: 20px; }
        .status-badge {
            display: inline-block;
            background: #238636;
            color: white;
            padding: 3px 8px;
            border-radius: 4px;
            font-size: 12px;
            font-weight: bold;
        }
        #terminal {
            background-color: #010409;
            border: 1px solid #30363d;
            border-radius: 6px;
            padding: 15px;
            height: 70vh;
            overflow-y: auto;
            white-space: pre-wrap;
            font-size: 13px;
            line-height: 1.5;
            box-shadow: inset 0 0 10px rgba(0,0,0,0.8);
        }
        .log-line { margin-bottom: 4px; border-bottom: 1px solid #161b22; padding-bottom: 2px; }
        .highlight-green { color: #3fb950; font-weight: bold; }
        .highlight-red { color: #f85149; font-weight: bold; }
        .highlight-yellow { color: #d29922; }
        .highlight-blue { color: #58a6ff; }
    </style>
</head>
<body>
    <div class="header">
        <h2>🚀 DOGEUSDT SMC Multi-Timeframe Bot (20X)</h2>
        <div>Status: <span class="status-badge">RUNNING / LIVE LOGS</span></div>
    </div>
    
    <div id="terminal"></div>

    <script>
        function fetchLogs() {
            fetch('/api/logs')
                .then(response => response.json())
                .then(data => {
                    const term = document.getElementById('terminal');
                    term.innerHTML = '';
                    data.logs.forEach(line => {
                        let div = document.createElement('div');
                        div.className = 'log-line';
                        
                        // Terminal reňkleri
                        if (line.includes('BUY') || line.includes('BULLISH') || line.includes('OPENED')) {
                            div.innerHTML = `<span class="highlight-green">${line}</span>`;
                        } else if (line.includes('SELL') || line.includes('BEARISH') || line.includes('ÝAPYLDY')) {
                            div.innerHTML = `<span class="highlight-red">${line}</span>`;
                        } else if (line.includes('ÄDIM') || line.includes('BAHA:')) {
                            div.innerHTML = `<span class="highlight-blue">${line}</span>`;
                        } else if (line.includes('IN LONG') || line.includes('IN SHORT')) {
                            div.innerHTML = `<span class="highlight-yellow">${line}</span>`;
                        } else {
                            div.textContent = line;
                        }
                        term.appendChild(div);
                    });
                    term.scrollTop = term.scrollHeight;
                })
                .catch(err => console.error("Logs update error:", err));
        }

        setInterval(fetchLogs, 3000);
        fetchLogs();
    </script>
</body>
</html>
"""


@app.route("/")
def index():
    return render_template_string(HTML_TEMPLATE)


@app.route("/api/logs")
def get_logs():
    return {"logs": log_buffer}


def run_flask():
    port = int(os.environ.get("PORT", 10000))
    app.run(host="0.0.0.0", port=port)


flask_thread = threading.Thread(target=run_flask)
flask_thread.daemon = True
flask_thread.start()

# ==========================================
# 2. API WE SAZLAMALAR (DOGEUSDT Futures 20X)
# ==========================================
API_KEY = os.environ.get("BYBIT_API_KEY", "wambH6rqNILcWnDPdq")
API_SECRET = os.environ.get("BYBIT_API_SECRET", "VFrw9sdY4ngQVHczpxhqEGyQLWDOBpeWaH51")

USE_TESTNET = False
SYMBOL = "DOGEUSDT"
CATEGORY = "linear"
LEVERAGE = "20"

JSON_FILE = "position_state.json"
CSV_FILE = "trades_history.csv"

session = HTTP(
    testnet=USE_TESTNET,
    api_key=API_KEY,
    api_secret=API_SECRET,
    domain="bytick",
    recv_window=20000,
    timeout=15,
)

# Leweraj sazlamasy
try:
    session.set_leverage(
        category=CATEGORY,
        symbol=SYMBOL,
        buyLeverage=LEVERAGE,
        sellLeverage=LEVERAGE,
    )
except Exception:
    pass

in_position = False
position_type = None  # "LONG" ýa-da "SHORT"
entry_price = 0.0
stop_loss_price = 0.0
take_profit_price = 0.0


# ==========================================
# 3. LOG WE STATE MEHANIZMLERI
# ==========================================
def init_csv_file():
    if not os.path.exists(CSV_FILE):
        try:
            with open(CSV_FILE, mode="w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(
                    [
                        "Sene/Wagt",
                        "Pair",
                        "Görnüşi",
                        "Giriş Bahasy",
                        "Çykyş Bahasy",
                        "P/L (%)",
                        "Peýda (USDT)",
                        "Sebäbi",
                    ]
                )
        except Exception as e:
            print(f"CSV döretmekde ýalňyşlyk: {e}")


def log_trade_to_csv(symbol, pos_type, entry_p, exit_p, profit_pct, profit_usdt, reason):
    init_csv_file()
    now_str = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with open(CSV_FILE, mode="a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            writer.writerow(
                [
                    now_str,
                    symbol,
                    pos_type,
                    f"{entry_p:.5f}",
                    f"{exit_p:.5f}",
                    f"{profit_pct:.2f}%",
                    f"{profit_usdt:.2f}",
                    reason,
                ]
            )
        print(f"[LOG] Zdelka taryhy {CSV_FILE} faýlyna ýazyldy.")
    except Exception as e:
        print(f"CSV ýazgy ýalňyşlygy: {e}")


def save_position_to_json():
    data = {
        "in_position": in_position,
        "position_type": position_type,
        "entry_price": entry_price,
        "stop_loss_price": stop_loss_price,
        "take_profit_price": take_profit_price,
    }
    try:
        with open(JSON_FILE, "w") as f:
            json.dump(data, f, indent=4)
    except Exception as e:
        print(f"JSON ýazgy ýalňyşlygy: {e}")


def load_position_from_json():
    global in_position, position_type, entry_price, stop_loss_price, take_profit_price
    if os.path.exists(JSON_FILE):
        try:
            with open(JSON_FILE, "r") as f:
                data = json.load(f)
                in_position = data.get("in_position", False)
                position_type = data.get("position_type", None)
                entry_price = data.get("entry_price", 0.0)
                stop_loss_price = data.get("stop_loss_price", 0.0)
                take_profit_price = data.get("take_profit_price", 0.0)
                if in_position:
                    print(
                        f"[INFO] Faýldan dikeldildi: {position_type} Entry: ${entry_price}"
                    )
        except Exception as e:
            print(f"JSON okamakda ýalňyşlyk: {e}")


def check_real_position():
    global in_position, position_type, entry_price, stop_loss_price, take_profit_price
    try:
        res = session.get_positions(category=CATEGORY, symbol=SYMBOL)
        pos_list = res["result"]["list"]
        for p in pos_list:
            size = float(p["size"])
            if size > 0:
                in_position = True
                position_type = "LONG" if p["side"] == "Buy" else "SHORT"
                entry_price = float(p["avgPrice"])
                stop_loss_price = float(p.get("stopLoss", 0.0))
                take_profit_price = float(p.get("takeProfit", 0.0))
                save_position_to_json()
                return True

        if in_position:
            in_position = False
            position_type = None
            entry_price = 0.0
            stop_loss_price = 0.0
            take_profit_price = 0.0
            save_position_to_json()

        return False
    except Exception as e:
        print(f"[BYTICK BIRIKME ÝALŇYŞLYGY] Pozisiýa barlanyp bilinmedi: {e}")
        return in_position


# ==========================================
# 4. ADVANCED SMC ENGINE (HTF + LTF Structure) - Oňki Logika
# ==========================================
def fetch_klines(interval, limit=200):
    response = session.get_kline(
        category=CATEGORY, symbol=SYMBOL, interval=interval, limit=limit
    )
    df = pd.DataFrame(
        response["result"]["list"],
        columns=[
            "timestamp",
            "open",
            "high",
            "low",
            "close",
            "volume",
            "turnover",
        ],
    )
    df[["open", "high", "low", "close", "volume"]] = df[
        ["open", "high", "low", "close", "volume"]
    ].astype(float)
    df = df.sort_values("timestamp", ascending=True).reset_index(drop=True)
    return df


def analyze_smc_setup():
    try:
        # 1. High Timeframe (1H Trend)
        df_1h = fetch_klines(interval="60", limit=50)
        htf_sma = df_1h["close"].rolling(20).mean().iloc[-1]
        htf_trend = "BULLISH" if df_1h["close"].iloc[-1] > htf_sma else "BEARISH"

        # 2. LTF (5M Analiz)
        df = fetch_klines(interval="5", limit=200)
        current_price = df["close"].iloc[-1]

        # ATR
        df["atr"] = AverageTrueRange(
            high=df["high"], low=df["low"], close=df["close"], window=14
        ).average_true_range()
        atr = df["atr"].iloc[-1]

        # Volume confirmation
        df["vol_sma"] = df["volume"].rolling(window=20).mean()
        high_volume = df["volume"].iloc[-1] > df["vol_sma"].iloc[-1]

        # Fractal Swing High / Low (5 candles window)
        swing_highs = df["high"][
            (df["high"] > df["high"].shift(1))
            & (df["high"] > df["high"].shift(2))
            & (df["high"] > df["high"].shift(-1))
            & (df["high"] > df["high"].shift(-2))
        ]
        swing_lows = df["low"][
            (df["low"] < df["low"].shift(1))
            & (df["low"] < df["low"].shift(2))
            & (df["low"] < df["low"].shift(-1))
            & (df["low"] < df["low"].shift(-2))
        ]

        last_swing_high = (
            swing_highs.iloc[-1]
            if len(swing_highs) > 0
            else df["high"].iloc[-30:-5].max()
        )
        last_swing_low = (
            swing_lows.iloc[-1]
            if len(swing_lows) > 0
            else df["low"].iloc[-30:-5].min()
        )

        # BOS (Break of Structure)
        bos_bullish = current_price > last_swing_high
        bos_bearish = current_price < last_swing_low

        # FVG (Fair Value Gap)
        fvg_bullish = df["low"].iloc[-1] > df["high"].iloc[-3]
        fvg_bearish = df["high"].iloc[-1] < df["low"].iloc[-3]

        # Order Block Confirmation
        ob_bullish = (df["close"].iloc[-2] < df["open"].iloc[-2]) and (
            df["close"].iloc[-1] > df["open"].iloc[-1]
        )
        ob_bearish = (df["close"].iloc[-2] > df["open"].iloc[-2]) and (
            df["close"].iloc[-1] < df["open"].iloc[-1]
        )

        # Signallar
        long_signal = (
            bos_bullish
            and (fvg_bullish or ob_bullish)
            and high_volume
            and htf_trend == "BULLISH"
        )
        short_signal = (
            bos_bearish
            and (fvg_bearish or ob_bearish)
            and high_volume
            and htf_trend == "BEARISH"
        )

        analysis_details = {
            "htf_trend": htf_trend,
            "swing_high": last_swing_high,
            "swing_low": last_swing_low,
            "bos_bull": bos_bullish,
            "bos_bear": bos_bearish,
            "fvg_bull": fvg_bullish,
            "fvg_bear": fvg_bearish,
            "ob_bull": ob_bullish,
            "ob_bear": ob_bearish,
            "high_vol": high_volume,
        }

        state = (
            "SMC BULLISH ENTRY"
            if long_signal
            else ("SMC BEARISH ENTRY" if short_signal else "SETUP YOK / GARASYYAR")
        )

        return (
            current_price,
            atr,
            long_signal,
            short_signal,
            state,
            analysis_details,
        )

    except Exception as e:
        print(f"[SMC ANALIZ ÝALŇYŞLYGY]: {e}")
        return None, None, False, False, "ERROR", {}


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


def calculate_smc_sl_tp(current_price, atr, side):
    sl_distance = 1.2 * atr
    tp_distance = 2.5 * atr

    if side == "Buy":
        sl = round(current_price - sl_distance, 5)
        tp = round(current_price + tp_distance, 5)
    else:
        sl = round(current_price + sl_distance, 5)
        tp = round(current_price - tp_distance, 5)

    return sl, tp


def set_position_sl_tp(side, sl, tp):
    try:
        session.set_trading_stop(
            category=CATEGORY,
            symbol=SYMBOL,
            takeProfit=str(tp),
            stopLoss=str(sl),
            tpTriggerBy="LastPrice",
            slTriggerBy="LastPrice",
            tpslMode="Full",
            positionIdx=0,
        )
        print(f"[SL/TP SET] 20X Leweraj SL: ${sl} | TP: ${tp} bellenildi.")
    except Exception as e:
        print(f"[SL/TP ÝALŇYŞLYGY] Set Trading Stop şowsuz boldy: {e}")


def open_position(current_price, atr, side):
    global in_position, position_type, entry_price, stop_loss_price, take_profit_price

    usdt_bal = get_usdt_balance()
    print(f"[BALANS] Balansyňyz: ${usdt_bal:.2f} USDT")

    if usdt_bal < 0.5:
        print(f"[ÝALŇYŞLYK] Ýeterlik balans ýok: ${usdt_bal:.2f} USDT")
        return

    trade_margin = usdt_bal * 0.20
    position_value_usd = trade_margin * int(LEVERAGE)

    MIN_ORDER_VALUE_USD = 5.5
    if position_value_usd < MIN_ORDER_VALUE_USD:
        position_value_usd = MIN_ORDER_VALUE_USD

    doge_qty = int(position_value_usd / current_price)
    sl, tp = calculate_smc_sl_tp(current_price, atr, side)
    pos_title = "LONG" if side == "Buy" else "SHORT"

    try:
        session.place_order(
            category=CATEGORY,
            symbol=SYMBOL,
            side=side,
            orderType="Market",
            qty=str(doge_qty),
            timeInForce="GoodTillCancel",
        )

        time.sleep(1)
        set_position_sl_tp(side, sl, tp)

        in_position = True
        position_type = pos_title
        entry_price = current_price
        stop_loss_price = sl
        take_profit_price = tp

        save_position_to_json()

        print(
            f"[>>> {SYMBOL} SMC {position_type} ORDER OPENED ({LEVERAGE}X) <<<]"
        )
        print(f"Entry: ${current_price:.5f} | Qty: {doge_qty} DOGE")
        print(f"SL: ${stop_loss_price:.5f} | TP: ${take_profit_price:.5f}")

    except Exception as e:
        print(f"Pozisiýa açmakda ýalňyşlyk: {e}")


def close_position(current_price, reason="SMC Invalidation"):
    global in_position, position_type, entry_price, stop_loss_price, take_profit_price
    try:
        res = session.get_positions(category=CATEGORY, symbol=SYMBOL)
        list_pos = res["result"]["list"]
        for p in list_pos:
            size = float(p["size"])
            if size > 0:
                close_side = "Sell" if position_type == "LONG" else "Buy"
                session.place_order(
                    category=CATEGORY,
                    symbol=SYMBOL,
                    side=close_side,
                    orderType="Market",
                    qty=str(size),
                    reduceOnly=True,
                )

                lev_num = int(LEVERAGE)
                if position_type == "LONG":
                    profit_pct = (
                        (current_price - entry_price) / entry_price
                    ) * 100 * lev_num
                else:
                    profit_pct = (
                        (entry_price - current_price) / entry_price
                    ) * 100 * lev_num

                usdt_bal = get_usdt_balance()
                margin_used = usdt_bal * 0.20
                profit_usdt = margin_used * (profit_pct / 100)

                print(f"[>>> {SYMBOL} {position_type} POZISIÝA ÝAPYLDY <<<]")
                print(
                    f"Sebäbi: {reason} | Exit: ${current_price:.5f} | P/L: {profit_pct:.2f}% ({profit_usdt:.2f} USDT)"
                )

                log_trade_to_csv(
                    SYMBOL,
                    position_type,
                    entry_price,
                    current_price,
                    profit_pct,
                    profit_usdt,
                    reason,
                )

                in_position = False
                position_type = None
                entry_price = 0.0
                stop_loss_price = 0.0
                take_profit_price = 0.0

                save_position_to_json()
    except Exception as e:
        print(f"Pozisiýany ýapmakda ýalňyşlyk: {e}")


# ==========================================
# 5. MAIN BOT LOOP
# ==========================================
if __name__ == "__main__":
    print(f"=========================================================")
    print(f"   {SYMBOL} SMC Multi-Timeframe Engine (20X LEVERAGE)")
    print(f"=========================================================\n")

    init_csv_file()
    load_position_from_json()

    step = 1
    while True:
        try:
            check_real_position()

            (
                current_price,
                atr,
                long_signal,
                short_signal,
                state,
                details,
            ) = analyze_smc_setup()

            if current_price is None:
                time.sleep(5)
                continue

            lev_num = int(LEVERAGE)
            if in_position:
                if position_type == "LONG":
                    profit_pct = (
                        (current_price - entry_price) / entry_price
                    ) * 100 * lev_num
                else:
                    profit_pct = (
                        (entry_price - current_price) / entry_price
                    ) * 100 * lev_num
                pos_info = f"IN {position_type} | Entry: ${entry_price:.5f} | SL: ${stop_loss_price:.5f} | TP: ${take_profit_price:.5f} | P/L: {profit_pct:.2f}%"
            else:
                pos_info = "DISCIPLINED WAIT"

            print(
                f"--- [ ÄDIM #{step} | {datetime.now().strftime('%H:%M:%S')} ] ---"
            )
            print(f"BAHA: ${current_price:.5f} | STATUS: {state}")
            print(
                f"1H Trend: {details.get('htf_trend')} | ATR: {atr:.5f} | Vol High: {details.get('high_vol')}"
            )
            print(
                f"Swing High: ${details.get('swing_high'):.5f} | Swing Low: ${details.get('swing_low'):.5f}"
            )
            print(
                f"Bullish -> BOS: {details.get('bos_bull')} | FVG: {details.get('fvg_bull')} | OB: {details.get('ob_bull')}"
            )
            print(
                f"Bearish -> BOS: {details.get('bos_bear')} | FVG: {details.get('fvg_bear')} | OB: {details.get('ob_bear')}"
            )
            print(f"Pozisiýa Ýagdaýy: {pos_info}\n")

            if not in_position:
                if long_signal:
                    open_position(current_price, atr, side="Buy")
                elif short_signal:
                    open_position(current_price, atr, side="Sell")

            elif in_position:
                if position_type == "LONG" and short_signal:
                    close_position(
                        current_price, reason="SMC Bearish Structure Shift"
                    )
                elif position_type == "SHORT" and long_signal:
                    close_position(
                        current_price, reason="SMC Bullish Structure Shift"
                    )

            step += 1
            time.sleep(10)

        except Exception as e:
            print(f"Sikl ýalňyşlygy: {e}")
            time.sleep(5)