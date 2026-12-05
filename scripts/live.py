"""取引時間中の「いまの株価と判定」を作る(約10分おき)。data/live.json に保存する。AIは使わない。

- 指数と候補銘柄の、いまの株価・前日比(Yahoo Finance。日本株は約20分遅れ、米国株はほぼリアルタイム)
- いまの株価で、判定の点数・値動きのサイン・利確と損切りの目安・RSI などを計算し直す
  (財務データは朝に取ったもの = data/market.json を使う)
- 数字から自動で作る短い市況コメント
"""
import datetime as dt
import json
import sys
from pathlib import Path

import pandas as pd
import yfinance as yf

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fetch_data as FD        # 朝の処理と同じ計算を使う(判定の食い違いを防ぐ)
import news as NW              # 市況のニュース見出し(AIに渡す材料)
import signals as SG

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "live.json"
MORNING = ROOT / "data" / "market.json"
JST = dt.timezone(dt.timedelta(hours=9))
# いまの値で計算し直す項目(チャート用の過去の終値などの重いものは入れない)
KEEP = ["price", "prev", "chg", "date", "vol", "r1m", "r3m", "r1y", "ma5", "ma25", "ma75", "ma200v", "ma200",
        "rsi14", "dd", "volx", "liq", "div", "earn", "atr", "tp", "sl", "signs", "rs3m", "tech"]


def word(chg):
    if chg is None:
        return "データなし"
    a = abs(chg)
    if a < 0.3:
        return "ほぼ横ばい"
    return ("大幅に" if a >= 2 else "やや" if a < 1 else "") + ("上昇" if chg > 0 else "下落")


def comment(idx, movers):
    lines = []
    n, s, x, fx = (idx.get(k) for k in ("N225", "SPX", "SOX", "USDJPY"))
    if n:
        lines.append(f"日経平均は{n['price']:,.0f}円で、前日比{n['chg']:+.2f}%と{word(n['chg'])}しています。")
    if s or x:
        parts = ([f"S&P500は{s['chg']:+.2f}%"] if s else []) + ([f"半導体株のSOX指数は{x['chg']:+.2f}%"] if x else [])
        lines.append("米国では" + "、".join(parts) + "です(米国市場が閉まっている時間は、前日の終値)。")
    if fx:
        yen = "円安" if fx["chg"] > 0.15 else "円高" if fx["chg"] < -0.15 else "ほぼ変わらず"
        lines.append(f"ドル円は{fx['price']:.2f}円で{yen}です。" + ("円安は輸出株・米国株の円換算額に追い風です。" if yen == "円安" else ""))
    if movers:
        up = [m for m in movers if m[2] > 0][:2]
        dn = [m for m in movers if m[2] < 0][:2]
        t = (["上昇: " + "、".join(f"{m[1]}({m[2]:+.1f}%)" for m in up)] if up else []) + \
            (["下落: " + "、".join(f"{m[1]}({m[2]:+.1f}%)" for m in dn)] if dn else [])
        lines.append("候補の中で大きく動いている銘柄 … " + " / ".join(t))
    return lines


def main():
    try:
        morning = json.loads(MORNING.read_text(encoding="utf-8")).get("items", {})
    except Exception:
        morning = {}
    cfg = FD.CFG
    tickers = [x["ticker"] for x in cfg["indices"]] + [x["ticker"] for x in cfg["stocks"]]
    h = yf.download(tickers, period="2y", interval="1d", auto_adjust=True, progress=False, group_by="column", threads=True)
    if h is None or h.empty:
        print("株価を取得できませんでした")
        sys.exit(1)
    close, high, low, opn, vol = h["Close"], h["High"], h["Low"], h["Open"], h["Volume"]
    fxs = close["JPY=X"].dropna() if "JPY=X" in close else pd.Series(dtype=float)
    usdjpy = float(fxs.iloc[-1]) if len(fxs) else None

    def r3m(tk):
        c = close[tk].dropna() if tk in close else pd.Series(dtype=float)
        return FD.pct(c.iloc[-1], c.iloc[-64]) if len(c) > 64 else None
    bench = {"jp": r3m("^N225"), "us": r3m("^GSPC")}

    out = {"updated": dt.datetime.now(JST).isoformat(timespec="minutes"), "usdjpy": FD.num(usdjpy, 2), "indices": {}, "items": {}}
    for x in cfg["indices"]:
        c = close[x["ticker"]].dropna() if x["ticker"] in close else pd.Series(dtype=float)
        if len(c) >= 2:
            out["indices"][x["id"]] = {"name": x["name"], "price": FD.num(c.iloc[-1]), "chg": FD.num(FD.pct(c.iloc[-1], c.iloc[-2])),
                                       "date": c.index[-1].strftime("%Y-%m-%d")}
    movers, errors = [], []
    for x in cfg["stocks"]:
        t = x["ticker"]
        try:
            rate = usdjpy if x["market"] == "us" else 1.0
            m = FD.price_metrics(close[t], high[t], vol[t], rate) if t in close and rate else {}
            if not m:
                continue
            old = morning.get(x["id"], {})
            for k in FD.FUND_KEYS:                    # 財務データは朝のものを使う
                m[k] = old.get(k)
            FD.finish_fundamentals(m)
            ohlcv = pd.DataFrame({"Open": opn[t], "High": high[t], "Low": low[t], "Close": close[t], "Volume": vol[t]}).dropna()
            signs = []
            if len(ohlcv) >= 60 and ohlcv["Close"].pct_change().abs().max() < 0.6:
                signs = SG.today_signs(SG.sign_flags(ohlcv))
                a = SG.atr_pct(ohlcv)
                m["atr"], m["tp"], m["sl"] = FD.num(a, 2), FD.num(m["price"] * (1 + 2 * a / 100), 4), FD.num(m["price"] * (1 - a / 100), 4)
            m["signs"] = signs
            b = bench.get(x["market"])
            m["rs3m"] = FD.num(m["r3m"] - b, 1) if m.get("r3m") is not None and b is not None else None
            m["tech"] = FD.tech_scores(close[t], m, signs=signs)
            out["items"][x["id"]] = {k: m.get(k) for k in KEEP}
            if m.get("chg") is not None and abs(m["chg"]) >= 3:
                movers.append((x["id"], x["name"], m["chg"]))
        except Exception as e:
            errors.append(f"{x['id']}: {e}")
    movers.sort(key=lambda mv: -abs(mv[2]))
    out["lines"] = comment(out["indices"], movers)
    try:
        out["headlines"] = NW.market_headlines()        # 市況のニュース見出し(「AIに今の市況を聞く」で使う)
    except Exception as e:
        errors.append(f"ニュース見出し: {e}")
    out["errors"] = errors[:10]
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"いまの株価と判定: 指数 {len(out['indices'])}、銘柄 {len(out['items'])}、{out['updated']}、エラー {len(errors)}")
    for l in out["lines"]:
        print("  ", l)


if __name__ == "__main__":
    main()
