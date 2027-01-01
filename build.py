#!/usr/bin/env python3
"""AMM アニメマンガマスター — 静的サイトビルダー

使い方:
  python build.py              本番ビルド（public/ に出力。sample:true のセールは除外）
  python build.py --preview    プレビュー（サンプルのセールも表示、リンクに index.html を付与）

必要なもの: Python 3.9+ と markdown パッケージ (pip install markdown)
"""
import argparse, html, json, re, shutil, sys
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse, urlencode, parse_qsl, urlunparse
from zoneinfo import ZoneInfo

import markdown

ROOT = Path(__file__).parent
OUT = ROOT / "public"
JST = ZoneInfo("Asia/Tokyo")
WD = "月火水木金土日"

TYPES = {
    "daily":    ("日替わり", "その日限りの割引"),
    "monthly":  ("月替わり", "1か月単位で入れ替わる割引"),
    "campaign": ("出版社フェア", "出版社・レーベル単位のキャンペーン"),
    "point":    ("ポイント還元", "購入額に応じたポイント付与"),
    "free":     ("無料・試し読み", "無料配信・試し読み増量"),
    "bulk":     ("まとめ買い", "複数巻購入での割引"),
    "coupon":   ("クーポン", "クーポン適用で割引"),
}
# セールの種類ごとのボタン文言（行動がひと目でわかるように）。sales.json の "cta" で個別に上書きできる
CTA_TEXT = {
    "daily":    "今日の特価をAmazonで見る",
    "monthly":  "月替わりセールをAmazonで見る",
    "campaign": "フェアの対象をAmazonで見る",
    "point":    "ポイント還元の対象を見る",
    "free":     "Kindleで無料で読む",
    "bulk":     "まとめ買いの対象を見る",
    "coupon":   "クーポンをAmazonで確認する",
}
TAGS = {"kanketsu": "完結", "anime": "アニメ化", "kplus": "Kindle+"}
KPLUS_URL = "https://www.amazon.co.jp/kindle-dbs/hz/signup"          # 紹介料率表の「メンバー紹介用ホームページ」
PRIME_VIDEO_SIGNUP_URL = "https://www.amazon.co.jp/gp/video/primesignup"  # 同上（プライム無料体験）

ap = argparse.ArgumentParser()
ap.add_argument("--preview", action="store_true")
ap.add_argument("--today", help="日付を固定してビルド (YYYY-MM-DD)")
args = ap.parse_args()

cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
works = json.loads((ROOT / "data/works.json").read_text(encoding="utf-8"))
WORK = {w["slug"]: w for w in works}
raw_sales = json.loads((ROOT / "data/sales.json").read_text(encoding="utf-8"))["sales"]
TODAY = date.fromisoformat(args.today) if args.today else datetime.now(JST).date()
TOP_TITLE = "アニメ化原作・完結マンガのKindleセール情報"
TOP_DESC = "アニメ化原作と完結マンガのKindleセール情報。運営が読んで選んだ傑作だけを、開催中のセール・無料キャンペーン・アニメ放送予定とあわせて紹介。週1回以上更新しています。"
NAME = cfg["site_name"]
DISCLOSURE = f"Amazonのアソシエイトとして、{NAME}は適格販売により収入を得ています。"

# ---------- helpers ----------
def esc(s): return html.escape(str(s), quote=True)

def d(s): return date.fromisoformat(s if len(s) == 10 else s + "-01")

def jdate(s, year=False):
    x = d(s)
    if len(s) == 7:
        return f"{x.year}年{x.month}月"
    return (f"{x.year}年" if year else "") + f"{x.month}月{x.day}日({WD[x.weekday()]})"

def adate(e):
    """アニメ予定の表示用日付。'when'（例：2027年夏）があればそれを優先"""
    return e.get("when") or jdate(e["date"], True)

def amazon_url(url):
    """Amazonのリンクにアソシエイトタグを付与（タグ未設定ならそのまま）"""
    p = urlparse(url)
    host = p.netloc.lower()
    if not (host.endswith("amazon.co.jp") or host == "amzn.to" or host == "amzn.asia"):
        raise SystemExit(f"Amazon以外のURLが指定されています: {url}")
    tag = cfg.get("associate_tag", "").strip()
    if not tag or host in ("amzn.to", "amzn.asia"):
        return url
    q = [(k, v) for k, v in parse_qsl(p.query) if k != "tag"] + [("tag", tag)]
    return urlunparse(p._replace(query=urlencode(q)))

def work_url(w):
    if w.get("amazon_url"):
        return amazon_url(w["amazon_url"])
    return amazon_url("https://www.amazon.co.jp/s?" + urlencode({"k": w["title"], "i": "digital-text"}))

def video_url(w, kind):
    """kind: dvd（Blu-ray・DVD）/ instant-video（Prime Video）"""
    q = w.get("video_keyword") or w["title"]
    return amazon_url("https://www.amazon.co.jp/s?" + urlencode({"k": q, "i": kind}))

def paper_url(w):
    if w.get("paper_url"):
        return amazon_url(w["paper_url"])
    return amazon_url("https://www.amazon.co.jp/s?" + urlencode({"k": w["title"], "i": "stripbooks"}))

FORMATS = {"kindle": "", "paper": "紙版", "both": "紙・電子"}

def vol_count(w):
    """完結作品の巻数（volume_count があれば優先、なければ volumes の最初の「全N巻」）"""
    if w.get("volume_count"):
        return int(w["volume_count"])
    m = re.search(r"全\s*(\d+)\s*巻", w.get("volumes") or "")
    return int(m.group(1)) if m else None

VOL_BUCKETS = [
    ("short", "1〜5巻", "一晩で読み切れる", 1, 5),
    ("mid", "6〜10巻", "週末で一気読み", 6, 10),
    ("long", "11〜20巻", "連休にじっくり", 11, 20),
    ("epic", "21巻以上", "長編を腰を据えて", 21, 9999),
]

def work_tags(w):
    t = []
    if w["status"] == "完結": t.append("kanketsu")
    if w.get("anime") and not w.get("live_action_only"): t.append("anime")
    if w.get("kindle_plus"): t.append("kplus")
    return t

class Page:
    def __init__(self, path):
        self.path = path  # "" or "sales/" or "works/x/"
        self.depth = path.count("/")
    def link(self, target):
        rel = "../" * self.depth + target
        if args.preview and (target == "" or target.endswith("/")):
            rel += "index.html"
        return rel or "./"
    def fix_md_links(self, s):
        s = re.sub(r'href="/([^"]*)"', lambda m: f'href="{self.link(m.group(1))}"', s)
        # 記事内のAmazonリンクにもアソシエイトタグと rel="sponsored" を自動付与
        def tag(m):
            url = html.unescape(m.group(1))
            return f'href="{esc(amazon_url(url))}" target="_blank" rel="sponsored noopener"'
        return re.sub(r'href="(https?://(?:www\.)?(?:amazon\.co\.jp|amzn\.to|amzn\.asia)[^"]*)"', tag, s)

def validate(s):
    for k in ("id", "type", "title", "end", "url", "comment", "checked"):
        if not s.get(k):
            raise SystemExit(f"セール {s.get('id')} に {k} がありません")
    if s["type"] not in TYPES:
        raise SystemExit(f"セール {s['id']} の type が不正です: {s['type']}")
    for g in s.get("works", []):
        if g not in WORK:
            raise SystemExit(f"セール {s['id']} の works に未登録の作品があります: {g}（data/works.json に追加してください）")
    s["start"] = s.get("start") or ""
    s["format"] = s.get("format") or "kindle"
    if s["format"] not in FORMATS:
        raise SystemExit(f"セール {s['id']} の format が不正です: {s['format']}（kindle / paper / both）")
    s["tags"] = sorted({t for g in s.get("works", []) for t in work_tags(WORK[g])})
    if len(s["comment"]) < 20:
        print(f"⚠ {s['id']}: 編集部コメントが短すぎます（独自の解説を入れましょう）", file=sys.stderr)
    return s

sales = [validate(s) for s in raw_sales if args.preview or not s.get("sample")]
sales.sort(key=lambda s: (s["end"], s["start"]))
active = [s for s in sales if (not s["start"] or d(s["start"]) <= TODAY) and TODAY <= d(s["end"])]
upcoming = [s for s in sales if s["start"] and d(s["start"]) > TODAY]
ended = sorted([s for s in sales if d(s["end"]) < TODAY], key=lambda s: s["end"], reverse=True)

# ---------- articles ----------
def parse_md(path):
    text = path.read_text(encoding="utf-8")
    m = re.match(r"^---\n(.*?)\n---\n(.*)$", text, re.S)
    meta, body = {}, text
    if m:
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1); v = v.strip()
                if v.startswith("["):
                    v = [x.strip().strip("'\"") for x in v.strip("[]").split(",") if x.strip()]
                meta[k.strip()] = v
        body = m.group(2)
    meta["html"] = markdown.markdown(body, extensions=["tables"])
    return meta

articles = sorted((parse_md(p) for p in (ROOT / "content/articles").glob("*.md")),
                  key=lambda a: a["date"], reverse=True)
pages_md = {p.stem: parse_md(p) for p in (ROOT / "content/pages").glob("*.md")}

# 記事と作品の対応（data/article_links.json ＋ 記事の front matter の works:）
_links_path = ROOT / "data/article_links.json"
_links = json.loads(_links_path.read_text(encoding="utf-8")) if _links_path.exists() else {}
for a in articles:
    fm = a.get("works") or []
    if isinstance(fm, str): fm = [fm]
    a["works"] = [w for w in dict.fromkeys(list(fm) + list(_links.get(a["slug"], []))) if w in WORK]
WORK_ARTS = {w["slug"]: [a for a in articles if w["slug"] in a["works"]] for w in works}

def art_mod(a): return a.get("updated") or a["date"]
SITE_LAST = max([cfg["founded"]] + [s["checked"] for s in sales] + [art_mod(a) for a in articles])
LASTMOD = {}

# ---------- components ----------
def tag_badges(tags):
    return "".join(f'<span class="tag {t}">{TAGS[t]}</span>' for t in tags)

def sale_card(pg, s):
    tname, _ = TYPES[s["type"]]
    chips = "".join(f'<a class="chip" href="{pg.link("works/"+g+"/")}">{esc(WORK[g]["title"])}</a>'
                    for g in s.get("works", []))
    sample = '<span class="badge sample">サンプル</span>' if s.get("sample") else ""
    if FORMATS[s["format"]]:
        sample = f'<span class="badge paper">{FORMATS[s["format"]]}</span>' + sample
    yr = not (d(s["end"]).year == TODAY.year and (not s["start"] or d(s["start"]).year == TODAY.year))
    period = (f'{jdate(s["start"], yr)} 〜 ' if s["start"] else "〜 ") + jdate(s["end"], yr)
    src = (f'<span class="checked">出典：<a href="{esc(s["source_url"])}" target="_blank" rel="noopener">{esc(s["source"])}</a></span>'
           if s.get("source") else f'<span class="checked">情報確認日：{jdate(s["checked"], True)}</span>')
    btn = ("" if d(s["end"]) < TODAY else
           f'<a class="btn" href="{esc(amazon_url(s["url"]))}" target="_blank" rel="sponsored noopener">{esc(s.get("cta") or CTA_TEXT.get(s["type"], "Amazonでセール会場を見る"))} ↗</a>')
    return f'''<article class="card" data-start="{s["start"]}" data-end="{s["end"]}" data-type="{s["type"]}" data-tags="{" ".join(s["tags"])}">
  <div class="top"><span class="badge {s["type"]}">{tname}</span>{tag_badges(s["tags"])}{sample}<span class="countdown"></span></div>
  <h3>{esc(s["title"])}</h3>
  <div class="period">📅 {period}</div>
  <div class="memo"><p class="comment">{esc(s["comment"])}</p><button type="button" class="more" hidden>続きを読む</button></div>
  <div class="chips">{chips}</div>
  <div class="foot">{src}
  {btn}</div>
</article>'''

def sale_list(pg, items, list_id, live=True, empty="現在掲載中のセールはありません。"):
    cards = "\n".join(sale_card(pg, s) for s in items)
    attr = ' data-live' if live else ''
    return (f'<div class="grid" id="{list_id}"{attr}>{cards}</div>'
            f'<p class="empty" data-auto {"hidden" if items else ""}>{empty}</p>')

def work_card(pg, w):
    n = sum(1 for s in active if w["slug"] in s.get("works", []))
    sale = f'<span class="onsale">セール中 {n}件</span>' if n else ""
    nxt = next_event(w)
    nxt_html = f'<small>📺 {adate(nxt)} {esc(nxt["label"])}</small>' if nxt else ""
    return (f'<a class="work" href="{pg.link("works/"+w["slug"]+"/")}"><div class="wtop">{tag_badges(work_tags(w))}{sale}</div>'
            f'<b>{esc(w["title"])}</b><span class="by">{esc(w["author"])}｜{esc(w["volumes"] or w["status"])}</span>{nxt_html}</a>')

def work_grid(pg, items):
    return '<div class="works">' + "".join(work_card(pg, w) for w in items) + "</div>"

def next_event(w):
    ev = [e for e in w.get("anime", []) if d(e["date"]) >= TODAY - timedelta(days=31 if len(e["date"]) == 7 else 0)]
    return min(ev, key=lambda e: e["date"]) if ev else None

def schedule(pg, past_days=100, limit=None):
    rows = []
    for w in works:
        for e in w.get("anime", []):
            if d(e["date"]) >= TODAY - timedelta(days=past_days):
                rows.append((e["date"], w, e))
    rows.sort(key=lambda r: r[0])
    if limit: rows = rows[:limit]
    if not rows:
        return '<p class="empty">予定はまだありません。</p>'
    out = []
    for dt, w, e in rows:
        future = d(dt) > TODAY
        state = '<span class="when soon">これから</span>' if future else '<span class="when">放送・公開済み</span>'
        note = f'<span class="note">{esc(e["note"])}</span>' if e.get("note") else ""
        out.append(f'<li><time>{adate(e)}</time>{state}<a href="{pg.link("works/"+w["slug"]+"/")}">{esc(w["title"])}</a>'
                   f'<span class="lbl">{esc(e["label"])}</span>{note}</li>')
    return '<ol class="sched">' + "".join(out) + "</ol>"

def article_list(pg, items):
    return '<div class="alist">' + "".join(
        f'<a class="aitem" href="{pg.link("articles/"+a["slug"]+"/")}"><time>{jdate(a["date"], True)}</time>'
        f'<h3>{esc(a["title"])}</h3><p>{esc(a["description"])}</p></a>' for a in items) + "</div>"

BURST = '<svg viewBox="0 0 100 100"><polygon fill="#ffd23f" stroke="#17130e" stroke-width="2.5" points="50,2 58,20 76,8 74,29 96,26 83,43 99,55 80,62 90,80 69,77 66,98 52,84 38,98 33,77 12,84 20,64 1,56 17,43 5,25 27,28 25,7 42,19"/></svg>'

BASE = cfg["base_url"].rstrip("/")
# 画像を差し替えるとURLの末尾（?v=…）が自動で変わり、XなどのSNSが新しい画像を読み直す
import hashlib as _h
OGP = BASE + "/static/ogp.jpg?v=" + _h.md5((ROOT / "static" / "ogp.jpg").read_bytes()).hexdigest()[:8]

def breadcrumb_ld(pg, body):
    m = re.search(r'<div class="crumbs">(.*?)</div>', body, re.S)
    if not m: return None
    items, pos = [], 1
    for part in m.group(1).split("›"):
        a = re.search(r'href="([^"]*)">([^<]*)</a>', part)
        if a:
            rel = a.group(1).replace("index.html", "")
            from urllib.parse import urljoin
            url = urljoin(BASE + "/" + pg.path, rel)
            items.append({"@type": "ListItem", "position": pos, "name": html.unescape(a.group(2)), "item": url})
        else:
            items.append({"@type": "ListItem", "position": pos, "name": html.unescape(re.sub("<[^>]+>", "", part).strip()),
                          "item": BASE + "/" + pg.path})
        pos += 1
    return {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": items}

def layout(pg, title, body, desc=None, nav=None, hero="", ld=None, og_type="website"):
    full = f"{NAME}｜{TOP_TITLE}" if title == NAME else f"{title}｜{NAME}"
    desc = desc or cfg["tagline"]
    canon = BASE + "/" + pg.path
    lds = list(ld or [])
    bc = breadcrumb_ld(pg, body)
    if bc: lds.append(bc)
    ld_html = "".join(f'<script type="application/ld+json">{json.dumps(x, ensure_ascii=False)}</script>\n' for x in lds)
    navs = [("sales/", "セール"), ("works/", "作品"), ("schedule/", "アニメ予定"), ("articles/", "読みもの"), ("about/", "運営者情報")]
    cur = ' aria-current="page"'
    gnav = "".join(f'<a href="{pg.link(p)}"{cur if nav == p else ""}>{t}</a>' for p, t in navs)
    banner = ('<div class="sample-banner"><div>プレビュー表示：サンプルデータを含みます（本番ビルドでは表示されません）</div></div>'
              if args.preview else "")
    return f'''<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{esc(full)}</title>
<meta name="description" content="{esc(desc)}">
<link rel="canonical" href="{esc(canon)}">
<meta property="og:title" content="{esc(full)}">
<meta property="og:description" content="{esc(desc)}">
<meta property="og:type" content="{og_type}">
<meta property="og:url" content="{esc(canon)}">
<meta property="og:image" content="{esc(OGP)}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta name="twitter:image" content="{esc(OGP)}">
<meta property="og:site_name" content="{esc(NAME)}">
<meta property="og:locale" content="ja_JP">
<meta name="twitter:card" content="summary_large_image">
{ld_html}
<link rel="icon" href="{pg.link("static/logo.svg")}" type="image/svg+xml">
<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Zen+Kaku+Gothic+New:wght@400;500;700;900&display=swap" rel="stylesheet">
<link rel="stylesheet" href="{pg.link("static/style.css")}">
</head>
<body>
{banner}
<div class="prbar">当サイトはアフィリエイト広告（Amazonアソシエイト）を利用しています。<a href="{pg.link("privacy/")}">詳しくはこちら</a></div>
<header class="site-header"><div class="wrap">
  <a class="brand" href="{pg.link("")}">{LOGO}<span class="name">{esc(cfg["site_short"])}<small>{esc(cfg["site_sub"])}</small></span></a>
  <nav class="gnav" aria-label="メイン">{gnav}</nav>
</div></header>
{hero}
<main><div class="wrap">
{body}
</div></main>
<footer class="site-footer"><div class="wrap">
  <nav class="fnav"><a href="{pg.link("")}">トップ</a><a href="{pg.link("sales/")}">セール一覧</a><a href="{pg.link("works/")}">作品一覧</a><a href="{pg.link("schedule/")}">アニメ予定</a><a href="{pg.link("articles/")}">読みもの</a><a href="{pg.link("about/")}">運営者情報</a><a href="{pg.link("privacy/")}">プライバシーポリシー・免責事項</a><a href="{pg.link("contact/")}">お問い合わせ</a><a href="https://rei320.github.io/block_cat/" target="_blank" rel="noopener">🐱 おまけ：ブロック崩し</a></nav>
  <p class="disclosure">{esc(DISCLOSURE)}<br>当サイトに掲載しているセール・キャンペーンの内容は確認日時点のものです。価格・対象作品・期間は予告なく変更されることがあります。購入前に必ずAmazonの商品ページで最新情報をご確認ください。</p>
  <p class="tm">Amazon、Amazon.co.jp、KindleおよびそれらのロゴはAmazon.com, Inc.またはその関連会社の商標です。当サイトはAmazonが運営する公式サイトではありません。</p>
  <p class="copy">© {TODAY.year} {esc(NAME)}</p>
</div></footer>
<script src="{pg.link("static/app.js")}"></script>
</body>
</html>
'''

LOGO = (ROOT / "static/logo.svg").read_text(encoding="utf-8").strip()

def write(path, content):
    f = OUT / path / "index.html" if (path == "" or path.endswith("/")) else OUT / path
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(content, encoding="utf-8")

# ---------- build ----------
if OUT.exists(): shutil.rmtree(OUT)
OUT.mkdir()
shutil.copytree(ROOT / "static", OUT / "static")
urls = []

# トップ
pg = Page("")
ending_soon = [s for s in active if (d(s["end"]) - TODAY).days <= 2]
upcoming_anime = sum(1 for w in works for e in w.get("anime", []) if d(e["date"]) > TODAY)
latest = sorted(articles, key=lambda a: (art_mod(a), a["date"]), reverse=True)[:2]
latest_html = ('<ul class="latest"><li class="latest-h">📝 新着の読みもの</li>' + "".join(
    f'<li><time>{jdate(art_mod(a), True)}{"更新" if a.get("updated") else ""}</time>'
    f'<a href="{pg.link("articles/"+a["slug"]+"/")}">{esc(a["title"])}</a></li>' for a in latest) + "</ul>") if latest else ""
hero = f'''<section class="hero"><div class="wrap">
  <div class="hero-grid"><div class="hero-text">
  <span class="date">{jdate(TODAY.isoformat(), True)} 更新</span>
  <h1><em>アニメ化原作</em>と<br>完結マンガのセール情報</h1>
  <p class="policy">📌 掲載するのは<b>運営が読んで「傑作」と太鼓判を押せるお気に入り作品だけ</b>。アニメで気になった作品や完結作品の一気読みに。面白さは保証します！</p>
  <div class="stats"><a class="stat" href="#sec-sales"><b data-count-for="list-active">{len(active)}</b>件 セール開催中 ↓</a><a class="stat" href="#sec-schedule"><b>{upcoming_anime}</b>件 アニメ放送・公開予定 ↓</a><a class="stat" href="#sec-works"><b>{len(works)}</b>作品 掲載中 ↓</a></div>
  </div>
  <figure class="hero-art"><picture><source srcset="{pg.link("static/hero.webp")}" type="image/webp"><img src="{pg.link("static/hero.jpg")}" width="886" height="459" alt="星空のようにきらめく瞳のアニメ風イラスト" fetchpriority="high"></picture>
    <figcaption>イラスト：運営がGeminiで作成</figcaption>
    <div class="burst">{BURST}<span>一気読み<br>するなら<br>今!</span></div></figure>
  </div>
  {latest_html}
</div></section>'''
body = f'''
<section class="section" id="sec-sales"><div class="section-head"><h2>🔥 開催中のセール</h2><a href="{pg.link("sales/")}">すべて見る →</a></div>
{sale_list(pg, active, "list-active", empty="掲載作品が対象のセールは現在ありません。見つけしだい掲載します。")}</section>
<section class="section" id="sec-schedule"><div class="section-head"><h2>📺 アニメ放送・公開スケジュール</h2><a href="{pg.link("schedule/")}">一覧 →</a></div>
{schedule(pg, past_days=100, limit=8)}</section>
<section class="section" id="sec-works"><div class="section-head"><h2>📚 作品から探す</h2><span><a href="{pg.link("kanketsu/")}">完結マンガを巻数で選ぶ →</a>　<a href="{pg.link("works/")}">作品一覧 →</a></span></div>
{work_grid(pg, works)}</section>
<section class="section"><div class="section-head"><h2>📝 読みもの</h2><a href="{pg.link("articles/")}">すべて見る →</a></div>
{article_list(pg, articles[:4])}</section>'''
write("", layout(pg, NAME, body, TOP_DESC, hero=hero, ld=[{"@context": "https://schema.org", "@type": "WebSite", "name": NAME, "url": BASE + "/", "inLanguage": "ja", "description": cfg["tagline"]}])); urls.append("")

# セール一覧
pg = Page("sales/")
tbtns = '<button class="fbtn" data-key="type" data-val="all" aria-pressed="true">すべて</button>' + "".join(
    f'<button class="fbtn" data-key="type" data-val="{k}" aria-pressed="false">{v[0]}</button>' for k, v in TYPES.items())
gbtns = '<button class="fbtn" data-key="tag" data-val="all" aria-pressed="true">すべて</button>' + "".join(
    f'<button class="fbtn" data-key="tag" data-val="{k}" aria-pressed="false">{v}</button>' for k, v in TAGS.items())
body = f'''<div class="page-head"><div class="crumbs"><a href="{pg.link("")}">トップ</a> › セール一覧</div>
<h1>セール一覧</h1><p class="lead">掲載作品が対象になっているKindleのセールです。セールの種類については<a href="{pg.link("articles/kindle-sale-types/")}">こちらの記事</a>で解説しています。</p></div>
<div class="filters"><div class="row"><span class="label">種類</span>{tbtns}</div><div class="row"><span class="label">作品</span>{gbtns}</div></div>
<section class="section">{sale_list(pg, active, "list-active", empty="条件に合うセールは現在ありません。")}</section>
{f'<section class="section"><div class="section-head"><h2>⏳ 開始予定</h2></div>{sale_list(pg, upcoming, "list-upcoming", live=False)}</section>' if upcoming else ""}
{f'<section class="section"><div class="section-head"><h2>🗂 過去のセール記録</h2></div><p class="lead">どの作品がどのくらいの頻度でセールになるかの参考に。現在は割引されていません。</p>{sale_list(pg, ended[:40], "list-ended", live=False)}</section>' if ended else ""}'''
write("sales/", layout(pg, "セール一覧", body, "開催中のKindleマンガセール一覧。無料キャンペーン、クーポン、まとめ買いなど、AMMが厳選したアニメ化原作・完結マンガが対象のセールを、終了日と注意点つきで紹介します。", nav="sales/")); urls.append("sales/")

# スケジュール
pg = Page("schedule/")
body = f'''<div class="page-head"><div class="crumbs"><a href="{pg.link("")}">トップ</a> › アニメスケジュール</div>
<h1>アニメ放送・公開スケジュール</h1><p class="lead">掲載作品のアニメ放送・配信・劇場公開の予定です。日程は公式発表をもとにしていますが、変更されることがあります。</p></div>
{schedule(pg, past_days=400)}'''
write("schedule/", layout(pg, "アニメ放送・公開スケジュール", body, "AMM掲載作品のアニメ放送・配信・劇場公開スケジュール。放送前に原作を読んでおきたい人のために、日付順にまとめています。", nav="schedule/")); urls.append("schedule/")

# 作品一覧
pg = Page("works/")
kan = [w for w in works if w["status"] == "完結"]
ong = [w for w in works if w["status"] != "完結"]
body = f'''<div class="page-head"><div class="crumbs"><a href="{pg.link("")}">トップ</a> › 作品一覧</div>
<h1>作品一覧</h1><p class="lead">AMMが追いかけている作品です。<b>運営者が実際に読んで、心から人にすすめたいと思った傑作だけ</b>を厳選して載せています。各作品ページでは、アニメ情報・セール履歴・買う前のメモをまとめています。</p></div>
<section class="section"><div class="section-head"><h2>✅ 完結済み</h2><a href="{pg.link("kanketsu/")}">巻数で選ぶ →</a></div>{work_grid(pg, kan)}</section>
<section class="section"><div class="section-head"><h2>📖 連載中</h2></div>{work_grid(pg, ong)}</section>'''
write("works/", layout(pg, "作品一覧", body, "運営が読んで「傑作」と太鼓判を押せるアニメ化原作・完結マンガだけを集めた作品一覧。作品ごとにKindleセール情報、読みどころ、アニメ情報をまとめています。", nav="works/")); urls.append("works/")

# 完結マンガを巻数で選ぶ
pg = Page("kanketsu/")
done = sorted([w for w in works if w["status"] == "完結" and vol_count(w)], key=vol_count)
jump = "".join(f'<a class="fbtn" href="#{k}">{lbl}（{sum(1 for w in done if lo <= vol_count(w) <= hi)}）</a>'
               for k, lbl, _, lo, hi in VOL_BUCKETS)
rows_html = ""
for k, lbl, sub, lo, hi in VOL_BUCKETS:
    items = [w for w in done if lo <= vol_count(w) <= hi]
    cards = "".join(
        f'<a class="work" href="{pg.link("works/"+w["slug"]+"/")}"><div class="wtop">{tag_badges(work_tags(w))}'
        + (f'<span class="onsale">セール中</span>' if any(w["slug"] in x.get("works", []) for x in active) else "")
        + f'</div><b>{esc(w["title"])}</b><span class="by">{esc(w["author"])}｜{esc(w["category"])}</span>'
        f'<span class="vol"><b>全{vol_count(w)}巻</b>　読了の目安 約{max(1, round(vol_count(w) * 0.5))}時間</span></a>'
        for w in items)
    rows_html += (f'<section class="section" id="{k}"><div class="section-head"><h2>📚 {lbl}<small>　{sub}</small></h2></div>'
                  + (f'<div class="works">{cards}</div>' if items else '<p class="empty">この巻数の作品は準備中です。</p>') + "</section>")
body = f'''<div class="page-head"><div class="crumbs"><a href="{pg.link("")}">トップ</a> › <a href="{pg.link("works/")}">作品一覧</a> › 完結マンガを巻数で選ぶ</div>
<h1>完結マンガを巻数で選ぶ</h1><p class="lead">「最後まで読み切れる長さ」で選べる、完結済みマンガの一覧です。週末に一気読みしたいなら10巻以内、連休なら20巻前後が目安。読了時間は1冊30分で計算したおおよその目安です。</p></div>
<div class="filters"><div class="row"><span class="label">巻数</span>{jump}</div></div>
{rows_html}
<p class="small">※巻数は通常版の巻数です。新装版などで巻数が異なる作品は、各作品ページの「買う前のメモ」をご確認ください。</p>'''
LASTMOD["kanketsu/"] = max([cfg["founded"]] + [s["checked"] for s in sales])
write("kanketsu/", layout(pg, "完結マンガを巻数で選ぶ", body, "完結済みのマンガを全巻数で選べる一覧。1〜5巻、6〜10巻、11〜20巻、21巻以上に分けて、読了時間の目安とセール情報つきで紹介。", nav="works/")); urls.append("kanketsu/")

# 作品個別
for w in works:
    pg = Page(f'works/{w["slug"]}/')
    ws_active = [s for s in active + upcoming if w["slug"] in s.get("works", [])]
    ws_past = [s for s in ended if w["slug"] in s.get("works", [])]
    anime_rows = "".join(
        f'<li><time>{adate(e)}</time> {esc(e["label"])}'
        + (f'（{esc(e["note"])}）' if e.get("note") else "")
        + (f' <a href="{esc(e["source"])}" target="_blank" rel="noopener">出典</a>' if e.get("source") else "") + "</li>"
        for e in sorted(w.get("anime", []), key=lambda e: e["date"]))
    info = f'''<table class="info"><tr><th>作者</th><td>{esc(w["author"])}</td></tr><tr><th>出版社</th><td>{esc(w["publisher"])}</td></tr>
<tr><th>状況</th><td>{esc(w["status"])}{("（" + esc(w["volumes"]) + "）") if w["volumes"] else ""}</td></tr><tr><th>ジャンル</th><td>{esc(w["category"])}</td></tr>
{f'<tr><th>アニメ制作</th><td>{esc(w["studio"])}</td></tr>' if w.get("studio") else ""}</table>'''
    same = [o for o in works if o is not w and o["author"] == w["author"]]
    same_html = (f'<section class="section"><div class="section-head"><h2>✍️ {esc(w["author"])}のほかの作品</h2></div>{work_grid(pg, same)}</section>'
                 if same else "")
    others = "".join(f'<li><a href="{pg.link("works/"+o["slug"]+"/")}">{esc(o["title"])}</a></li>' for o in works if o is not w and o not in same)
    kplus_html = ""
    if w.get("kindle_plus"):
        kp_note = w.get("kindle_plus_note") or "Kindle+（旧Kindle Unlimited）の会員なら、追加料金なしで読めます。"
        kplus_html = (f'<div class="kplus-box"><b>📖 Kindle+の読み放題で読めます</b><p>{esc(kp_note)}</p>'
                      f'<a class="btn btn-sub" href="{esc(amazon_url(KPLUS_URL))}" target="_blank" rel="sponsored noopener">Kindle+の詳細・登録はこちら ↗</a>'
                      f'<p class="small">※読み放題の対象作品は入れ替わることがあります。最新の対象状況はAmazonの商品ページでご確認ください。</p></div>')
    video_html = ""
    if w.get("anime") and not w.get("no_video"):
        items = "".join(
            f'<li><a href="{esc(amazon_url(v["url"]))}" target="_blank" rel="sponsored noopener">{esc(v["label"])}</a></li>'
            for v in w.get("videos", []))
        video_html = (f'<h2>{"映画の映像作品を観たい人へ" if w.get("live_action_only") else "アニメの映像作品を観たい人へ"}</h2>'
                      f'<p>{esc(w.get("video_note") or "アニメ版は、Blu-ray・DVDで手元に残すほか、Prime Videoでレンタル・購入できる場合もあります。")}</p>'
                      + (f'<ul>{items}</ul>' if items else "")
                      + f'<p><a class="btn btn-sub" href="{esc(video_url(w, "dvd"))}" target="_blank" rel="sponsored noopener">Blu-ray・DVDを探す ↗</a> '
                      f'<a class="btn btn-sub" href="{esc(video_url(w, "instant-video"))}" target="_blank" rel="sponsored noopener">Prime Videoで探す ↗</a></p>'
                      f'<p class="small">プライム会員なら、Prime Videoの見放題対象作品を追加料金なしで観られます。'
                      f'<a href="{esc(amazon_url(PRIME_VIDEO_SIGNUP_URL))}" target="_blank" rel="sponsored noopener">プライム会員の無料体験はこちら ↗</a></p>'
                      f'<p class="small">※商品の種類・在庫・配信状況はAmazonのページでご確認ください。</p>')
    w_arts = WORK_ARTS.get(w["slug"], [])
    arts_html = (f'<section class="section"><div class="section-head"><h2>📝 この作品の記事</h2></div>{article_list(pg, w_arts)}</section>'
                 if w_arts else "")
    LASTMOD[pg.path] = max([cfg["founded"]] + [s["checked"] for s in ws_active + ws_past] + [art_mod(a) for a in w_arts])
    past_html = (sale_list(pg, ws_past, "list-past", live=False) if ws_past
                 else '<p class="empty">まだ記録がありません。セールが開催されるたびにここに追加されます。</p>')
    body = f'''<div class="page-head"><div class="crumbs"><a href="{pg.link("")}">トップ</a> › <a href="{pg.link("works/")}">作品一覧</a> › {esc(w["title"])}</div>
<div class="wtags">{tag_badges(work_tags(w))}</div>
<h1>{esc(w["title"])}</h1><p class="lead">{esc(w["summary"])}</p></div>
<div class="layout"><div>
<div class="prose">
<h2>ここが読みどころ</h2><ul>{"".join(f"<li>{esc(p)}</li>" for p in w["points"])}</ul>
<h2>買う前のメモ</h2><p>{esc(w["buy_note"])}</p>
{f'<h2>{"映像化情報" if w.get("live_action_only") else "アニメ情報"}</h2><ul class="alist2">{anime_rows}</ul>' if anime_rows else ""}
<p><a class="btn" href="{esc(work_url(w))}" target="_blank" rel="sponsored noopener">AmazonでKindle版を見る ↗</a></p>
{kplus_html}
{video_html}
<h2>紙で揃えたい人へ</h2>
<p>{esc(w.get("paper_note") or "紙の単行本で揃えたい人は、Amazonの紙版のページもチェックしてみてください。")}</p>
<p><a class="btn btn-sub" href="{esc(paper_url(w))}" target="_blank" rel="sponsored noopener">Amazonで紙版・関連本を見る ↗</a></p>
<p class="small">※紙の新刊は原則として定価販売です。価格・在庫はAmazonの商品ページでご確認ください。</p>
</div>
<section class="section" style="margin-top:32px"><div class="section-head"><h2>🔥 開催中のセール</h2></div>{sale_list(pg, ws_active, "list-active", empty="この作品が対象のセールは現在ありません。")}</section>
{arts_html}
{same_html}
<section class="section"><div class="section-head"><h2>🗂 過去のセール記録</h2></div>{past_html}</section>
</div><aside class="side"><div class="box"><h2>作品データ</h2>{info}</div>
<div class="box"><h2>ほかの作品</h2><ul>{others}</ul></div></aside></div>'''
    # 検索結果に出るタイトル・説明文：開催中のセールがあれば具体的に書く（毎日の自動ビルドで更新）
    def _md(d):
        return f"{int(d[5:7])}/{int(d[8:10])}" if d else ""
    _now = [x for x in ws_active if x in active]
    _vol = w.get("volumes", "").split("（")[0]
    if _now:
        _s = min(_now, key=lambda x: x.get("end") or "9999")
        _lab = "・".join(dict.fromkeys(TYPES[x["type"]][0] for x in _now))
        _end = f'{_md(_s.get("end"))}まで' if _s.get("end") else "開催中"
        title = f'{w["title"]} Kindleセール中【{_lab}・{_end}】'
        desc = (f'{w["title"]}（{w["author"]}・{_vol}）は今Kindleで「{_s["title"]}」の対象（{_end}）。'
                f'運営が読んで選んだおすすめポイント、買う前の注意、アニメ情報、過去のセール記録をまとめています。')
    else:
        title = f'{w["title"]}のKindleセール情報・アニメ情報'
        desc = (f'{w["title"]}（{w["author"]}・{_vol}）のKindleセール情報。運営が読んで選んだおすすめポイント、'
                f'買う前の注意、アニメ情報、過去のセール記録をまとめています。')
    write(pg.path, layout(pg, title, body, desc, nav="works/")); urls.append(pg.path)

# 記事一覧・個別
pg = Page("articles/")
body = f'''<div class="page-head"><div class="crumbs"><a href="{pg.link("")}">トップ</a> › 読みもの</div>
<h1>読みもの</h1><p class="lead">セールを上手に使うためのコラムやガイド。</p></div>{article_list(pg, articles)}'''
write("articles/", layout(pg, "読みもの", body, "運営による作品レビューと、Kindleマンガのセールを上手に使うためのコラム・ガイド。アニメ前に原作を読むべき理由、端末の選び方などを掲載しています。", nav="articles/")); urls.append("articles/")
for a in articles:
    pg = Page(f'articles/{a["slug"]}/')
    rel = "".join(f'<li><a href="{pg.link("articles/"+o["slug"]+"/")}">{esc(o["title"])}</a></li>' for o in articles if o is not a)[:4000]
    work_box = ("".join(
        f'<div class="box"><h2>この記事の作品</h2>{work_card(pg, WORK[ws])}</div>' for ws in a["works"]))
    LASTMOD[pg.path] = art_mod(a)
    art_ld = {"@context": "https://schema.org", "@type": "Article", "headline": a["title"], "description": a["description"],
              "datePublished": a["date"], "dateModified": art_mod(a), "inLanguage": "ja", "image": OGP,
              "mainEntityOfPage": BASE + "/" + pg.path,
              "author": {"@type": "Person", "name": cfg["operator_name"], "url": BASE + "/about/"},
              "publisher": {"@type": "Organization", "name": NAME, "url": BASE + "/"}}
    body = f'''<div class="page-head"><div class="crumbs"><a href="{pg.link("")}">トップ</a> › <a href="{pg.link("articles/")}">読みもの</a></div>
<h1>{esc(a["title"])}</h1><div class="meta">{jdate(a["date"], True)}{("（更新：" + jdate(a["updated"], True) + "）") if a.get("updated") else ""}　文：{esc(cfg["operator_name"])}</div></div>
<div class="layout"><article class="prose">{pg.fix_md_links(a["html"])}</article>
<aside class="side">{work_box}<div class="box"><h2>ほかの読みもの</h2><ul>{rel}</ul></div>
<div class="box"><h2>開催中のセール</h2><p style="margin:0;font-size:14px">いま開催中のセールは<a href="{pg.link("sales/")}">セール一覧</a>からどうぞ。</p></div></aside></div>'''
    write(pg.path, layout(pg, a["title"], body, a["description"], nav="articles/", ld=[art_ld], og_type="article")); urls.append(pg.path)

# 固定ページ（content/pages/*.md）
fixed = {"about": "about/", "privacy": "privacy/", "contact": "contact/"}
for key, path in fixed.items():
    p = pages_md[key]; pg = Page(path)
    h = p["html"]
    for k, v in {"{{SITE_NAME}}": esc(NAME), "{{OPERATOR}}": esc(cfg["operator_name"]),
                 "{{EMAIL}}": esc(cfg["contact_email"]), "{{FOUNDED}}": jdate(cfg["founded"], True),
                 "{{DISCLOSURE}}": esc(DISCLOSURE), "{{TODAY}}": jdate(cfg.get("privacy_updated") or cfg["founded"], True),
                 "{{FORM}}": (f'<a class="btn" href="{esc(cfg["contact_form_url"])}" target="_blank" rel="noopener">お問い合わせフォームを開く ↗</a>' if cfg.get("contact_form_url") else "")}.items():
        h = h.replace(k, v)
    body = f'''<div class="page-head"><div class="crumbs"><a href="{pg.link("")}">トップ</a> › {esc(p["title"])}</div>
<h1>{esc(p["title"])}</h1></div><article class="prose">{pg.fix_md_links(h)}</article>'''
    LASTMOD[path] = cfg.get("privacy_updated") or cfg["founded"]
    write(path, layout(pg, p["title"], body, p.get("description"), nav=path if path == "about/" else None)); urls.append(path)

# 404 / sitemap / robots
pg = Page("")
write("404.html", layout(pg, "ページが見つかりません", f'<div class="page-head"><h1>ページが見つかりません</h1></div><p>お探しのページは移動または削除された可能性があります。<a href="{pg.link("")}">トップへ戻る</a></p>'))
base = cfg["base_url"].rstrip("/")
(OUT / "sitemap.xml").write_text('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' +
    "".join(f"  <url><loc>{base}/{u}</loc><lastmod>{LASTMOD.get(u, SITE_LAST)}</lastmod></url>\n" for u in urls) + "</urlset>\n", encoding="utf-8")
(OUT / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {base}/sitemap.xml\n", encoding="utf-8")
(OUT / ".nojekyll").write_text("")

print(f"✓ ビルド完了 {TODAY}  開催中 {len(active)} / 予定 {len(upcoming)} / 終了 {len(ended)}  記事 {len(articles)}  ページ {len(urls)}"
      + ("  [preview]" if args.preview else ""))
if not cfg.get("associate_tag"):
    print("ℹ associate_tag が未設定のため、Amazonリンクはタグなしで出力されています。", file=sys.stderr)
