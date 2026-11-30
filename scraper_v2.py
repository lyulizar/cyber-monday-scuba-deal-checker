#!/usr/bin/env python3
"""Scuba Cyber Monday deal checker.
Setup:  pip install requests beautifulsoup4
Run:    python scraper_v2.py                (scrape today, update history, write report.html)
        python scraper_v2.py --wayback      (also backfill the last 30 days from the Wayback Machine)
Run it daily (cron / Task Scheduler) and the 30-day history fills itself in.
"""
from difflib import SequenceMatcher
import argparse, datetime as dt, html, json, re, sqlite3, time
import requests
from bs4 import BeautifulSoup

UA = {"User-Agent": "Mozilla/5.0 (personal price-check prototype)"}
# Shopify stores expose /products.json (price + compare_at_price). Others fall back to JSON-LD on PAGES.
SHOPS = ["https://www.paragondivestore.com", "https://www.lostwinds.com",
         "https://www.diversdirect.com", "https://www.divecatalog.com"]
PAGES = {"https://www.scuba.com": ["https://www.scuba.com/cm/l/Scuba-Gear"]}
SKIP = re.compile(r"course|training|travel|trip|rental|gift card|service", re.I)
APPAREL = re.compile(r"\b(socks?|headbands?|t-?shirts?|tees?|hoodies?|sweatshirts?|hats?|beanies?|ball caps?|baseball caps?|caps? hat|tank tops?|apparel|apparels|jerseys?|polos?|leggings?|swimwear|bikinis?|board shorts)\b", re.I)
KEEP = re.compile(r"glove|wetsuit|shorts|boot|bootie|booty", re.I)   # gear-like apparel that stays
MIN_OFF = 5.0      # only show deals above this % off
DB = "prices.db"
def wanted(r):
    text = f"{r['title']} {r.get('ptype','')}"
    return bool(KEEP.search(text)) or not APPAREL.search(text)
TODAY = dt.date.today().isoformat()

def key_of(title, vendor, barcode, sku):
    if barcode and len(barcode) >= 8: return "upc:" + barcode
    return "t:" + re.sub(r"[^a-z0-9]", "", f"{vendor}{title}".lower())

def num(x):
    try: v = float(str(x).replace(",", "").replace("$", "")); return v if v > 0 else None
    except (TypeError, ValueError): return None

def shopify(base, max_pages=8):
    rows = []
    for p in range(1, max_pages + 1):
        r = requests.get(f"{base}/products.json", params={"limit": 250, "page": p}, headers=UA, timeout=30)
        if r.status_code != 200 or "json" not in r.headers.get("content-type", ""): return rows or None
        prods = r.json().get("products", [])
        if not prods: break
        for pr in prods:
            if SKIP.search(f"{pr.get('product_type','')} {' '.join(pr.get('tags',[]) if isinstance(pr.get('tags'),list) else [pr.get('tags','')])}"): continue
            v = next((v for v in pr["variants"] if v.get("available")), pr["variants"][0])
            price, lst = num(v.get("price")), num(v.get("compare_at_price"))
            if not price: continue
            rows.append(dict(shop=base, title=pr["title"], vendor=pr.get("vendor", ""), ptype=pr.get("product_type", ""),
                             url=f"{base}/products/{pr['handle']}", price=price,
                             list=lst if lst and lst > price else None,
                             key=key_of(pr["title"], pr.get("vendor", ""), v.get("barcode"), v.get("sku"))))
        time.sleep(1)
    return rows

def parse_price(htm):
    """Price from JSON-LD offers, else og/product price meta."""
    soup = BeautifulSoup(htm, "html.parser")
    for s in soup.find_all("script", type="application/ld+json"):
        try: data = json.loads(s.string or "")
        except Exception: continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            d = stack.pop()
            if isinstance(d, dict):
                off = d.get("offers")
                if off:
                    off = off[0] if isinstance(off, list) else off
                    p = num(off.get("price") or off.get("lowPrice"))
                    if p: return p
                stack += list(d.values())
            elif isinstance(d, list): stack += d
    m = soup.find("meta", property=re.compile(r"(og|product):price:amount"))
    return num(m["content"]) if m and m.get("content") else None

def jsonld_page(base, url):
    rows = []
    soup = BeautifulSoup(requests.get(url, headers=UA, timeout=30).text, "html.parser")
    for s in soup.find_all("script", type="application/ld+json"):
        try: data = json.loads(s.string or "")
        except Exception: continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            d = stack.pop()
            if isinstance(d, dict):
                if d.get("@type") == "Product" and d.get("offers"):
                    off = d["offers"][0] if isinstance(d["offers"], list) else d["offers"]
                    price = num(off.get("price"))
                    if price: rows.append(dict(shop=base, title=d.get("name", ""), vendor=(d.get("brand") or {}).get("name", "") if isinstance(d.get("brand"), dict) else "", ptype="", url=d.get("url", url), price=price, list=None,
                                               key=key_of(d.get("name", ""), (d.get("brand") or {}).get("name", "") if isinstance(d.get("brand"), dict) else "", d.get("gtin13") or d.get("gtin"), d.get("sku"))))
                stack += list(d.values())
            elif isinstance(d, list): stack += d
    return rows

def db():
    c = sqlite3.connect(DB)
    c.execute("""CREATE TABLE IF NOT EXISTS prices(day TEXT, shop TEXT, key TEXT, title TEXT, url TEXT,
                 price REAL, list REAL, source TEXT, PRIMARY KEY(day, shop, key, source))""")
    return c

def save(c, rows, day, source):
    c.executemany("INSERT OR REPLACE INTO prices VALUES(?,?,?,?,?,?,?,?)",
                  [(day, r["shop"], r["key"], r["title"], r["url"], r["price"], r["list"], source) for r in rows])
    c.commit()

def wayback(c, rows, limit=40):
    """Backfill up to 30 days of prices for the biggest discounts using archived product pages."""
    start = (dt.date.today() - dt.timedelta(days=30)).strftime("%Y%m%d")
    for r in sorted([r for r in rows if r["list"]], key=lambda r: r["list"] - r["price"], reverse=True)[:limit]:
        try:
            cdx = requests.get("https://web.archive.org/cdx/search/cdx", params=dict(
                url=r["url"], **{"from": start}, output="json", filter="statuscode:200", collapse="timestamp:8", limit=6), timeout=30).json()
            for row in cdx[1:]:
                ts = row[1]
                h = requests.get(f"https://web.archive.org/web/{ts}id_/{r['url']}", headers=UA, timeout=30).text
                p = parse_price(h)
                if p: save(c, [dict(r, price=p, list=None)], dt.datetime.strptime(ts[:8], "%Y%m%d").date().isoformat(), "wayback")
                time.sleep(1)
        except Exception as e: print("wayback skip:", r["url"], e)

def judge(price, lst, others_min, lo, hi, days):
    refs = [x for x in (others_min, lo) if x]
    if not refs: return "unverified", None, False
    ref = min(refs); gap = (ref - price) / ref
    v = "real" if gap >= .03 else "fair" if gap >= -.03 else "gimmick"
    inflated = bool(lst and hi and days >= 7 and hi < lst * .95)   # list price never actually charged recently
    return v, round(gap * 100, 1), inflated

def tnorm(r):
    t = r["title"].lower()
    for w in re.split(r"\W+", (r.get("vendor") or "").lower()):
        if w: t = re.sub(r"\b%s\b" % re.escape(w), " ", t)
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())

def competitors(r, rows, by_vendor):
    """Other shops' CURRENT listings of the same item (exact UPC/title key, else fuzzy title within same brand)."""
    ex = [o for o in rows if o["shop"] != r["shop"] and o["key"] == r["key"]]
    if ex: return ex, "exact"
    v = (r.get("vendor") or "").lower().strip()
    if not v: return [], "none"
    t, fz = tnorm(r), []
    for o in by_vendor.get(v, []):
        if o["shop"] != r["shop"]:
            u = tnorm(o)
            if sorted(t.split()) == sorted(u.split()) or SequenceMatcher(None, t, u).ratio() >= 0.9: fz.append(o)
    return fz, "possible"

def analyze(c, rows):
    since = (dt.date.today() - dt.timedelta(days=30)).isoformat()
    by_vendor = {}
    for o in rows: by_vendor.setdefault((o.get("vendor") or "").lower().strip(), []).append(o)
    out = []
    for r in rows:
        if not r["list"]: continue
        off = round(100 * (1 - r["price"] / r["list"]), 1)
        if off <= MIN_OFF: continue
        comp, how = competitors(r, rows, by_vendor)
        best_other = min(comp, key=lambda o: o["price"]) if comp else None
        lo, hi, n = c.execute("SELECT MIN(price),MAX(price),COUNT(DISTINCT day) FROM prices WHERE key=? AND shop=? AND day>=? AND day<?",
                              (r["key"], r["shop"], since, TODAY)).fetchone()
        v, gap, infl = judge(r["price"], r["list"], best_other["price"] if best_other else None, lo, hi, n or 0)
        not_best = bool(best_other and best_other["price"] < r["price"])
        out.append(dict(r, verdict=v, gap=gap, inflated=infl, off=off, hist_days=n or 0, low30=lo, match=how, n_comp=len(comp),
                        not_best=not_best, comp_price=best_other["price"] if best_other else None,
                        comp_url=best_other["url"] if best_other else None, comp_shop=best_other["shop"] if best_other else None))
    order = {"best": 0, "unchecked": 1, "notbest": 2}
    st = lambda x: "notbest" if x["not_best"] else ("best" if x["n_comp"] else "unchecked")
    return sorted(out, key=lambda x: (order[st(x)], -x["off"]))

def report(rows, path="report.html"):
    e = html.escape
    body, nb = [], sum(r["not_best"] for r in rows)
    for r in rows:
        if r["not_best"]:
            d = 100 * (r["price"] - r["comp_price"]) / r["price"]
            chk = ("<b class=bad>&#10007; NOT BEST PRICE</b><br>$%.2f at <a href='%s'>%s</a> (%.0f%% cheaper)%s" %
                   (r["comp_price"], e(r["comp_url"]), e(r["comp_shop"].split("//")[1]), d, " <small>(possible match, verify)</small>" if r["match"] == "possible" else ""))
        elif r["n_comp"]:
            chk = "<b class=ok>&#10003; BEST PRICE</b><br><small>vs %d other listing(s)%s</small>" % (r["n_comp"], ", possible match" if r["match"] == "possible" else "")
        else:
            chk = "<span class=mut>Not found at other shops</span>"
        infl = "<br><small>original price not seen in last 30d: inflated anchor</small>" if r["inflated"] else ""
        hist = "%dd history%s" % (r["hist_days"], ", low $%.2f" % r["low30"] if r["low30"] else "")
        body.append("<tr><td><a href='%s'>%s</a><br><small>%s</small></td><td><s>$%.2f</s></td><td><b>$%.2f</b></td><td>%s%%</td><td>%s</td><td><small>%s</small>%s</td></tr>" % (
                    e(r["url"]), e(r["title"][:70]), e(r["shop"].split("//")[1]), r["list"], r["price"], r["off"], chk, hist, infl))
    css = ("body{font:14px system-ui;margin:20px}table{border-collapse:collapse;width:100%}td,th{border-bottom:1px solid #ddd;padding:6px 8px;text-align:left;vertical-align:top}"
           ".ok{color:#0b7a3e}.bad{color:#b42318}.mut,small{color:#777}")
    open(path, "w").write("<!doctype html><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Scuba deals %s</title><style>%s</style>"
                          "<h2>Scuba deals over %d%% off (%s)</h2><p>%d deals shown, %d are <b class=bad>not the best price</b> across the shops checked. "
                          "Competitor prices are today's listed prices, discounted or not.</p>"
                          "<table><tr><th>Item<th>List<th>Now<th>Off<th>Best price?<th>History</tr>%s</table>" % (TODAY, css, MIN_OFF, TODAY, len(rows), nb, "".join(body)))

if __name__ == "__main__":
    ap = argparse.ArgumentParser(); ap.add_argument("--wayback", action="store_true"); a = ap.parse_args()
    rows = []
    for base in SHOPS:
        try:
            got = shopify(base)
            print(f"{base}: {'Shopify, ' + str(len(got)) if got else 'not Shopify, add its listing URLs to PAGES'} items")
            rows += got or []
        except Exception as ex: print(base, "failed:", ex)
    for base, urls in PAGES.items():
        for u in urls:
            try: rows += jsonld_page(base, u)
            except Exception as ex: print(u, "failed:", ex)
    rows = [r for r in rows if wanted(r)]
    c = db()
    if a.wayback: wayback(c, rows)
    result = analyze(c, rows)      # analyze BEFORE saving today so history excludes today
    save(c, rows, TODAY, "live")
    report(result); json.dump(result, open("deals.json", "w"), indent=1)
    print(f"{len(result)} discounted items -> report.html, deals.json")
