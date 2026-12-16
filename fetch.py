#!/usr/bin/env python3
"""產業情報彙整：抓取 sources.json 內所有來源 -> data/items.json -> docs/index.html
只用 Python 標準庫。用法：
  python fetch.py            # 抓取 + 產生網頁
  python fetch.py --build    # 只用現有資料重新產生網頁
  python fetch.py --only undercurrent,fa   # 只抓指定來源 id
設定 ANTHROPIC_API_KEY 環境變數時，會自動把日文/英文標題翻成繁中並產生每日重點。
"""
import argparse, json, os, re, sys, time, urllib.request, urllib.parse, html, hashlib
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
import xml.etree.ElementTree as ET

ROOT = os.path.dirname(os.path.abspath(__file__))
SRC_FILE = os.path.join(ROOT, "sources.json")
TAG_FILE = os.path.join(ROOT, "tags.json")
ITEMS_FILE = os.path.join(ROOT, "data", "items.json")
PRICE_FILE = os.path.join(ROOT, "data", "prices.json")
OUT_FILE = os.path.join(ROOT, "docs", "index.html")
TPL_FILE = os.path.join(ROOT, "template.html")
KEEP_DAYS = 90
MAX_PER_SOURCE = 25
TZ = timezone(timedelta(hours=8))
UA = "Mozilla/5.0 (compatible; IndustryNewsBot/1.0)"
NAV_WORDS = re.compile(r"^(home|top|menu|login|log in|sign in|contact|about|privacy|sitemap|search|more|next|prev|"
                       r"ホーム|トップ|お問い合わせ|サイトマップ|プライバシー|個人情報|会社概要|採用|English|"
                       r"首頁|關於我們|聯絡我們|網站導覽|隱私|登入|更多|會員|訂閱)", re.I)


JUNK_TITLE = re.compile(r"升級或更換|更換.{0,4}瀏覽器|瀏覽器.{0,6}(版本|升級)|enable javascript|upgrade your browser|cookie (policy|settings)|隱私權政策|使用條款", re.I)
# 站內導覽常見的社群/瀏覽器下載連結，不是文章
JUNK_HOST = re.compile(r"^((www|l|m)\.)?(facebook|instagram|twitter|x|line|threads)\.(com|me)$|^(www\.)?(microsoft|mozilla|apple|adobe)\.com$", re.I)


def is_junk(title, url):
    host = urllib.parse.urlparse(url).netloc.lower()
    return bool(JUNK_TITLE.search(title)) or bool(JUNK_HOST.search(host))


def now():
    return datetime.now(TZ)


def http_get(url, timeout=20, retries=3):
    """逾時或暫時性錯誤時重試(等待時間逐次加長：30s/45s/60s，間隔 3s/6s)"""
    last = None
    for n in range(retries):
        try:
            return _http_get(url, max(timeout, 30) + 15 * n if retries > 1 else timeout)
        except urllib.error.HTTPError as e:
            if e.code not in (429, 500, 502, 503, 504):
                raise
            last = e
        except Exception as e:  # 逾時、連線重置、DNS 暫時失敗
            last = e
        time.sleep(3 * (n + 1))
    raise last


def _http_get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "zh-TW,ja,en;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read(3_000_000)
        ctype = r.headers.get("Content-Type", "")
    m = re.search(r"charset=([\w-]+)", ctype, re.I) or re.search(rb'charset=["\']?([\w-]+)', raw[:4000], re.I)
    enc = (m.group(1).decode() if isinstance(m.group(1), bytes) else m.group(1)) if m else "utf-8"
    for e in (enc, "utf-8", "cp932", "big5"):
        try:
            return raw.decode(e), r.geturl()
        except Exception:
            continue
    return raw.decode("utf-8", "replace"), url


def clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", s or ""))).strip()


# ---------- RSS / Atom ----------
def parse_feed(text, base):
    text = re.sub(r"^\s*<\?xml[^>]*\?>", "", text.strip())
    root = ET.fromstring(text)
    out = []
    for el in root.iter():
        tag = el.tag.split("}")[-1]
        if tag not in ("item", "entry"):
            continue
        g = lambda n: next((c for c in el if c.tag.split("}")[-1] == n), None)
        t = g("title")
        link = g("link")
        href = ""
        if link is not None:
            href = link.get("href") or (link.text or "")
        d = next((x for x in (g("pubDate"), g("published"), g("updated"), g("date")) if x is not None), None)
        dt = None
        if d is not None and d.text:
            try:
                dt = parsedate_to_datetime(d.text)
            except Exception:
                try:
                    dt = datetime.fromisoformat(d.text.strip().replace("Z", "+00:00"))
                except Exception:
                    dt = None
        if dt and dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        if t is not None and href:
            out.append({"title": clean(t.text), "url": urllib.parse.urljoin(base, href.strip()),
                        "date": dt.astimezone(TZ).isoformat() if dt else None})
    return out


class LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links, self.feeds, self._href, self._buf, self._skip = [], [], None, [], 0

    def handle_starttag(self, tag, a):
        a = dict(a)
        if tag in ("script", "style", "nav", "footer", "header"):
            self._skip += 1
        if tag == "link" and a.get("rel") == "alternate" and "xml" in (a.get("type") or "") + (a.get("href") or ""):
            self.feeds.append(a.get("href"))
        if tag == "a" and a.get("href"):
            self._href, self._buf = a["href"], []

    def handle_endtag(self, tag):
        if tag in ("script", "style", "nav", "footer", "header"):
            self._skip = max(0, self._skip - 1)
        if tag == "a" and self._href:
            if not self._skip:
                self.links.append((self._href, clean("".join(self._buf))))
            self._href = None

    def handle_data(self, d):
        if self._href is not None:
            self._buf.append(d)


def scrape_links(text, base):
    p = LinkParser()
    p.feed(text)
    host = urllib.parse.urlparse(base).netloc
    seen, out = set(), []
    for href, title in p.links:
        if href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        url = urllib.parse.urljoin(base, href).split("#")[0]
        pu = urllib.parse.urlparse(url)
        cjk = bool(re.search(r"[぀-ヿ一-鿿]", title))
        if len(title) < (8 if cjk else 20) or NAV_WORDS.match(title):
            continue
        if re.search(r"\.(jpg|png|gif|css|js|zip)$", pu.path, re.I) or pu.path in ("", "/"):
            continue
        if url in seen:
            continue
        seen.add(url)
        out.append({"title": title, "url": url, "date": None, "ext": pu.netloc != host})
    return out, p.feeds


def fetch_source(s):
    base = s["url"]
    kind = s.get("type", "auto")
    items, how = [], ""
    text, final = http_get(base)
    if kind in ("auto", "rss"):
        candidates = [base] if kind == "rss" else []
        links, feeds = scrape_links(text, final)
        candidates += [urllib.parse.urljoin(final, f) for f in feeds]
        if kind == "auto":
            root = f"{urllib.parse.urlparse(final).scheme}://{urllib.parse.urlparse(final).netloc}"
            candidates += [root + p for p in ("/feed", "/rss", "/rss.xml", "/feed/")]
        for c in candidates:
            try:
                t, f = (text, final) if c == base else http_get(c, 12, 1)
                if "<rss" in t[:3000] or "<feed" in t[:3000] or "<rdf" in t[:3000].lower():
                    items = parse_feed(t, f)
                    how = "rss"
                    if items:
                        break
            except Exception:
                continue
        if not items:
            items, how = links, "html"
    else:
        items, _ = scrape_links(text, final)
        how = "html"
    return items[:MAX_PER_SOURCE], how


def autotag(rules, s, title):
    tags = list(s.get("tags", []))
    low = title.lower()
    for tag, kws in rules.items():
        if tag not in tags and any(k.lower() in low for k in kws):
            tags.append(tag)
    return tags


# ---------- 可選：AI 翻譯與每日重點 ----------
def ai_enrich(new_items):
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key or not new_items:
        return {}, ""
    foreign = [i for i in new_items if i["lang"] != "zh"][:80]
    prompt = ("你是水產與食品產業分析師。以下是今日新抓到的標題(JSON)。請回傳 JSON 物件："
              '{"zh":{"<id>":"繁體中文標題翻譯"},"digest":"以繁體中文條列今日 5~8 個最值得水產食品業者注意的重點，每點一行，開頭用「・」"}。'
              "zh 只需翻譯 lang 不是 zh 的項目。只輸出 JSON。\n"
              + json.dumps([{"id": i["id"], "lang": i["lang"], "src": i["source"], "title": i["title"]}
                            for i in (foreign + [x for x in new_items if x["lang"] == "zh"][:40])], ensure_ascii=False))
    body = json.dumps({"model": os.environ.get("NEWS_MODEL", "claude-haiku-5-5"), "max_tokens": 4000,
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=body, headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            txt = json.load(r)["content"][0]["text"]
        data = json.loads(re.search(r"\{.*\}", txt, re.S).group(0))
        return data.get("zh", {}), data.get("digest", "")
    except Exception as e:
        print("AI 摘要略過：", e)
        return {}, ""


# ---------- 原料行情：農業部開放資料(漁產品批發市場交易行情) ----------
PRICE_API = "https://data.moa.gov.tw/Service/OpenData/FromM/AquaticTransData.aspx"
PRICE_KEEP_DAYS = 365


def roc_to_iso(d):
    d = str(d)
    return f"{int(d[:-4]) + 1911}-{d[-4:-2]}-{d[-2:]}"


def update_prices():
    """每天抓最新行情，依魚種彙整成日序列(各市場以交易量加權平均)，累積存檔。"""
    db = json.load(open(PRICE_FILE, encoding="utf-8")) if os.path.exists(PRICE_FILE) else {"series": {}, "markets": {}}
    raw = json.loads(http_get(PRICE_API, 60)[0])
    agg = {}
    for r in raw:
        try:
            fish, date = r["魚貨名稱"].strip(), roc_to_iso(r["交易日期"])
            price, vol = float(r["平均價"] or 0), float(r["交易量"] or 0)
        except Exception:
            continue
        if price <= 0:
            continue
        a = agg.setdefault((fish, date), [0.0, 0.0, 0.0, 0])
        a[0] += price * vol; a[1] += vol; a[2] += price; a[3] += 1
    latest = max((d for _, d in agg), default=None)
    for (fish, date), a in agg.items():
        price = a[0] / a[1] if a[1] else a[2] / a[3]
        db["series"].setdefault(fish, {})[date] = [round(price, 1), round(a[1], 1)]
    mk = {}
    for r in raw:
        try:
            if roc_to_iso(r["交易日期"]) == latest and float(r["平均價"] or 0) > 0:
                mk.setdefault(r["魚貨名稱"].strip(), []).append([r["市場名稱"], float(r["平均價"]), float(r["交易量"] or 0)])
        except Exception:
            pass
    db["markets"] = {k: sorted(v, key=lambda x: -x[2])[:8] for k, v in mk.items()}
    db["latest"] = latest
    cutoff = (now() - timedelta(days=PRICE_KEEP_DAYS)).strftime("%Y-%m-%d")
    for fish in list(db["series"]):
        db["series"][fish] = {d: v for d, v in db["series"][fish].items() if d >= cutoff}
    json.dump(db, open(PRICE_FILE, "w", encoding="utf-8"), ensure_ascii=False)
    print(f"行情：{len(db['series'])} 種魚，最新交易日 {latest}")
    return db


def load_prices():
    if not os.path.exists(PRICE_FILE):
        return None
    db = json.load(open(PRICE_FILE, encoding="utf-8"))
    return {"latest": db.get("latest"), "markets": db.get("markets", {}),
            "series": {f: sorted([d, v[0], v[1]] for d, v in ser.items()) for f, ser in db["series"].items()}}


def build_html(db, cfg):
    tpl = open(TPL_FILE, encoding="utf-8").read()
    payload = {"updated": db["updated"], "digest": db.get("digest", ""), "items": db["items"],
               "sources": cfg["sources"], "status": db.get("status", {}), "prices": load_prices()}
    data = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    os.makedirs(os.path.dirname(OUT_FILE), exist_ok=True)
    open(OUT_FILE, "w", encoding="utf-8").write(tpl.replace("/*__DATA__*/null", data))
    print("已產生", OUT_FILE, f"({len(db['items'])} 則)")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", action="store_true")
    ap.add_argument("--only")
    a = ap.parse_args()
    cfg = json.load(open(SRC_FILE, encoding="utf-8"))
    rules = json.load(open(TAG_FILE, encoding="utf-8"))
    os.makedirs(os.path.dirname(ITEMS_FILE), exist_ok=True)
    db = json.load(open(ITEMS_FILE, encoding="utf-8")) if os.path.exists(ITEMS_FILE) else {"items": [], "status": {}}

    if not a.build:
        only = set(a.only.split(",")) if a.only else None
        todo = [s for s in cfg["sources"] if s.get("enabled", True) and s.get("url")
                and s.get("type") != "link" and (not only or s["id"] in only)]
        known = {i["id"]: i for i in db["items"]}
        today = now().isoformat(timespec="seconds")
        new_items = []

        def work(s):
            try:
                return s, fetch_source(s), None
            except Exception as e:
                return s, ([], ""), str(e)[:120]

        with ThreadPoolExecutor(8) as ex:
            for s, (items, how), err in ex.map(work, todo):
                db["status"][s["id"]] = {"ok": err is None and bool(items), "how": how, "count": len(items),
                                         "error": err, "at": today}
                print(("OK  " if not err and items else "FAIL"), s["name"], how, len(items), err or "")
                for it in items:
                    if is_junk(it["title"], it["url"]):
                        continue
                    iid = hashlib.md5(it["url"].encode()).hexdigest()[:12]
                    if iid in known:
                        continue
                    rec = {"id": iid, "source_id": s["id"], "source": s["name"], "topic": s["topic"],
                           "lang": s.get("lang", "zh"), "priority": bool(s.get("priority")),
                           "title": it["title"], "url": it["url"], "date": it["date"] or today,
                           "first_seen": today, "tags": autotag(rules, s, it["title"])}
                    known[iid] = rec
                    new_items.append(rec)
        zh, digest = ai_enrich(new_items)
        for i in new_items:
            if i["id"] in zh:
                i["title_zh"] = zh[i["id"]]
        cutoff = (now() - timedelta(days=KEEP_DAYS)).isoformat()
        db["items"] = sorted((i for i in known.values() if i["date"] >= cutoff and not is_junk(i["title"], i["url"])),
                             key=lambda x: x["date"], reverse=True)
        db["updated"] = today
        if digest:
            db["digest"] = digest
        json.dump(db, open(ITEMS_FILE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        print(f"新增 {len(new_items)} 則")
    if not a.build:
        try:
            update_prices()
        except Exception as e:
            print("行情更新失敗：", e)
    db.setdefault("updated", now().isoformat(timespec="seconds"))
    build_html(db, cfg)


if __name__ == "__main__":
    main()
