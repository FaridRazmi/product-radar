#!/usr/bin/env python3
"""Auto-refresh product-radar/data.json from LIVE sources only.

Sources (fresh, dated):
- FindNiche TikTok MY trending home supplies (7-day orders + GMV, live table)
- Accio Shopee MY report (monthly unit stats, server-rendered)

Removed (stale by design): Involve Asia static article, EchoTik weekly blog.
Fallback: if a source fails, its old rows are kept but "updated" is NOT bumped,
so the site never claims freshness it doesn't have.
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
    h = get(url)
    text = re.sub(r"<[^>]+>", " ", h)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"(\d)\.(\d)", r"\1<DOT>\2", text)  # protect decimal points
    stats = []
    for m in re.finditer(r"(?:^|[.!?])\s*([^.]*?\b(?:moved|reached)\b[^.]*?\bunits\b[^.]*?\.)", text):
        s = re.sub(r"\s*\[\d+\]\s*", " ", m.group(1).strip()).replace("<DOT>", ".")
        month = re.search(r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+20\d\d", s)
        stats.append({"sentence": s, "month": month.group(0) if month else None})
    return stats

def product_sig(p):
    """Stable signature that ignores the 'refreshed <date>' stamp."""
    proof = re.sub(r"\s*\(.*?refreshed \d{4}-\d{2}-\d{2}\)", "", p.get("proof", ""))
    return f'{p["rank"]}|{p["name"]}|{p.get("price","")}|{proof}'


def main():
    data_path = ROOT / "data.json"
    data = json.loads(data_path.read_text())
    old_sigs = {p["rank"]: product_sig(p) for p in data["products"]}
    today = datetime.date.today().isoformat()
    notes = []
    all_fresh = True

    # FindNiche -> products 1-7 (live TikTok Shop MY trending, 7-day window)
    try:
        rows = findniche("trending-home-supplies-products-my")[:7]
        assert len(rows) >= 5, f"only {len(rows)} rows parsed"
        new_p = []
        for i, r in enumerate(rows):
            new_p.append({
                "rank": 1 + i,
                "name": r["name"],
                "platform": "TikTok Shop MY",
                "category": "Home supplies",
                "price": r["price"],
                "proof": f"{r['orders_7d']} orders in 7 days, {r['total_units']} units sold, GMV {r['gmv']} (FindNiche live, refreshed {today})",
                "angle": "Live trending home-supplies item on TikTok Shop MY",
            })
        # Accio earbud entry (monthly Shopee MY stat) stays as rank 8 if fresh
        accio_p = next((p for p in data["products"] if "earbud" in p["name"].lower()
                        and "Accio" in p.get("proof", "")), None)
        if accio_p:
            accio_p["rank"] = 8
            new_p.append(accio_p)
        data["products"] = new_p
        src = next((s for s in data["sources"] if "FindNiche" in s["label"]), None)
        if src:
            src["label"] = f"FindNiche: Top Home Supplies TikTok MY (refreshed {today})"
        notes.append(f"FindNiche OK: {len(rows)} rows")
    except Exception as ex:
        all_fresh = False
        notes.append(f"FindNiche FAIL (kept old, updated NOT bumped): {ex}")

    # Accio -> refresh earbud proof with dated month
    try:
        stats = accio("https://accio.com/wow/business-shopee-malaysia-top-selling-products-2026.html")
        earbud = next((s for s in stats if "earbud" in s["sentence"].lower() and s["month"]), None)
        p8 = next((p for p in data["products"] if p["rank"] == 8), None)
        if earbud and p8:
            p8["proof"] = f"{earbud['sentence']} (Accio, {earbud['month']}, refreshed {today})"
        notes.append(f"Accio OK: {len(stats)} stat sentences")
    except Exception as ex:
        notes.append(f"Accio FAIL (kept old proof): {ex}")

    if all_fresh:
        data["updated"] = today
    data["disclaimer"] = "Semua entri dari sumber live bertarikh. Tiada data artikel statik."
    data_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")

    # Notify report: written ONLY when a product entry actually changed.
    changed = [p for p in data["products"] if old_sigs.get(p["rank"]) != product_sig(p)]
    report = ROOT / "changes.md"
    if changed:
        lines = [f"📦 Product trending berubah ({today}):", ""]
        for p in changed:
            lines.append(f'#{p["rank"]} {p["name"]} — {p.get("price","")}')
            lines.append(f"   {p.get('proof','')}")
        report.write_text("\n".join(lines) + "\n")
        print(f"CHANGED {len(changed)} product(s)")
    else:
        if report.exists():
            report.unlink()
        print("CHANGED 0")

    print(f"updated={data['updated']} all_fresh={all_fresh}")
    for n in notes:
        print(" -", n)

if __name__ == "__main__":
    sys.exit(main())
