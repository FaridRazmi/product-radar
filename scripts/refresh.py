#!/usr/bin/env python3
"""Auto-refresh product-radar/data.json from live sources.

Sources scraped server-side (no browser needed):
- FindNiche TikTok MY trending pages (server-rendered tables)
- Accio Shopee MY report (server-rendered text stats)
- EchoTik RSS (latest weekly report link)
- Involve Asia blog article (static; date detected from page)

Fallback: any source that fails keeps its previous data.json values.
"""
import json, re, sys, urllib.request, datetime, pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/125 Safari/537.36"}

def get(url):
    req = urllib.request.Request(url, headers=UA)
    return urllib.request.urlopen(req, timeout=40).read().decode("utf-8", "ignore")

def cell(text):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", text)).strip()

# ---------- FindNiche ----------
def findniche(slug):
    """Return list of dicts: name, price, total_units, orders_7d, gmv."""
    h = get(f"https://findniche.com/tiktok/{slug}")
    rows = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", h, re.S):
        tds = re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)
        if len(tds) < 5:
            continue
        name = cell(tds[1])
        price = cell(tds[2])
        total = cell(tds[3])
        d7 = cell(tds[4])
        gmv = cell(tds[5]) if len(tds) > 5 else ""
        if not name or name.lower().startswith("rank"):
            continue
        rows.append({"name": name, "price": price, "total_units": total,
                     "orders_7d": d7, "gmv": gmv})
    return rows

# ---------- Accio ----------
def accio(url):
    """Extract product stat sentences with month context."""
    h = get(url)
    text = re.sub(r"<[^>]+>", " ", h)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"(\d)\.(\d)", r"\1<DOT>\2", text)  # protect decimal points
    stats = []
    # sentences with "moved/reached N units ... at RM X / month YYYY"
    for m in re.finditer(r"(?:^|[.!?])\s*([^.]*?\b(?:moved|reached)\b[^.]*?\bunits\b[^.]*?\.)", text):
        s = re.sub(r"\s*\[\d+\]\s*", " ", m.group(1).strip()).replace("<DOT>", ".")
        month = re.search(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+20\d\d", s)
        stats.append({"sentence": s, "month": month.group(0) if month else None})
    return stats

# ---------- EchoTik ----------
def clean(s):
    s = re.sub(r"<!\[CDATA\[|\]\]>", "", s)
    return cell(s)

def echotik_latest_weekly():
    e = get("https://www.echotik.live/blog/rss")
    items = re.findall(r"<item>(.*?)</item>", e, re.S)
    for it in items:
        title = clean(re.search(r"<title>(.*?)</title>", it, re.S).group(1))
        link = re.search(r"<link>(.*?)</link>", it)
        pub = re.search(r"<pubDate>(.*?)</pubDate>", it)
        t = title.lower()
        # accept only a dated weekly GMV/report article, not generic evergreen pages
        if "weekly" in t and ("report" in t or "gmv" in t) and re.search(r"(aug|sep|oct|nov|dec|jan|feb|mar|apr|may|jun|jul)", t) is None:
            continue
        if "weekly" in t and ("report" in t or "gmv" in t):
            return {"title": title, "url": link.group(1).strip() if link else None,
                    "date": pub.group(1).strip() if pub else None}
    return None

# ---------- Involve Asia ----------
def involve_asia_date(url):
    h = get(url)
    m = re.search(r'"datePublished"\s*:\s*"([^"]+)"', h)
    if m:
        return m.group(1)[:10]
    m = re.search(r"(January|February|March|April|May|June|July|August|September|October|November|December)\s+\d{1,2},\s+20\d\d", re.sub(r"<[^>]+>", " ", h))
    return m.group(0) if m else None

def main():
    data_path = ROOT / "data.json"
    data = json.loads(data_path.read_text())
    today = datetime.date.today().isoformat()
    notes = []

    # FindNiche -> products ranks 5-7 (TikTok Shop MY home supplies)
    try:
        rows = findniche("trending-home-supplies-products-my")[:3]
        assert rows, "no rows parsed"
        new_p = []
        for i, r in enumerate(rows):
            new_p.append({
                "rank": 5 + i,
                "name": r["name"],
                "platform": "TikTok Shop MY",
                "category": "Home supplies",
                "price": r["price"],
                "proof": f"{r['orders_7d']} orders in 7 days, {r['total_units']} units sold, GMV {r['gmv']} (FindNiche, refreshed {today})",
                "angle": "Live trending home-supplies item on TikTok Shop MY",
            })
        # re-rank remaining products after position 7
        rest = [p for p in data["products"] if p["rank"] > 7]
        # dedupe by name (safety against earlier duplicate commits)
        seen, top4 = set(), []
        for p in data["products"]:
            if p["rank"] <= 4 and p["name"] not in seen:
                seen.add(p["name"])
                top4.append(p)
        data["products"] = top4 + new_p + rest
        for i, p in enumerate([p for p in data["products"] if p["rank"] > 4]):
            p["rank"] = 5 + i
        src = next((s for s in data["sources"] if "FindNiche" in s["label"]), None)
        if src:
            src["label"] = f"FindNiche: Top Home Supplies TikTok MY (refreshed {today})"
        notes.append(f"FindNiche OK: {len(rows)} rows")
    except Exception as ex:
        notes.append(f"FindNiche FAIL (kept old): {ex}")

    # Accio -> ranks 8-9 proof refresh
    try:
        stats = accio("https://accio.com/wow/business-shopee-malaysia-top-selling-products-2026.html")
        earbud = next((s for s in stats if "earbud" in s["sentence"].lower()), None)
        masks = next((s for s in stats if "sheet mask" in s["sentence"].lower()), None)
        for p in data["products"]:
            if p["rank"] == 8 and earbud:
                p["proof"] = f"{earbud['sentence']} (Accio, refreshed {today})"
            if p["rank"] == 9 and masks:
                p["proof"] = f"{masks['sentence']} (Accio, refreshed {today})"
        notes.append(f"Accio OK: {len(stats)} stat sentences")
    except Exception as ex:
        notes.append(f"Accio FAIL (kept old): {ex}")

    # EchoTik -> rank 4: check for newer weekly report
    try:
        wk = echotik_latest_weekly()
        if wk and wk["url"]:
            p4 = next((p for p in data["products"] if p["rank"] == 4), None)
            if p4:
                p4["proof"] = f"EchoTik weekly ranking estimate: {wk['title']} ({wk['date']})"
            src = next((s for s in data["sources"] if "EchoTik" in s["label"]), None)
            if src:
                src["label"] = f"EchoTik: {wk['title']}"
                src["url"] = wk["url"]
            notes.append(f"EchoTik OK: {wk['title'][:60]}")
        else:
            notes.append("EchoTik: no newer weekly report found (kept old)")
    except Exception as ex:
        notes.append(f"EchoTik FAIL (kept old): {ex}")

    # Involve Asia -> detect article date, update labels if changed
    try:
        d = involve_asia_date("https://involve.asia/blog/top-selling-tiktok-shop-affiliate-products-malaysia/")
        notes.append(f"Involve Asia article date: {d}")
        src = next((s for s in data["sources"] if "Involve Asia" in s["label"]), None)
        if d and src:
            src["label"] = f"Involve Asia: 30 top-selling TikTok Shop affiliate products MY (published {d})"
    except Exception as ex:
        notes.append(f"Involve Asia FAIL (kept old): {ex}")

    data["updated"] = today
    data_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    print(f"updated={today}")
    for n in notes:
        print(" -", n)

if __name__ == "__main__":
    sys.exit(main())
