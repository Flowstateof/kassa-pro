"""Yerli barkod kataloqu: Open Food / Beauty / Products Facts bazasından regionda satılan malları
bir dəfə yükləyib catalog/catalog.db faylına yazır. Kassa Pro barkodu əvvəlcə burada axtarır:
internetsiz və dərhal işləyir. Yeniləmək üçün yenidən işə salın:  python build_catalog.py
Açıq baza gecələr tez-tez 503 (məşğuldur) qaytarır — ona görə yavaş və səbirlə işləyir,
uğursuz ölkələri sona saxlayıb bir də cəhd edir, və artıq yüklənmişin üstündən davam edir."""
import json, os, sqlite3, sys, time, urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "catalog", "catalog.db")
UA = {"User-Agent": "KassaPro/1.0 (POS)"}
FIELDS = "code,product_name,product_name_az,product_name_ru,product_name_en,product_name_tr,brands,quantity,categories_tags,image_front_url"
SOURCES = [("https://world.openfoodfacts.org", None), ("https://world.openbeautyfacts.org", "beauty"),
           ("https://world.openproductsfacts.org", "products")]
COUNTRIES = ["azerbaijan", "turkey", "georgia", "russia", "ukraine", "kazakhstan", "iran", "belarus", "uzbekistan"]
PAGE = 100
REQUEST_GAP = 15      # sorğular arası fasilə (san) — bazanı yormamaq üçün
PAGE_TRIES = 5         # bir səhifə üçün cəhd sayı
PAGE_BACKOFF = 50      # cəhdlər arası gözləmə (san), cəhd nömrəsi ilə vurulur

def fetch(url, tries=PAGE_TRIES):
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                body = r.read()
            if body[:1] == b"{": return json.loads(body)
        except Exception as e:
            print("  xəta:", e.__class__.__name__, getattr(e, "code", ""), flush=True)
        if i < tries - 1: time.sleep(PAGE_BACKOFF * (i + 1))
    return None

def publish(c):
    """Yığılan hissəni catalog.db-yə köçürür (Kassa Pro onu yalnız oxuyur)."""
    c.execute("CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT)")
    c.execute("INSERT OR REPLACE INTO meta VALUES('built', ?)", (time.strftime("%Y-%m-%d %H:%M"),)); c.commit()
    part = OUT + ".part"
    if os.path.exists(part): os.remove(part)
    dst = sqlite3.connect(part); c.backup(dst); dst.close()
    os.replace(part, OUT)

def fetch_country(c, base, src, country, resume):
    """Bir ölkəni sona qədər yükləyir; resume əvvəlki buraxılmış cəhddən qalan səhifəni saxlayır.
    Qaytarır: (tam bitdi?, bu çağırışda əlavə olunan say)"""
    key = (base, country)
    page, pages = resume.get(key, (1, 999))
    added = 0
    while page <= pages:
        url = f"{base}/api/v2/search?countries_tags_en={country}&fields={FIELDS}&page_size={PAGE}&page={page}"
        j = fetch(url)
        time.sleep(REQUEST_GAP)
        if not j:
            print(f"{base.split('//')[1].split('.')[1]} {country} səh.{page}: {PAGE_TRIES} cəhddən sonra alınmadı — sona saxlayıram", flush=True)
            resume[key] = (page, pages)   # harada qaldığını yadda saxla
            return False, added
        pages = j.get("page_count") or pages
        prods = j.get("products") or []
        before = c.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        for p in prods:
            code = str(p.get("code") or "").strip()
            if not code.isdigit() or not 8 <= len(code) <= 14: continue
            c.execute("INSERT OR IGNORE INTO items VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                      (code, p.get("product_name") or "", p.get("product_name_az") or "", p.get("product_name_ru") or "",
                       p.get("product_name_en") or "", p.get("product_name_tr") or "", p.get("brands") or "",
                       p.get("quantity") or "", " ".join(p.get("categories_tags") or []), p.get("image_front_url") or "",
                       src or "food", country))
        c.commit()
        added += c.execute("SELECT COUNT(*) FROM items").fetchone()[0] - before
        total = c.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        print(f"{base.split('//')[1].split('.')[1]} {country} səh.{page}/{pages} · cəmi {total}", flush=True)
        if page >= pages or not prods:
            resume.pop(key, None)
            return True, added
        page += 1
        resume[key] = (page, pages)
    resume.pop(key, None)
    return True, added

def main():
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    tmp = OUT + ".new"
    # əvvəlki (tam bitməmiş) nəticə varsa, ondan davam et — hamısını yenidən yükləməyə ehtiyac yoxdur
    if os.path.exists(OUT) and not os.path.exists(tmp):
        src_db = sqlite3.connect(OUT); dst = sqlite3.connect(tmp); src_db.backup(dst); dst.close(); src_db.close()
        print("Əvvəlki kataloqdan davam edilir.", flush=True)
    c = sqlite3.connect(tmp)
    c.execute("""CREATE TABLE IF NOT EXISTS items(code TEXT PRIMARY KEY, name TEXT, name_az TEXT, name_ru TEXT, name_en TEXT,
                 name_tr TEXT, brand TEXT, quantity TEXT, cats TEXT, image TEXT, source TEXT, country TEXT)""")
    c.commit()

    resume = {}
    failed = []   # (base, src, country) — bu dövrədə alınmayanlar, sona saxlanır
    for base, src in SOURCES:
        for country in COUNTRIES:
            ok, added = fetch_country(c, base, src, country, resume)
            if added: publish(c)   # hər irəliləyişdən sonra hazır hissəni Kassa Pro-ya ver
            if not ok: failed.append((base, src, country))

    # bir dəfə də uğursuzları yenidən sına (baza o arada düzələ bilər)
    for base, src, country in list(failed):
        print(f"Yenidən cəhd: {country} ({base})", flush=True)
        ok, added = fetch_country(c, base, src, country, resume)
        if added: publish(c)
        if ok: failed.remove((base, src, country))

    publish(c)
    total = c.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    c.close()
    if failed:
        print("ALINMAYAN ÖLKƏLƏR (bir də işə salanda bu nöqtədən davam edəcək):", [ctr for _, _, ctr in failed], flush=True)
    print("HAZIR:", total, "mal →", OUT, flush=True)

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    main()
