import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
import yfinance as yf

st.set_page_config(page_title="Buy Signal Helper", layout="centered")


# ---------- Data + indicators ----------
@st.cache_data(ttl=300)
def get_data(symbol):
    df = yf.download(symbol, period="6mo", interval="1d",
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
    d = c.diff()
    gain = d.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-d.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    df["RSI"] = 100 - 100 / (1 + gain / loss.replace(0, np.nan))
    e12 = c.ewm(span=12, adjust=False).mean()
    e26 = c.ewm(span=26, adjust=False).mean()
    df["MACD"] = e12 - e26
    df["MACD_SIG"] = df["MACD"].ewm(span=9, adjust=False).mean()
    tr = pd.concat([df["High"] - df["Low"],
                    (df["High"] - c.shift()).abs(),
                    (df["Low"] - c.shift()).abs()], axis=1).max(axis=1)
    df["ATR"] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    df["VOL_AVG"] = df["Volume"].rolling(20).mean()
    return df


def analyse(df, capital, risk_pct):
    last = df.iloc[-1]
    score, reasons = 0, []
    if last.Close > last.EMA20 > last.EMA50:
        score += 1; reasons.append("✅ Uptrend che (price EMA20 ane EMA50 thi upar)")
    else:
        reasons.append("❌ Uptrend nathi")
    if last.Close < last.EMA50:
        score -= 1; reasons.append("⚠️ Price EMA50 ni niche che (kamjor)")
    if last.MACD > last.MACD_SIG:
        score += 1; reasons.append("✅ MACD bullish")
    else:
        reasons.append("❌ MACD bearish")
    if 40 < last.RSI < 65:
        score += 1; reasons.append(f"✅ RSI sari zone ma ({last.RSI:.0f})")
    elif last.RSI >= 70:
        score -= 1; reasons.append(f"⚠️ RSI bahu vadhi gayo ({last.RSI:.0f}), mehngu che")
    else:
        reasons.append(f"➖ RSI {last.RSI:.0f}")
    if last.Volume > last.VOL_AVG:
        score += 1; reasons.append("✅ Volume vadhu che")
    else:
        reasons.append("➖ Volume ochu che")

    price = float(last.Close)
    atr = float(last.ATR)
    if score >= 3:
        verdict, buy_at = "BUY", price
    elif score == 2:
        verdict, buy_at = "WAIT", float(last.EMA20)  # pullback ni raah juo
    else:
        verdict, buy_at = "AVOID", None

    out = {"verdict": verdict, "score": score, "reasons": reasons,
           "price": price, "buy_at": buy_at, "sl": None, "target": None, "qty": 0}
    if buy_at:
        sl = buy_at - 1.5 * atr
        target = buy_at + 3.0 * atr
        risk_amt = capital * risk_pct / 100
        qty = int(min(risk_amt / max(buy_at - sl, 0.01), capital // buy_at))
        out.update(sl=sl, target=target, qty=max(qty, 0))
    return out


# ---------- UI ----------
st.title("📈 Buy Signal Helper")
st.caption("Aa app sirf salah aape che, order nathi karti. Financial advice nathi.")

with st.sidebar:
    capital = st.number_input("Tamaru capital (₹)", 1000, 100000000, 100000, 1000)
    risk_pct = st.slider("Ek trade ma max loss (% of capital)", 0.5, 3.0, 1.0, 0.5)
    wl = st.text_area("Watchlist (comma thi alag karo)",
                      "RELIANCE.NS, TCS.NS, INFY.NS, HDFCBANK.NS, ICICIBANK.NS, SBIN.NS")
    if st.button("🔄 Refresh"):
        st.cache_data.clear()
        st.rerun()

symbols = [s.strip().upper() for s in wl.split(",") if s.strip()]
results = {}
for s in symbols:
    df = get_data(s)
    if df.empty or len(df) < 60:
        continue
    df = add_indicators(df)
    results[s] = (df, analyse(df, capital, risk_pct))

if not results:
    st.error("Data na madyo. Symbol check karo (NSE mate .NS lagavo, jem ke TCS.NS).")
    st.stop()

tab1, tab2 = st.tabs(["📋 Badhi stocks", "🔍 Ek stock detail"])

icon = {"BUY": "🟢", "WAIT": "🟡", "AVOID": "🔴"}

with tab1:
    rows = []
    for s, (df, r) in results.items():
        rows.append({
            "Stock": s.replace(".NS", ""),
            "Signal": f"{icon[r['verdict']]} {r['verdict']}",
            "Bhav ₹": round(r["price"], 2),
            "Buy ₹": round(r["buy_at"], 2) if r["buy_at"] else "-",
            "Stop-loss ₹": round(r["sl"], 2) if r["sl"] else "-",
            "Target ₹": round(r["target"], 2) if r["target"] else "-",
            "Qty": r["qty"] if r["buy_at"] else "-",
        })
    order = {"🟢 BUY": 0, "🟡 WAIT": 1, "🔴 AVOID": 2}
    rows.sort(key=lambda x: order[x["Signal"]])
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    st.caption("BUY = aaje levu thik. WAIT = bhav EMA20 sudhi niche aave tyare. AVOID = abhi nahi.")

with tab2:
    s = st.selectbox("Stock pasand karo", list(results.keys()))
    custom = st.text_input("Bijo koi symbol (optional)", "").upper().strip()
    if custom:
        cdf = get_data(custom)
        if cdf.empty or len(cdf) < 60:
            st.error("Aa symbol no data na madyo.")
            st.stop()
        cdf = add_indicators(cdf)
        df, r = cdf, analyse(cdf, capital, risk_pct)
        s = custom
    else:
        df, r = results[s]

    st.header(f"{icon[r['verdict']]} {r['verdict']}  ({r['score']}/4)")
    if r["verdict"] == "BUY":
        st.success(f"Aaje ₹{r['buy_at']:,.2f} aaspas kharidi shako.")
    elif r["verdict"] == "WAIT":
        st.warning(f"Abhi jaldi nahi. Bhav ₹{r['buy_at']:,.2f} (EMA20) sudhi niche aave tyare juo.")
    else:
        st.error("Abhi aa stock ma na pado.")

    c1, c2, c3 = st.columns(3)
    c1.metric("Bhav", f"₹{r['price']:,.2f}")
    if r["buy_at"]:
        c2.metric("Stop-loss", f"₹{r['sl']:,.2f}")
        c3.metric("Target", f"₹{r['target']:,.2f}")
        st.info(f"Capital ₹{capital:,.0f} ane {risk_pct}% risk pramane: "
                f"**{r['qty']} shares** levay. Stop-loss lage to max loss "
                f"~₹{r['qty'] * (r['buy_at'] - r['sl']):,.0f}.")

    st.subheader("Kem aavu signal?")
    for x in r["reasons"]:
        st.write(x)

    d = df.tail(90)
    fig = go.Figure()
    fig.add_trace(go.Candlestick(x=d.index, open=d.Open, high=d.High,
                                 low=d.Low, close=d.Close, name="Price"))
    fig.add_trace(go.Scatter(x=d.index, y=d.EMA20, name="EMA20"))
    fig.add_trace(go.Scatter(x=d.index, y=d.EMA50, name="EMA50"))
    if r["sl"]:
        fig.add_hline(y=r["sl"], line_dash="dash", line_color="red")
        fig.add_hline(y=r["target"], line_dash="dash", line_color="green")
    fig.update_layout(height=380, xaxis_rangeslider_visible=False, dragmode=False,
                      legend=dict(orientation="h", y=-0.15),
                      margin=dict(l=0, r=0, t=10, b=0))
    fig.update_xaxes(fixedrange=True)
    fig.update_yaxes(fixedrange=True)
    st.plotly_chart(fig, use_container_width=True,
                    config={"displayModeBar": False, "scrollZoom": False})

st.divider()
st.caption("Signal indicators par based che, 100% sahi nathi. Trade karti vakhte stop-loss jarur lagavo.")
