"""Google ニュース(RSS)から、市況と候補銘柄のニュース見出しを集める。AIは使わない。

AI(Gemini)の「検索付き」が無料枠で使えないため、見出しをこちらで集めて AI に渡す。
これで AI の答えが実際のニュースにもとづき、出典のリンクも付けられる。
    python scripts/news.py            … data/news.json を作る(毎朝)
    market_headlines()                … 市況の見出しだけ(live.py から約10分おきに使う)
"""
import datetime as dt
import email.utils
import json
import sys
import time
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import quote

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "news.json"
JST = dt.timezone(dt.timedelta(hours=9))
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"}
RSS = "https://news.google.com/rss/search?q={q}&hl=ja&gl=JP&ceid=JP:ja"
MARKET_QUERIES = ["日経平均 株価", "米国株 ダウ ナスダック", "半導体株", "ドル円 為替"]
# ニュースではない「株価ページ」などは除く
NOT_NEWS = ("株価・株式情報", "指数情報・推移", "基準価格・投資信託情報", "チャート・時系列", "掲示板", "株価予想")


def search(q, days=7, n=5):
    """Google ニュースで q を検索し、新しい順に n 件。[{t:見出し, s:媒体, u:リンク, d:日付}]"""
    r = requests.get(RSS.format(q=quote(f"{q} when:{days}d")), headers=UA, timeout=20)
    r.raise_for_status()
    root = ET.fromstring(r.content)
    out = []
    for it in root.iter("item"):
        title = (it.findtext("title") or "").strip()
        src = (it.findtext("source") or "").strip()
        if src and title.endswith(" - " + src):
            title = title[: -len(src) - 3]
        if any(w in title for w in NOT_NEWS):
            continue
        try:
            d = email.utils.parsedate_to_datetime(it.findtext("pubDate")).astimezone(JST)
        except Exception:
            d = None
        out.append({"t": title[:120], "s": src[:30], "u": it.findtext("link") or "", "d": d.isoformat(timespec="minutes") if d else ""})
    out.sort(key=lambda x: x["d"], reverse=True)
    return out[:n]


def market_headlines(n_each=3):
    """市況の見出し(4つの話題 × 数件、重複を除く)。"""
    seen, out = set(), []
    for q in MARKET_QUERIES:
        try:
            for x in search(q, days=2, n=n_each + 2):
                if x["t"] not in seen and len([y for y in out if y.get("q") == q]) < n_each:
                    seen.add(x["t"])
                    out.append(dict(x, q=q))
        except Exception as e:
            print(f"  見出しの取得に失敗({q}): {e}")
        time.sleep(0.3)
    out.sort(key=lambda x: x["d"], reverse=True)
    return out


def stock_query(x):
    """銘柄名をかっこ書き("")で完全一致させ、株・決算の話題に絞る(同じ言葉を含む別の記事を避ける)。"""
    name = x["name"].replace("グループ", "").replace("ホールディングス", "").strip() or x["name"]
    return f'"{name}" (株価 OR 決算 OR 株)'


def main():
    cfg = json.loads((ROOT / "scripts" / "watchlist.json").read_text(encoding="utf-8"))
    out = {"updated": dt.datetime.now(JST).isoformat(timespec="minutes"), "market": market_headlines(), "items": {}}
    ok = ng = 0
    for x in cfg["stocks"]:
        try:
            out["items"][x["id"]] = search(stock_query(x), days=14, n=5)
            ok += 1
        except Exception:
            ng += 1
        time.sleep(0.3)                     # 取得先に負担をかけないよう、少し間をあける
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"ニュース見出し: 市況 {len(out['market'])}件、銘柄 {ok}件(失敗 {ng})")
    if ok == 0 and not out["market"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
