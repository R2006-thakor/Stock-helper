import json
import os
from datetime import date, datetime

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="Smart Stock Helper", layout="centered")
STATE_FILE = "paper_state.json"


# ---------- State (paper trading) ----------
def load_state():
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE) as f:
            return json.load(f)
    return {"cash": 100000.0, "start_cash": 100000.0, "positions": [], "history": []}


def save_state(s):
    with open(STATE_FILE, "w") as f:
        json.dump(s, f, indent=2)


state = load_state()


# ---------- Data + indicators ----------
@st.cache_data(ttl=60)
def get_data(symbol, period="6mo", interval="1d"):
    df = yf.download(symbol, period=period, interval=interval,
                     progress=False, auto_adjust=True)
    if df is None or df.empty:
        return pd.DataFrame()
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    return df.dropna()


def add_indicators(df):
    df = df.copy()
    c = df["Close"]
    df["EMA20"] = c.ewm(span=20, adjust=False).mean()
    df["EMA50"] = c.ewm(span=50, adjust=False).mean()
    delta = c.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    df["RSI"] = 100 - 100 / (1 + rs)
    ema12 = c.ewm(span=12, adjust=False).mean()
    ema26 = c.ewm(span=26, adjust=False).mean()
    df["MACD"] = ema12 - ema26
    df["MACD_SIG"] = df["MACD"].ewm(span=9, adjust=False).mean()
    tr = pd.concat([
        df["High"] - df["Low"],
        (df["High"] - c.shift()).abs(),
        (df["Low"] - c.shift()).abs(),
    ], axis=1).max(axis=1)
    df["ATR"] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    df["VOL_AVG"] = df["Volume"].rolling(20).mean()
    return df


def analyse(df):
    last = df.iloc[-1]
    score, reasons = 0, []
    if last.Close > last.EMA20 > last.EMA50:
        score += 1; reasons.append("✅ Uptrend (Price > EMA20 > EMA50)")
    else:
        reasons.append("❌ Uptrend nathi")
    if last.Close < last.EMA50:
        score -= 1; reasons.append("⚠️ Price EMA50 ni niche che")
    if last.MACD > last.MACD_SIG:
        score += 1; reasons.append("✅ MACD bullish")
    else:
        reasons.append("❌ MACD bearish")
    if 40 < last.RSI < 65:
        score += 1; reasons.append(f"✅ RSI sari zone ma ({last.RSI:.0f})")
    elif last.RSI >= 70:
        score -= 1; reasons.append(f"⚠️ RSI overbought ({last.RSI:.0f})")
    else:
        reasons.append(f"➖ RSI {last.RSI:.0f}")
    if last.Volume > last.VOL_AVG:
        score += 1; reasons.append("✅ Volume average karta vadhu")
    else:
        reasons.append("➖ Volume ochu")

    if score >= 3:
        sig = "BUY"
    elif score == 2:
        sig = "WAIT"
    else:
        sig = "AVOID"
    entry = float(last.Close)
    atr = float(last.ATR)
    sl = entry - 1.5 * atr
    target = entry + 3.0 * atr
    return sig, score, reasons, entry, sl, target


def last_price(symbol):
    df = get_data(symbol, "5d", "1d")
    return float(df["Close"].iloc[-1]) if not df.empty else None


def today_realised_pnl():
    today = date.today().isoformat()
    return sum(h["pnl"] for h in state["history"] if h["date"] == today)


# ---------- Sidebar ----------
st.sidebar.title("⚙️ Settings")
symbol = st.sidebar.text_input("Stock symbol (NSE: RELIANCE.NS)", "RELIANCE.NS").upper().strip()
risk_pct = st.sidebar.slider("Per trade risk (% of capital)", 0.5, 3.0, 1.0, 0.5)
daily_loss_limit = st.sidebar.number_input("Daily loss limit (₹)", 100, 100000, 2000, 100)
if st.sidebar.button("🔄 Refresh data"):
    st.cache_data.clear()
    st.rerun()
if st.sidebar.button("🗑️ Reset paper account"):
    state = {"cash": 100000.0, "start_cash": 100000.0, "positions": [], "history": []}
    save_state(state)
    st.rerun()
st.sidebar.caption("Paper trading mode: nakli paisa. Aa financial advice nathi.")

st.title("📈 Smart Stock Helper")

# ---------- Analysis ----------
df = get_data(symbol)
if df.empty or len(df) < 60:
    st.error("Data na madyo. Symbol check karo (jem ke TCS.NS, INFY.NS).")
    st.stop()
df = add_indicators(df)
sig, score, reasons, entry, sl, target = analyse(df)

col1, col2 = st.columns([2, 1])
with col1:
    fig = go.Figure()
    fig.add_trace(go.Candlestick(x=df.index, open=df.Open, high=df.High,
                                 low=df.Low, close=df.Close, name="Price"))
    fig.add_trace(go.Scatter(x=df.index, y=df.EMA20, name="EMA20"))
    fig.add_trace(go.Scatter(x=df.index, y=df.EMA50, name="EMA50"))
    fig.update_layout(height=430, xaxis_rangeslider_visible=False,
                      margin=dict(l=0, r=0, t=10, b=0))
    st.plotly_chart(fig, use_container_width=True)

with col2:
    colour = {"BUY": "🟢", "WAIT": "🟡", "AVOID": "🔴"}[sig]
    st.subheader(f"{colour} Signal: {sig}  (score {score}/4)")
    for r in reasons:
        st.write(r)
    st.metric("Entry (current)", f"₹{entry:,.2f}")
    st.metric("Stop-loss", f"₹{sl:,.2f}", f"-{(entry - sl) / entry * 100:.1f}%")
    st.metric("Target", f"₹{target:,.2f}", f"+{(target - entry) / entry * 100:.1f}%")

# ---------- Risk calculator + Buy ----------
st.divider()
st.subheader("🛒 One-click Buy (Paper)")
risk_amount = state["cash"] * risk_pct / 100
per_share_risk = max(entry - sl, 0.01)
qty = int(min(risk_amount / per_share_risk, state["cash"] // entry))
st.write(f"Risk amount: ₹{risk_amount:,.0f}  |  Quantity: **{qty} shares**  |  "
         f"Investment: ₹{qty * entry:,.0f}")

blocked = today_realised_pnl() <= -daily_loss_limit
if blocked:
    st.error("🚫 Daily loss limit hit thai gayu. Aaje vadhu trading band.")
if sig != "BUY":
    st.warning("Signal BUY nathi. Jaldi na karo, wait karvu better che.")

if st.button("✅ BUY NOW", type="primary", disabled=(qty < 1 or blocked)):
    cost = qty * entry
    state["cash"] -= cost
    state["positions"].append({
        "symbol": symbol, "qty": qty, "entry": entry, "sl": sl,
        "target": target, "time": datetime.now().strftime("%Y-%m-%d %H:%M"),
    })
    save_state(state)
    st.success(f"{qty} x {symbol} kharidya @ ₹{entry:,.2f}. Stop-loss ₹{sl:,.2f} set.")
    st.rerun()

# ---------- Positions + alerts ----------
st.divider()
st.subheader("📦 Open Positions")


def close_position(pos, price):
    pnl = (price - pos["entry"]) * pos["qty"]
    state["cash"] += price * pos["qty"]
    state["history"].append({
        "date": date.today().isoformat(), "symbol": pos["symbol"],
        "qty": pos["qty"], "entry": pos["entry"], "exit": price, "pnl": pnl,
    })


if not state["positions"]:
    st.info("Koi open position nathi.")
else:
    rows, total_pnl = [], 0.0
    for i, p in enumerate(state["positions"]):
        px = last_price(p["symbol"]) or p["entry"]
        pnl = (px - p["entry"]) * p["qty"]
        total_pnl += pnl
        status = "OK"
        if px <= p["sl"]:
            status = "🚨 STOP-LOSS HIT"
            st.error(f"🚨 {p['symbol']} stop-loss par pahonchyu (₹{px:,.2f}). Exit karo!")
        elif px >= p["target"]:
            status = "🎯 TARGET HIT"
            st.success(f"🎯 {p['symbol']} target par pahonchyu! Profit book karo.")
        elif px <= p["sl"] * 1.01:
            status = "⚠️ SL ni najik"
            st.warning(f"⚠️ {p['symbol']} stop-loss ni najik che.")
        rows.append({"#": i, "Stock": p["symbol"], "Qty": p["qty"],
                     "Entry": round(p["entry"], 2), "Now": round(px, 2),
                     "SL": round(p["sl"], 2), "Target": round(p["target"], 2),
                     "P&L ₹": round(pnl, 2), "Status": status})
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    st.metric("Total open P&L", f"₹{total_pnl:,.2f}")

    if st.button("🚪 EXIT ALL (ek click ma badhu sell)", type="secondary"):
        for p in state["positions"]:
            close_position(p, last_price(p["symbol"]) or p["entry"])
        state["positions"] = []
        save_state(state)
        st.rerun()

# ---------- Account summary ----------
st.divider()
c1, c2, c3 = st.columns(3)
c1.metric("Cash", f"₹{state['cash']:,.0f}")
c2.metric("Aaj nu realised P&L", f"₹{today_realised_pnl():,.0f}")
c3.metric("Total trades", len(state["history"]))
if state["history"]:
    with st.expander("Trade history"):
        st.dataframe(pd.DataFrame(state["history"]), use_container_width=True, hide_index=True)
