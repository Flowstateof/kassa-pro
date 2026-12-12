"""Mal qəbulu: skanerlə tək-tək və ya Excel/CSV siyahısı ilə anbara mal daxil etmək.

server.py `register(app, deps)` çağırır. Qəbul admin PIN-i ilə təsdiqlənir:
stok artır, alış qiyməti yenilənir, (istəyə görə) satış qiyməti dəyişir, yeni mallar yaradılır,
hər şey receipts / receipt_items cədvəllərinə və audit jurnalına yazılır.
"""
import base64, re
from fastapi import HTTPException, Body, Request
from fastapi.responses import Response

import xlsx_io

SCHEMA = """
CREATE TABLE IF NOT EXISTS receipts(
  id INTEGER PRIMARY KEY, no INTEGER, ts TEXT, doc_date TEXT, supplier TEXT DEFAULT '', invoice_no TEXT DEFAULT '',
  note TEXT DEFAULT '', items_count INT, qty_total REAL, total REAL, new_products INT DEFAULT 0, price_changes INT DEFAULT 0,
  source TEXT DEFAULT 'əl ilə', user_name TEXT DEFAULT '', approver TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS receipt_items(
  id INTEGER PRIMARY KEY, receipt_id INT NOT NULL, product_id INT, name TEXT, barcode TEXT, unit TEXT, qty REAL,
  cost REAL, line_total REAL, cost_before REAL, price_before REAL, price_after REAL, stock_before REAL, is_new INT DEFAULT 0);
CREATE INDEX IF NOT EXISTS ix_ri_receipt ON receipt_items(receipt_id);
CREATE INDEX IF NOT EXISTS ix_ri_product ON receipt_items(product_id);
"""

# Excel başlıqlarının tanınması (AZ / RU / EN / TR)
HEADERS = {
    "barcode":  ("barkod", "barcode", "ştrix", "штрих", "штрихкод", "ean", "kod", "код"),
    "name":     ("ad", "adı", "məhsul", "mehsul", "mal", "malın adı", "name", "наименование", "товар", "название", "ürün"),
    "category": ("bölmə", "bolme", "kateqoriya", "category", "категория", "группа", "kategori"),
    "unit":     ("vahid", "satış növü", "olcu vahidi", "ölçü vahidi", "unit", "ед", "ед.", "ед. изм", "единица", "birim"),
    "label":    ("ölçü", "olcu", "qablaşdırma", "çəki/həcm", "həcm", "label", "фасовка", "объем", "вес"),
    "qty":      ("say", "miqdar", "miqdarı", "qty", "quantity", "количество", "кол-во", "kol", "adet", "miktar"),
    "cost":     ("alış", "alış qiyməti", "alis", "alış qiy", "maya", "maya dəyəri", "cost", "закуп", "закупочная", "цена закупки", "себестоимость", "alış fiyatı"),
    "price":    ("satış", "satış qiyməti", "satis", "qiymət", "price", "цена", "розница", "цена продажи", "satış fiyatı"),
}
TEMPLATE_HEADERS = ["Barkod", "Malın adı", "Bölmə", "Vahid (ədəd/kq)", "Ölçü", "Say", "Alış qiyməti", "Satış qiyməti"]


def _norm(s):
    return re.sub(r"[\s_:.\-()*]+", " ", str(s or "").lower()).strip()


def map_headers(row):
    """Başlıq sətrindən sütun xəritəsi. Uzun/dəqiq uyğunluqlar əvvəl."""
    out, used = {}, set()
    cells = [_norm(x) for x in row]
    for exact in (True, False):
        for field, keys in HEADERS.items():
            if field in out: continue
            for i, cell in enumerate(cells):
                if i in used or not cell: continue
                hit = any(cell == _norm(k) for k in keys) if exact else \
                      any(cell.startswith(_norm(k) + " ") or cell == _norm(k) for k in keys)
                if hit: out[field] = i; used.add(i); break
    return out


def _f(v):
    s = str(v or "").replace("₼", "").replace("AZN", "").replace(" ", "").replace(" ", "").replace(",", ".").strip()
    if s == "": return None
    try: return float(s)
    except ValueError: return "bad"


def _unit(v):
    s = _norm(v)
    if s in ("kq", "kg", "кг", "kilo", "kiloqram", "çəkili", "cekili"): return "kq"
    if s in ("", "ədəd", "eded", "əd", "шт", "шт.", "pcs", "adet", "ed", "ədəd."): return "ədəd"
    return None


def register(app, d):
    db, lock, me, approve, audit, bump, iso, az, round2, text, cat_colors, next_no, need_admin = (
        d["db"], d["lock"], d["me"], d["approve"], d["audit"], d["bump"], d["iso"], d["az"], d["round2"],
        d["text"], d["cat_colors"], d["next_no"], d["need_admin"])

    with db() as c:
        c.executescript(SCHEMA)
        if not c.execute("SELECT 1 FROM counters WHERE k='receipt_no'").fetchone():
            c.execute("INSERT INTO counters(k,v) VALUES('receipt_no',0)")

    def match_product(c, barcode, name):
        if barcode:
            r = c.execute("SELECT * FROM products WHERE barcode=?", (barcode,)).fetchone()
            if r: return r, "barkod"
        if name:
            r = c.execute("SELECT * FROM products WHERE lower(name)=lower(?)", (name.strip(),)).fetchall()
            if len(r) == 1: return r[0], "ad"
        return None, None

    # ---------- Excel / CSV → yoxlanmış sətirlər (heç nə yazılmır) ----------
    @app.post("/api/receipts/parse-file")
    def parse_file(request: Request, payload: dict = Body(...)):
        me(request)
        b64 = str(payload.get("b64") or "")
        if "," in b64[:80]: b64 = b64.split(",", 1)[1]
        try: raw = base64.b64decode(b64, validate=True)
        except Exception: raise HTTPException(400, "Fayl oxunmadı")
        if len(raw) > 10_000_000: raise HTTPException(400, "Fayl 10 MB-dan böyükdür")
        try: rows = xlsx_io.read_table(payload.get("filename"), raw)
        except ValueError as e: raise HTTPException(400, str(e))
        except Exception: raise HTTPException(400, "Fayl Excel (.xlsx) və ya CSV kimi oxunmadı")
        # başlıq sətrini ilk 10 sətirdə axtar (fakturaların başında şirkət adı ola bilər)
        hdr_i, cols = None, {}
        for i, r in enumerate(rows[:10]):
            m = map_headers(r)
            if "qty" in m and ("barcode" in m or "name" in m): hdr_i, cols = i, m; break
        if hdr_i is None:
            raise HTTPException(400, "Başlıq sətri tapılmadı. Ən azı 'Barkod' və ya 'Malın adı', həm də 'Say' sütunu olmalıdır — nümunə şablona baxın.")
        out, seen = [], {}
        with db() as c:
            for n, r in enumerate(rows[hdr_i + 1:], start=hdr_i + 2):
                g = lambda k: (r[cols[k]] if k in cols and cols[k] < len(r) else "").strip()
                barcode = re.sub(r"\s+", "", g("barcode"))
                name = re.sub(r"\s+", " ", g("name"))
                if not barcode and not name: continue
                totals = ("cəmi", "cemi", "yekun", "итого", "всего", "toplam", "total", "genel toplam")
                if _norm(name) in totals or _norm(barcode) in totals or any(_norm(x) in totals for x in r[:3]): continue
                if not name and not re.search(r"\d", barcode): continue
                if _norm(name).startswith("nümunə") or name.lower().startswith("(nümunə)"): continue   # şablondakı nümunə sətirləri
                qty, cost, price = _f(g("qty")), _f(g("cost")), _f(g("price"))
                unit_raw = g("unit"); unit = _unit(unit_raw)
                errs, warns = [], []
                if barcode and not re.fullmatch(r"[0-9A-Za-z\-]{1,32}", barcode): errs.append("barkod düzgün deyil"); barcode = barcode[:32]
                if qty in (None, "bad") or qty <= 0: errs.append("say yoxdur / səhvdir")
                if cost == "bad" or (cost is not None and cost < 0): errs.append("alış qiyməti səhvdir"); cost = None
                if price == "bad" or (price is not None and price < 0): errs.append("satış qiyməti səhvdir"); price = None
                if unit_raw and unit is None: warns.append(f"vahid '{unit_raw}' tanınmadı → ədəd")
                p, how = match_product(c, barcode, name)
                row = {"row": n, "barcode": barcode, "name": name[:80], "category": g("category")[:40], "label": g("label")[:30],
                       "unit": unit or (p["unit"] if p else "ədəd"), "qty": qty if isinstance(qty, float) else None,
                       "cost": cost if isinstance(cost, float) else None, "price": price if isinstance(price, float) else None,
                       "product_id": p["id"] if p else None, "is_new": p is None}
                if p:
                    row.update(name=p["name"], unit=p["unit"], cur_price=p["price"], cur_stock=p["stock"])
                    if how == "ad": warns.append("barkodsuz — adına görə tapıldı")
                    if barcode and p["barcode"] and barcode != p["barcode"]: warns.append("barkod fərqlidir")
                else:
                    if not name: errs.append("yeni maldır — ad lazımdır")
                    if not row["price"]: errs.append("yeni maldır — satış qiyməti lazımdır")
                if row["unit"] == "ədəd" and isinstance(qty, float) and qty != int(qty): errs.append("ədədlə satılan malın sayı tam olmalıdır")
                if row["cost"] is None and not errs: warns.append("alış qiyməti yoxdur")
                key = row["product_id"] or barcode or _norm(name)
                if key in seen:
                    warns.append(f"{seen[key]}-ci sətirlə eyni mal — sayları toplanacaq")
                else: seen[key] = n
                row["errors"], row["warnings"] = errs, warns
                out.append(row)
        if not out: raise HTTPException(400, "Faylda mal sətri tapılmadı")
        return {"rows": out, "columns": {k: rows[hdr_i][v] for k, v in cols.items()}, "header_row": hdr_i + 1}

    # ---------- Şablon ----------
    @app.get("/api/receipts/template")
    def template(request: Request):
        me(request)
        rows = [TEMPLATE_HEADERS,
                ["4760000000001", "(nümunə) Qazlı içki 0.5L", "Spirtsiz içkilər", "ədəd", "0.5L", 24, 0.95, 1.50],
                ["", "(nümunə) Pomidor", "Meyvə-tərəvəz", "kq", "", 12.5, 1.60, 2.60],
                ["", "(nümunə) Bu 3 sətri silin, öz mallarınızı yazın", "", "", "", "", "", ""]]
        data = xlsx_io.write_xlsx(rows, [18, 30, 22, 16, 10, 8, 13, 13])
        return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition": 'attachment; filename="mal-qebulu-sablon.xlsx"'})

    # ---------- Təchizatçılar ----------
    @app.get("/api/suppliers")
    def suppliers(request: Request):
        me(request)
        with db() as c:
            return [r["supplier"] for r in c.execute(
                "SELECT supplier, MAX(id) m FROM receipts WHERE supplier<>'' GROUP BY supplier ORDER BY m DESC LIMIT 100")]

    # ---------- Son alış qiyməti (formanı doldurmaq üçün) ----------
    @app.get("/api/receipts/last-cost/{pid}")
    def last_cost(pid: int, request: Request):
        me(request)
        with db() as c:
            r = c.execute("SELECT cost FROM receipt_items WHERE product_id=? ORDER BY id DESC LIMIT 1", (pid,)).fetchone()
            p = c.execute("SELECT cost FROM products WHERE id=?", (pid,)).fetchone()
            return {"cost": r["cost"] if r else (p["cost"] if p else None)}

    # ---------- Qəbulu təsdiqlə ----------
    @app.post("/api/receipts")
    def create_receipt(request: Request, payload: dict = Body(...)):
        user = me(request)
        supplier = text(payload.get("supplier"), "Təchizatçı", 80)
        invoice = text(payload.get("invoice_no"), "Qaimə №", 40)
        note = text(payload.get("note"), "Qeyd", 200)
        doc_date = text(payload.get("doc_date"), "Tarix", 10)
        if doc_date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", doc_date): raise HTTPException(400, "Tarix düzgün deyil")
        source = "Excel" if payload.get("source") == "excel" else "əl ilə"
        items = payload.get("items") or []
        if not isinstance(items, list) or not items: raise HTTPException(400, "Qəbulda mal yoxdur")
        if len(items) > 3000: raise HTTPException(400, "Bir qəbulda maks. 3000 sətir")
        # 1) hamısını yoxla — bir səhv varsa heç nə yazılmır
        lines, errs = [], []
        with db() as c:
            for i, it in enumerate(items, 1):
                try:
                    qty = float(str(it.get("qty")).replace(",", "."))
                    cost = it.get("cost"); cost = None if cost in (None, "") else round2(float(str(cost).replace(",", ".")))
                    price = it.get("price"); price = None if price in (None, "") else round2(float(str(price).replace(",", ".")))
                except (TypeError, ValueError):
                    errs.append(f"{i}-ci sətir: rəqəmlər səhvdir"); continue
                if not qty > 0: errs.append(f"{i}-ci sətir: say 0-dan böyük olmalıdır"); continue
                if (cost is not None and cost < 0) or (price is not None and price <= 0):
                    errs.append(f"{i}-ci sətir: qiymət səhvdir"); continue
                pid = it.get("product_id")
                if pid:
                    p = c.execute("SELECT * FROM products WHERE id=?", (int(pid),)).fetchone()
                    if not p: errs.append(f"{i}-ci sətir: mal tapılmadı"); continue
                    if p["unit"] == "ədəd" and qty != int(qty): errs.append(f"{p['name']}: say tam olmalıdır"); continue
                    lines.append({"p": p, "qty": qty, "cost": cost, "price": price})
                else:
                    try:
                        name = text(it.get("name"), "Malın adı", 80, True)
                        barcode = text(it.get("barcode"), "Barkod", 32) or None
                        if barcode and not re.fullmatch(r"[0-9A-Za-z\-]+", barcode): raise HTTPException(400, "barkod düzgün deyil")
                        category = text(it.get("category"), "Bölmə", 40) or "Digər"
                        label = text(it.get("label"), "Ölçü", 30)
                    except HTTPException as e:
                        errs.append(f"{i}-ci sətir: {e.detail}"); continue
                    unit = it.get("unit") if it.get("unit") in ("ədəd", "kq") else "ədəd"
                    if unit == "ədəd" and qty != int(qty): errs.append(f"{name}: say tam olmalıdır"); continue
                    if not price: errs.append(f"{name}: yeni mal üçün satış qiyməti lazımdır"); continue
                    if barcode and c.execute("SELECT 1 FROM products WHERE barcode=?", (barcode,)).fetchone():
                        errs.append(f"{name}: bu barkodla mal artıq var — siyahını yeniləyin"); continue
                    lines.append({"p": None, "qty": qty, "cost": cost, "price": price, "name": name, "barcode": barcode,
                                  "category": category, "label": label, "unit": unit, "image_b64": it.get("image_b64")})
        if errs: raise HTTPException(400, "Qəbul yazılmadı: " + "; ".join(errs[:6]) + (f" (+{len(errs) - 6})" if len(errs) > 6 else ""))
        # eyni barkodlu yeni malları birləşdir
        merged, by_key = [], {}
        for ln in lines:
            key = ("p", ln["p"]["id"]) if ln["p"] else ("n", ln["barcode"] or ln["name"].lower())
            if key in by_key:
                m = by_key[key]; m["qty"] = round(m["qty"] + ln["qty"], 3)
                if ln["cost"] is not None: m["cost"] = ln["cost"]
                if ln["price"]: m["price"] = ln["price"]
            else: by_key[key] = ln; merged.append(ln)
        total = round2(sum((ln["cost"] or 0) * ln["qty"] for ln in merged))
        approver = approve(request, payload.get("approve_pin"), "Mal qəbulu")
        # 2) yaz
        new_cnt = price_cnt = 0
        save_image = d["save_image"]
        with lock, db() as c:
            no = next_no(c, "receipt_no")
            rid = c.execute("""INSERT INTO receipts(no,ts,doc_date,supplier,invoice_no,note,items_count,qty_total,total,source,user_name,approver)
                               VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (no, iso(), doc_date or iso()[:10], supplier, invoice, note, len(merged),
                             round(sum(ln["qty"] for ln in merged), 3), total, source, user["name"], approver)).lastrowid
            for ln in merged:
                if ln["p"] is None:
                    col, bg = cat_colors(c, ln["category"])
                    pid = c.execute("""INSERT INTO products(name,category,unit,label,price,cost,barcode,stock,min_stock,icon,cat_color,cat_bg)
                                       VALUES(?,?,?,?,?,?,?,?,0,'📦',?,?)""",
                                    (ln["name"], ln["category"], ln["unit"], ln["label"], ln["price"], ln["cost"] or 0,
                                     ln["barcode"], ln["qty"], col, bg)).lastrowid
                    if ln.get("image_b64"):
                        try: c.execute("UPDATE products SET image=? WHERE id=?", (save_image(pid, ln["image_b64"]), pid))
                        except HTTPException: pass
                    new_cnt += 1
                    c.execute("""INSERT INTO receipt_items(receipt_id,product_id,name,barcode,unit,qty,cost,line_total,cost_before,
                                 price_before,price_after,stock_before,is_new) VALUES(?,?,?,?,?,?,?,?,NULL,NULL,?,0,1)""",
                              (rid, pid, ln["name"], ln["barcode"], ln["unit"], ln["qty"], ln["cost"],
                               round2((ln["cost"] or 0) * ln["qty"]), ln["price"]))
                else:
                    p = ln["p"]
                    new_price = ln["price"] if ln["price"] and abs(ln["price"] - p["price"]) > 0.0049 else p["price"]
                    if new_price != p["price"]: price_cnt += 1
                    c.execute("UPDATE products SET stock=round(stock+?,3), cost=?, price=?, active=1 WHERE id=?",
                              (ln["qty"], ln["cost"] if ln["cost"] is not None else p["cost"], new_price, p["id"]))
                    c.execute("""INSERT INTO receipt_items(receipt_id,product_id,name,barcode,unit,qty,cost,line_total,cost_before,
                                 price_before,price_after,stock_before,is_new) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,0)""",
                              (rid, p["id"], p["name"], p["barcode"], p["unit"], ln["qty"], ln["cost"],
                               round2((ln["cost"] or 0) * ln["qty"]), p["cost"], p["price"], new_price, p["stock"]))
            c.execute("UPDATE receipts SET new_products=?, price_changes=? WHERE id=?", (new_cnt, price_cnt, rid))
            bump(c)
            audit(c, user, "Mal qəbulu", f"#{no:04d} · {supplier or 'təchizatçı yazılmayıb'}"
                  + (f" · qaimə {invoice}" if invoice else "") + f" · {len(merged)} mal · {az(total)}"
                  + (f" · {new_cnt} yeni mal" if new_cnt else "") + (f" · {price_cnt} qiymət dəyişdi" if price_cnt else ""), approver)
        return {"id": rid, "no": f"{no:04d}", "items": len(merged), "total": total, "new_products": new_cnt, "price_changes": price_cnt}

    # ---------- Tarixçə ----------
    @app.get("/api/receipts")
    def list_receipts(request: Request, limit: int = 30):
        me(request)
        with db() as c:
            return [dict(r) for r in c.execute("SELECT * FROM receipts ORDER BY id DESC LIMIT ?", (max(1, min(limit, 200)),))]

    @app.get("/api/receipts/{rid}")
    def get_receipt(rid: int, request: Request):
        me(request)
        with db() as c:
            r = c.execute("SELECT * FROM receipts WHERE id=?", (rid,)).fetchone()
            if not r: raise HTTPException(404, "Qəbul tapılmadı")
            out = dict(r)
            out["items"] = [dict(x) for x in c.execute("SELECT * FROM receipt_items WHERE receipt_id=? ORDER BY id", (rid,))]
            return out
