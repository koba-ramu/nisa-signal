"""値動きのサイン(テクニカル分析のパターン)を見つける。AIは使わず、株価と出来高だけで判断する。

サインごとに「やさしい説明」を付け、過去2年の候補銘柄で
「このサインが出たあと1か月(20営業日)で上がった割合」も計算して、どれくらい信用できるかを示す。

fetch_data.py から使う:
    flags = sign_flags(df)          … 毎日のサインの有無(表)
    today_signs(flags)              … 今日出ているサイン
    sign_stats(list_of_flags_and_close) … サインごとの過去の成績
"""
import numpy as np
import pandas as pd

HORIZON = 20      # 「その後1か月」= 20営業日

# id: (名前, 向き(+1=上がりやすい/−1=下がりやすい), やさしい説明, 主に効く投資スタイル)
SIGNS = {
    "up_cross_s":  ("短期の上昇サイン", 1, "5日間の平均株価が25日間の平均を上回りました。ここ数日、上向きの勢いが出てきたサインです。", "short"),
    "down_cross_s": ("短期の下落サイン", -1, "5日間の平均株価が25日間の平均を下回りました。ここ数日、下向きの勢いが出てきたサインです。", "short"),
    "golden":      ("ゴールデンクロス", 1, "25日間の平均株価が75日間の平均を上回りました。数か月単位で上昇の流れに変わったサインとして有名です。", "mid"),
    "dead":        ("デッドクロス", -1, "25日間の平均株価が75日間の平均を下回りました。数か月単位で下落の流れに変わったサインです。", "mid"),
    "perfect_up":  ("きれいな上昇トレンド", 1, "株価 > 25日平均 > 75日平均 > 200日平均の順に並び、平均も上向きです(パーフェクトオーダー)。上昇の流れが続いている状態です。", "mid"),
    "perfect_down": ("きれいな下落トレンド", -1, "株価 < 25日平均 < 75日平均 < 200日平均の順に並んでいます。下落の流れが続いている状態で、慌てて買わない方がよい場面です。", "mid"),
    "high52":      ("1年の最高値を更新", 1, "この1年でいちばん高い株価をつけました。売りたい人が少なく、上がりやすい状態(高値ブレイク)と言われます。", "mid"),
    "vol_up":      ("出来高を伴って上昇", 1, "いつもの2倍以上の売買があり、株価も大きく上がりました。多くの人が買いに動いたサインです。", "short"),
    "vol_down":    ("出来高を伴って下落", -1, "いつもの2倍以上の売買があり、株価が大きく下がりました。多くの人が売りに動いたサインです。", "short"),
    "rebound":     ("売られすぎからの反発", 1, "RSI(買われすぎ・売られすぎの目安)が30を下回ったあと、上向きに戻りました。下がりすぎた反動で戻りやすい場面です。", "short"),
    "overbought":  ("買われすぎ", -1, "RSIが75を超えています。短い期間に上がりすぎていて、一休み(下落)しやすい状態です。飛びつき買いに注意。", "short"),
    "dip":         ("上昇トレンド中の押し目", 1, "長期の上昇の流れは続いたまま、一時的に下がっています(RSI 40以下)。上昇中の銘柄を安く買える場面です。小林さんのコードの考え方です。", "short"),
    "squeeze_up":  ("もみ合いからの上放れ", 1, "値動きが小さく煮詰まったあと、上に大きく動き出しました。新しい上昇の始まりになることがあります。", "short"),
    "squeeze_down": ("もみ合いからの下放れ", -1, "値動きが小さく煮詰まったあと、下に大きく動き出しました。新しい下落の始まりになることがあります。", "short"),
    "macd_up":     ("MACDの好転", 1, "MACD(勢いの変化を見る指標)がシグナル線を上抜けました。下げの勢いが弱まり、上向きに変わってきたサインです。", "mid"),
    "macd_down":   ("MACDの悪化", -1, "MACDがシグナル線を下抜けました。上げの勢いが弱まってきたサインです。", "mid"),
    "reclaim200":  ("200日平均を回復", 1, "1年近くの平均株価(200日平均)を上回りました。長い目で見た流れが良くなってきたサインです。", "long"),
    "break200":    ("200日平均を割り込み", -1, "200日平均を下回りました。長い目で見た流れが弱くなったサインです。", "long"),
}


def rsi(close, n):
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    return 100 - 100 / (1 + up / dn)


def cross_up(a, b, days):
    """a が b を直近 days 日以内に上抜けした日に True。"""
    x = ((a > b) & (a.shift() <= b.shift())).astype(float)
    return x.rolling(days, min_periods=1).max() > 0


def sign_flags(df):
    """df: Open/High/Low/Close/Volume の表(1銘柄)。毎日のサインの有無を返す。"""
    c, h, l, v = df["Close"], df["High"], df["Low"], df["Volume"]
    m5, m25, m75, m200 = (c.rolling(n).mean() for n in (5, 25, 75, 200))
    r14 = rsi(c, 14)
    r9 = c.diff()
    g = r9.where(r9 > 0, 0).rolling(9).mean()
    s = (-r9.where(r9 < 0, 0)).rolling(9).mean()
    rsi9 = (100 - 100 / (1 + g / s)).where(s != 0, 50)            # 小林さんのコードと同じ計算
    chg = c.pct_change() * 100
    vavg = v.rolling(20).mean().shift()
    mid, sd = c.rolling(20).mean(), c.rolling(20).std()
    width = (4 * sd / mid)
    squeezed = (width <= width.rolling(120).quantile(0.15)).astype(float).rolling(10, min_periods=1).max()
    was_squeezed = squeezed.shift().fillna(0) > 0          # 前日までの10日間に、値動きが煮詰まっていた
    macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    sig = macd.ewm(span=9, adjust=False).mean()
    up200 = m200 > m200.shift(20)
    f = pd.DataFrame(index=df.index)
    f["up_cross_s"] = cross_up(m5, m25, 3)
    f["down_cross_s"] = cross_up(m25, m5, 3)
    f["golden"] = cross_up(m25, m75, 5)
    f["dead"] = cross_up(m75, m25, 5)
    f["perfect_up"] = (c > m25) & (m25 > m75) & (m75 > m200) & (m25 > m25.shift(5))
    f["perfect_down"] = (c < m25) & (m25 < m75) & (m75 < m200)
    f["high52"] = (c >= h.shift().rolling(250, min_periods=200).max())
    f["vol_up"] = (chg >= 2) & (v >= 2 * vavg)
    f["vol_down"] = (chg <= -2) & (v >= 2 * vavg)
    f["rebound"] = (r14.rolling(5).min() < 30) & (r14 > r14.shift()) & (r14 < 45)
    f["overbought"] = r14 >= 75
    f["dip"] = (c > m200) & up200 & (rsi9 <= 40)
    f["squeeze_up"] = was_squeezed & (c > mid + 2 * sd)
    f["squeeze_down"] = was_squeezed & (c < mid - 2 * sd)
    f["macd_up"] = cross_up(macd, sig, 3)
    f["macd_down"] = cross_up(sig, macd, 3)
    f["reclaim200"] = cross_up(c, m200, 5) & m200.notna()
    f["break200"] = cross_up(m200, c, 5) & m200.notna()
    f = f.astype(bool)
    f.iloc[:200] = False          # 平均を計算できない最初の期間は使わない
    return f


def today_signs(flags):
    """今日出ているサインの id の一覧。"""
    if flags.empty:
        return []
    last = flags.iloc[-1]
    return [k for k in SIGNS if bool(last.get(k, False))]


def atr_pct(df, n=10):
    """ATR%: 1日の値幅の平均 ÷ 株価(小林さんのコードと同じ計算)。"""
    c, h, l = df["Close"], df["High"], df["Low"]
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    return float(tr.rolling(n).mean().iloc[-1] / c.iloc[-1] * 100)


def sign_stats(pairs):
    """pairs: [(flags, close), ...] 全銘柄分。サインごとの「1か月後に上がった割合・平均」と全体の平均を返す。"""
    rows = []
    for flags, close in pairs:
        fwd = (close.shift(-HORIZON) / close - 1) * 100
        d = flags.copy()
        d["fwd"] = fwd
        d = d.iloc[200:].dropna(subset=["fwd"])
        rows.append(d)
    if not rows:
        return {}
    allr = pd.concat(rows)
    base = {"n": int(len(allr)), "up": round(float((allr.fwd > 0).mean() * 100), 1),
            "avg": round(float(allr.fwd.mean()), 2)}
    out = {"_base": base, "_horizon": HORIZON}
    for k in SIGNS:
        sel = allr.loc[allr[k], "fwd"]
        if len(sel) >= 30:
            out[k] = {"n": int(len(sel)), "up": round(float((sel > 0).mean() * 100), 1),
                      "avg": round(float(sel.mean()), 2)}
    return out


SCORED = {"perfect_up", "high52", "dip"}   # 判定の点数に入れているサイン(fetch_data.py の tech_scores)


def sign_info():
    """アプリに渡すサインの説明(名前・向き・説明・スタイル・点数に入れているか)。"""
    return {k: {"name": v[0], "dir": v[1], "text": v[2], "style": v[3], "scored": k in SCORED}
            for k, v in SIGNS.items()}
