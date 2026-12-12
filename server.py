"""QM Kassa Pro — universal mağaza kassa mühərriki.
Məlumat: data/kassa.db (SQLite, WAL). Gündəlik nüsxə: data/backups/kassa_YYYYMMDD.db.
İlk giriş PIN-ləri: ILK_GIRIS.txt (ilk girişdə dəyişdirilməsi məcburidir).
İşə sal:  python server.py   →  http://localhost:8793"""
import os, sys, json, time, sqlite3, contextlib, threading, datetime, hashlib, secrets, base64, re
if sys.stdout: sys.stdout.reconfigure(encoding="utf-8")
from fastapi import FastAPI, HTTPException, Body, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("KASSA_DATA", os.path.join(HERE, "data")); os.makedirs(os.path.join(DATA, "backups"), exist_ok=True)
DB = os.path.join(DATA, "kassa.db"); PORT = int(os.environ.get("KASSA_PORT", "8793"))
# Default: only this computer can open the kassa. For a second device in the shop set KASSA_HOST=0.0.0.0 and KASSA_ALLOW=its IP.
HOST = os.environ.get("KASSA_HOST", "127.0.0.1")
ALLOW = {"127.0.0.1", "::1"} | {ip.strip() for ip in os.environ.get("KASSA_ALLOW", "").split(",") if ip.strip()}
SHOP = os.environ.get("KASSA_SHOP", "Qardaşlar Mağazası")
IMG_DIR = os.path.join(HERE, "app", "img", "products"); os.makedirs(IMG_DIR, exist_ok=True)
TZ = datetime.timezone(datetime.timedelta(hours=4))  # Bakı
VAT_RATE = 0.18
SESSION_IDLE = 12 * 3600
MAX_FAILS, LOCK_SECONDS = 5, 300
CAT_PALETTE = [("#C9A66B", "#F4EEDF"), ("#8FAFC9", "#EFF4F8"), ("#BDA25C", "#F4EFE0"), ("#7A93A6", "#EBF0F3"),
               ("#C98FA3", "#F6ECF0"), ("#A79BC9", "#F0ECF7"), ("#8DB59A", "#EDF4EF"), ("#C99A7A", "#F6EEE8")]
lock = threading.Lock()

def now(): return datetime.datetime.now(TZ)
def iso(): return now().strftime("%Y-%m-%d %H:%M:%S")
def round2(x): return round(x + 1e-9, 2)
def az(x): return f"{x:,.2f}".replace(",", " ").replace(".", ",") + " ₼"

@contextlib.contextmanager
def db():
    c = sqlite3.connect(DB, timeout=30); c.row_factory = sqlite3.Row
    try:
        c.execute("PRAGMA journal_mode=WAL"); c.execute("PRAGMA foreign_keys=ON")
        with c: yield c
    finally: c.close()

SCHEMA = """
CREATE TABLE IF NOT EXISTS products(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, category TEXT DEFAULT '', unit TEXT DEFAULT 'ədəd', label TEXT DEFAULT '',
  price REAL NOT NULL, cost REAL DEFAULT 0, barcode TEXT UNIQUE, stock REAL DEFAULT 0, min_stock REAL DEFAULT 0,
  icon TEXT DEFAULT '📦', cat_color TEXT DEFAULT '#C9A66B', cat_bg TEXT DEFAULT '#F4EEDF', active INT DEFAULT 1);
CREATE TABLE IF NOT EXISTS customers(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, phone TEXT DEFAULT '', limit_amt REAL DEFAULT 0,
  note TEXT DEFAULT '', created TEXT, active INT DEFAULT 1);
CREATE TABLE IF NOT EXISTS debt_entries(
  id INTEGER PRIMARY KEY, customer_id INT NOT NULL, ts TEXT, kind TEXT, amount REAL, note TEXT DEFAULT '', sale_id INT);
CREATE TABLE IF NOT EXISTS sales(
  id INTEGER PRIMARY KEY, no INTEGER, ts TEXT, payment TEXT, customer_id INT, subtotal REAL, vat REAL, total REAL,
  cashier TEXT DEFAULT '', status TEXT DEFAULT 'completed', void INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS sale_items(
  id INTEGER PRIMARY KEY, sale_id INT NOT NULL, product_id INT, name TEXT, unit TEXT, qty REAL, price REAL, line_total REAL);
CREATE TABLE IF NOT EXISTS parked(
  id INTEGER PRIMARY KEY, no TEXT, ts TEXT, customer_id INT, items_json TEXT, subtotal REAL);
CREATE TABLE IF NOT EXISTS counters(k TEXT PRIMARY KEY, v INT);
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL, pin_hash TEXT NOT NULL, salt TEXT NOT NULL,
  active INT DEFAULT 1, must_change INT DEFAULT 0, failed INT DEFAULT 0, locked_until REAL DEFAULT 0, created TEXT);
CREATE TABLE IF NOT EXISTS sessions(
  token TEXT PRIMARY KEY, user_id INT NOT NULL, created REAL, last_seen REAL, approve_fail INT DEFAULT 0, approve_lock REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS audit(
  id INTEGER PRIMARY KEY, ts TEXT, user_id INT, user_name TEXT, user_role TEXT DEFAULT '', action TEXT, detail TEXT DEFAULT '', approver TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS returns(
  id INTEGER PRIMARY KEY, no INTEGER, ts TEXT, sale_id INT, sale_no INT, customer_id INT, method TEXT, reason TEXT DEFAULT '',
  note TEXT DEFAULT '', total REAL, user_name TEXT DEFAULT '', approver TEXT DEFAULT '', z_id INT);
CREATE TABLE IF NOT EXISTS return_items(
  id INTEGER PRIMARY KEY, return_id INT NOT NULL, sale_item_id INT, product_id INT, name TEXT, unit TEXT, qty REAL, price REAL, line_total REAL);
CREATE TABLE IF NOT EXISTS z_reports(
  id INTEGER PRIMARY KEY, no INTEGER, opened TEXT, closed TEXT, user_name TEXT, approver TEXT, data_json TEXT);
CREATE INDEX IF NOT EXISTS ix_sales_z ON sales(z_id);
CREATE INDEX IF NOT EXISTS ix_debt_c ON debt_entries(customer_id);
CREATE INDEX IF NOT EXISTS ix_ri_si ON return_items(sale_item_id);
"""

# Standart bölmələr — GS1 GPC (Seqment → Ailə) əsasında, market dilində
STD_CATEGORIES = [
    "Meyvə-tərəvəz", "Ət, toyuq, balıq", "Süd məhsulları və yumurta", "Çörək və un məmulatları",
    "Quru ərzaq", "Konservlər", "Şirniyyat və peçenye", "Çay və qəhvə", "Spirtsiz içkilər", "Spirtli içkilər",
    "Tütün məhsulları", "Məişət kimyası", "Şəxsi gigiyena", "Uşaq malları", "Dəftərxana və kitab", "Digər",
]
OLD_CATEGORY_NAMES = {"Meyvə-Tərəvəz": "Meyvə-tərəvəz", "Süd məhsulları": "Süd məhsulları və yumurta",
                      "Çörək-Bulka": "Çörək və un məmulatları", "İçkilər": "Spirtsiz içkilər",
                      "Təmizlik": "Məişət kimyası", "Siqaret": "Tütün məhsulları",
                      "Bakaleya": "Quru ərzaq", "Qənnadı": "Şirniyyat və peçenye"}

SEED_PRODUCTS = [
    ("Ağ çörək", "Çörək və un məmulatları", "ədəd", "1 ədəd", 0.80, 0.55, "476001294802", 120, 20, "🍞", "#C9A66B", "#F4EEDF"),
    ("Süd 1L",   "Süd məhsulları və yumurta", "ədəd", "1L", 2.40, 1.70, "476001294803", 18, 10, "🥛", "#8FAFC9", "#EFF4F8"),
    ("Pendir",   "Süd məhsulları və yumurta", "kq",   "çəkili", 4.90, 3.40, "476001294804", 32, 8,  "🧀", "#8FAFC9", "#EFF4F8"),
    ("Yumurta",  "Süd məhsulları və yumurta", "ədəd", "10 ədəd", 3.20, 2.30, "476001294805", 65, 15, "🥚", "#8FAFC9", "#EFF4F8"),
    ("Qazlı içki", "Spirtsiz içkilər", "ədəd", "0.5L", 1.50, 0.95, "476001294806", 140, 24, "🥤", "#7A93A6", "#EBF0F3"),
    ("Pomidor",  "Meyvə-tərəvəz", "kq",   "çəkili", 2.60, 1.60, "476001294801", 48, 10, "🍅", "#BDA25C", "#F4EFE0"),
    ("Şirniyyat","Şirniyyat və peçenye", "ədəd", "300qr", 5.20, 3.60, "476001294807", 40, 10, "🍪", "#C98FA3", "#F6ECF0"),
    ("Yuyucu vasitə", "Məişət kimyası", "ədəd", "1L", 6.50, 4.80, "476001294808", 25, 6, "🧴", "#A79BC9", "#F0ECF7"),
]
SEED_CUSTOMERS = [
    ("Elşən M.", "+994 (50) 234-56-78", 500, "Daimi müştəri", "bəy", 340.0),
    ("Sənan R.", "+994 (70) 511-22-33", 300, "", "bəy", 85.5),
]
# İlk quraşdırma PIN-ləri — ILK_GIRIS.txt-də də yazılıb, ilk girişdə dəyişdirilməsi məcburidir.
SEED_USERS = [("Admin", "admin", "0000"), ("Aytac M.", "kassir", "1111")]

def hash_pin(pin, salt): return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 120_000).hex()
def new_pin(pin): salt = secrets.token_hex(16); return hash_pin(pin, salt), salt
def valid_pin(pin): return bool(re.fullmatch(r"\d{4,6}", pin or ""))
def pin_ok(u, pin): return valid_pin(pin) and secrets.compare_digest(hash_pin(pin, u["salt"]), u["pin_hash"])

def ensure_col(c, table, col, decl):
    if col not in [r["name"] for r in c.execute(f"PRAGMA table_info({table})")]:
        c.execute(f"ALTER TABLE {table} ADD COLUMN {col} {decl}")
        return True
    return False

def get_meta(c, k, default=""):
    r = c.execute("SELECT v FROM meta WHERE k=?", (k,)).fetchone()
    return r["v"] if r else default
def set_meta(c, k, v): c.execute("INSERT INTO meta(k,v) VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", (k, v))

with db() as c:
    c.executescript(SCHEMA.replace("CREATE INDEX IF NOT EXISTS ix_sales_z ON sales(z_id);", ""))
    ensure_col(c, "products", "image", "TEXT DEFAULT ''")
    ensure_col(c, "products", "fav", "INT DEFAULT 0")
    ensure_col(c, "sales", "z_id", "INT"); ensure_col(c, "sales", "user_id", "INT")
    ensure_col(c, "debt_entries", "method", "TEXT DEFAULT ''"); ensure_col(c, "debt_entries", "z_id", "INT")
    ensure_col(c, "debt_entries", "user_name", "TEXT DEFAULT ''")
    ensure_col(c, "audit", "user_role", "TEXT DEFAULT ''")
    new_gender = ensure_col(c, "customers", "gender", "TEXT DEFAULT ''")
    c.execute("CREATE INDEX IF NOT EXISTS ix_sales_z ON sales(z_id)")
    for old_name, new_name in OLD_CATEGORY_NAMES.items():   # köhnə bölmə adlarını standarta keçir
        c.execute("UPDATE products SET category=? WHERE category=?", (new_name, old_name))
    if not c.execute("SELECT 1 FROM products").fetchone():
        c.executemany("INSERT INTO products(name,category,unit,label,price,cost,barcode,stock,min_stock,icon,cat_color,cat_bg) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)", SEED_PRODUCTS)
    if not c.execute("SELECT 1 FROM customers").fetchone():
        for nm, tel, lim, note, g, opening in SEED_CUSTOMERS:
            cid = c.execute("INSERT INTO customers(name,phone,limit_amt,note,created,gender) VALUES(?,?,?,?,?,?)",
                            (nm, tel, lim, note, iso(), g)).lastrowid
            c.execute("INSERT INTO debt_entries(customer_id,ts,kind,amount,note) VALUES(?,?,?,?,?)", (cid, iso(), "sale", opening, "Açılış qalığı"))
    elif new_gender:
        for nm, *_rest in SEED_CUSTOMERS:
            c.execute("UPDATE customers SET gender='bəy' WHERE name=? AND gender=''", (nm,))
    if not c.execute("SELECT 1 FROM users").fetchone():
        for nm, role, pin in SEED_USERS:
            h, s = new_pin(pin)
            c.execute("INSERT INTO users(name,role,pin_hash,salt,must_change,created) VALUES(?,?,?,?,1,?)", (nm, role, h, s, iso()))
    for k, v in (("sale_no", 482), ("park_no", 13), ("return_no", 0), ("z_no", 0), ("catalog_ver", 1)):
        if not c.execute("SELECT 1 FROM counters WHERE k=?", (k,)).fetchone():
            c.execute("INSERT INTO counters(k,v) VALUES(?,?)", (k, v))
    if not get_meta(c, "shift_start"): set_meta(c, "shift_start", iso())
    for r in c.execute("SELECT id,barcode FROM products WHERE IFNULL(image,'')=''").fetchall():
        if r["barcode"] and os.path.exists(os.path.join(IMG_DIR, r["barcode"] + ".jpg")):
            c.execute("UPDATE products SET image=? WHERE id=?", (f"img/products/{r['barcode']}.jpg", r["id"]))
    c.execute("UPDATE products SET barcode=NULL WHERE barcode=''")
    for col, decl in (("fiscal_id", "TEXT"), ("fiscal_no", "INT"), ("fiscal_short", "TEXT"), ("fiscal_mode", "TEXT"),
                      ("fiscal_rrn", "TEXT"), ("fiscal_note", "TEXT DEFAULT ''")):
        ensure_col(c, "sales", col, decl)
    for col, decl in (("fiscal_id", "TEXT"), ("fiscal_no", "INT"), ("fiscal_short", "TEXT"), ("fiscal_note", "TEXT DEFAULT ''")):
        ensure_col(c, "returns", col, decl)
    c.execute("""CREATE TABLE IF NOT EXISTS cash_moves(id INTEGER PRIMARY KEY, ts TEXT, kind TEXT, amount REAL, note TEXT DEFAULT '',
                 user_name TEXT DEFAULT '', approver TEXT DEFAULT '', fiscal_id TEXT, fiscal_no INT, z_id INT)""")

def next_no(c, k):
    c.execute("UPDATE counters SET v=v+1 WHERE k=?", (k,))
    return c.execute("SELECT v FROM counters WHERE k=?", (k,)).fetchone()["v"]
def bump(c): c.execute("UPDATE counters SET v=v+1 WHERE k='catalog_ver'")

def customer_debt(c, cid):
    r = c.execute("SELECT COALESCE(SUM(amount),0) s FROM debt_entries WHERE customer_id=?", (cid,)).fetchone()
    return round2(r["s"])

def audit(c, user, action, detail="", approver=""):
    c.execute("INSERT INTO audit(ts,user_id,user_name,user_role,action,detail,approver) VALUES(?,?,?,?,?,?,?)",
              (iso(), user["id"] if user else None, user["name"] if user else "—", user["role"] if user else "", action, detail, approver or ""))

def num(v, field, minv=0.0):
    try: x = float(str(v).replace(",", ".").replace("₼", "").strip())
    except (TypeError, ValueError): raise HTTPException(400, f"{field}: rəqəm daxil edin")
    if x != x or x < minv: raise HTTPException(400, f"{field} düzgün deyil")
    return x

def text(v, field, maxlen, required=False):
    s = re.sub(r"\s+", " ", str(v or "")).strip()
    if required and not s: raise HTTPException(400, f"{field} boş ola bilməz")
    if len(s) > maxlen: raise HTTPException(400, f"{field} çox uzundur (max {maxlen})")
    return s

app = FastAPI(title="QM Kassa Pro", docs_url=None, redoc_url=None, openapi_url=None)

# ---------------- auth ----------------
OPEN_API = {"/api/auth/users", "/api/auth/login"}
PIN_CHANGE_OK = {"/api/auth/me", "/api/auth/change-pin", "/api/auth/logout"}

def session_user(tok):
    if not tok: return None
    with db() as c:
        r = c.execute("""SELECT s.last_seen, u.id, u.name, u.role, u.must_change FROM sessions s JOIN users u ON u.id=s.user_id
                         WHERE s.token=? AND u.active=1""", (tok,)).fetchone()
        if not r: return None
        if time.time() - r["last_seen"] > SESSION_IDLE:
            c.execute("DELETE FROM sessions WHERE token=?", (tok,)); return None
        c.execute("UPDATE sessions SET last_seen=? WHERE token=?", (time.time(), tok))
        return {"id": r["id"], "name": r["name"], "role": r["role"], "must_change": r["must_change"]}

@app.middleware("http")
async def auth_mw(request: Request, call_next):
    ip = request.client.host if request.client else ""
    if ip not in ALLOW:
        return JSONResponse({"detail": "Bu cihazdan kassaya giriş icazəsi yoxdur"}, status_code=403)
    p = request.url.path
    if p.startswith("/api/") and p not in OPEN_API:
        tok = request.headers.get("x-token", "")
        u = session_user(tok)
        if not u: return JSONResponse({"detail": "Giriş tələb olunur"}, status_code=401)
        if u["must_change"] and p not in PIN_CHANGE_OK:
            return JSONResponse({"detail": "Əvvəlcə PIN-i dəyişin"}, status_code=403)
        request.state.user = u; request.state.token = tok
    return await call_next(request)

def me(request): return request.state.user
def need_admin(request):
    if me(request)["role"] != "admin": raise HTTPException(403, "Bu bölmə yalnız admin üçündür")

def approve(request, pin, action):
    """Admin PIN təsdiqi. Səhv cəhdlər sessiyaya yazılır və transaksiyadan kənarda saxlanır."""
    tok, user = request.state.token, me(request)
    err, name = None, None
    with db() as c:
        s = c.execute("SELECT approve_fail, approve_lock FROM sessions WHERE token=?", (tok,)).fetchone()
        if s and s["approve_lock"] > time.time():
            err = (423, f"Çox səhv cəhd. {int((s['approve_lock'] - time.time()) // 60) + 1} dəqiqə sonra yenidən yoxlayın")
        else:
            for a in c.execute("SELECT * FROM users WHERE role='admin' AND active=1").fetchall():
                if pin_ok(a, str(pin or "")): name = a["name"]; break
            if name:
                c.execute("UPDATE sessions SET approve_fail=0 WHERE token=?", (tok,))
            else:
                fails = (s["approve_fail"] if s else 0) + 1
                if fails >= MAX_FAILS:
                    c.execute("UPDATE sessions SET approve_fail=0, approve_lock=? WHERE token=?", (time.time() + LOCK_SECONDS, tok))
                    err = (423, "5 səhv cəhd — təsdiq 5 dəqiqəlik bağlandı")
                else:
                    c.execute("UPDATE sessions SET approve_fail=? WHERE token=?", (fails, tok))
                    err = (403, f"Admin PIN səhvdir ({MAX_FAILS - fails} cəhd qaldı)")
                audit(c, user, "Təsdiq rədd edildi", action)
    if err: raise HTTPException(err[0], {"code": "approval", "message": err[1]})
    return name

def user_out(u): return {"id": u["id"], "name": u["name"], "role": u["role"], "must_change": u["must_change"]}

@app.get("/api/auth/users")
def auth_users():
    with db() as c:
        return [{"id": r["id"], "name": r["name"], "role": r["role"]}
                for r in c.execute("SELECT id,name,role FROM users WHERE active=1 ORDER BY role, name")]

@app.post("/api/auth/login")
def login(payload: dict = Body(...)):
    pin = str(payload.get("pin") or "")
    err, out = None, None
    with db() as c:
        u = c.execute("SELECT * FROM users WHERE id=? AND active=1", (payload.get("user_id"),)).fetchone()
        if not u:
            err = (404, "İstifadəçi tapılmadı")
        elif u["locked_until"] > time.time():
            err = (423, f"Hesab müvəqqəti bağlıdır. {int((u['locked_until'] - time.time()) // 60) + 1} dəqiqə sonra yoxlayın")
        elif pin_ok(u, pin):
            tok = secrets.token_urlsafe(32)
            c.execute("UPDATE users SET failed=0, locked_until=0 WHERE id=?", (u["id"],))
            c.execute("DELETE FROM sessions WHERE last_seen < ?", (time.time() - SESSION_IDLE,))
            c.execute("INSERT INTO sessions(token,user_id,created,last_seen) VALUES(?,?,?,?)", (tok, u["id"], time.time(), time.time()))
            audit(c, u, "Giriş")
            out = {"token": tok, "user": user_out(u)}
        else:
            fails = u["failed"] + 1
            if fails >= MAX_FAILS:
                c.execute("UPDATE users SET failed=0, locked_until=? WHERE id=?", (time.time() + LOCK_SECONDS, u["id"]))
                err = (423, "5 səhv cəhd — hesab 5 dəqiqəlik bağlandı")
            else:
                c.execute("UPDATE users SET failed=? WHERE id=?", (fails, u["id"]))
                err = (403, f"PIN səhvdir ({MAX_FAILS - fails} cəhd qaldı)")
            audit(c, u, "Uğursuz giriş cəhdi")
    if err: raise HTTPException(*err)
    return out

@app.post("/api/auth/logout")
def logout(request: Request):
    with db() as c:
        c.execute("DELETE FROM sessions WHERE token=?", (request.state.token,))
        audit(c, me(request), "Çıxış")
    return {"ok": True}

@app.get("/api/auth/me")
def auth_me(request: Request):
    with db() as c:
        return {"user": me(request), "shift_start": get_meta(c, "shift_start"), "shop": SHOP}

@app.post("/api/auth/change-pin")
def change_pin(request: Request, payload: dict = Body(...)):
    old, new = str(payload.get("old_pin") or ""), str(payload.get("new_pin") or "")
    if not valid_pin(new): raise HTTPException(400, "Yeni PIN 4–6 rəqəm olmalıdır")
    if new in ("0000", "1111", "1234", "123456") or len(set(new)) == 1:
        raise HTTPException(400, "Bu PIN çox sadədir, başqasını seçin")
    with db() as c:
        u = c.execute("SELECT * FROM users WHERE id=?", (me(request)["id"],)).fetchone()
        if not pin_ok(u, old): raise HTTPException(403, "Köhnə PIN səhvdir")
        h, s = new_pin(new)
        c.execute("UPDATE users SET pin_hash=?, salt=?, must_change=0 WHERE id=?", (h, s, u["id"]))
        audit(c, u, "PIN dəyişdirildi")
    return {"ok": True}

# ---------------- users (admin) ----------------
@app.get("/api/users")
def list_users(request: Request):
    need_admin(request)
    with db() as c:
        return [dict(id=r["id"], name=r["name"], role=r["role"], active=r["active"], must_change=r["must_change"],
                     locked=r["locked_until"] > time.time(), created=r["created"])
                for r in c.execute("SELECT * FROM users ORDER BY active DESC, role, name")]

@app.post("/api/users")
def create_user(request: Request, payload: dict = Body(...)):
    need_admin(request)
    name = text(payload.get("name"), "Ad", 40, True)
    role = payload.get("role")
    if role not in ("admin", "kassir"): raise HTTPException(400, "Rol yanlışdır")
    pin = str(payload.get("pin") or "")
    if not valid_pin(pin): raise HTTPException(400, "PIN 4–6 rəqəm olmalıdır")
    approver = approve(request, payload.get("approve_pin"), "Yeni istifadəçi")
    with db() as c:
        h, s = new_pin(pin)
        c.execute("INSERT INTO users(name,role,pin_hash,salt,must_change,created) VALUES(?,?,?,?,1,?)", (name, role, h, s, iso()))
        audit(c, me(request), "İstifadəçi əlavə edildi", f"{name} · {role}", approver)
    return {"ok": True}

@app.put("/api/users/{uid}")
def update_user(uid: int, request: Request, payload: dict = Body(...)):
    need_admin(request)
    approver = approve(request, payload.get("approve_pin"), "İstifadəçi dəyişikliyi")
    with db() as c:
        u = c.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
        if not u: raise HTTPException(404, "İstifadəçi tapılmadı")
        changes = []
        if "active" in payload and bool(payload["active"]) != bool(u["active"]):
            if not payload["active"] and u["role"] == "admin" and \
               c.execute("SELECT COUNT(*) n FROM users WHERE role='admin' AND active=1").fetchone()["n"] <= 1:
                raise HTTPException(400, "Son aktiv admini deaktiv etmək olmaz")
            c.execute("UPDATE users SET active=? WHERE id=?", (1 if payload["active"] else 0, uid))
            if not payload["active"]: c.execute("DELETE FROM sessions WHERE user_id=?", (uid,))
            changes.append("aktiv" if payload["active"] else "deaktiv")
        if payload.get("pin"):
            pin = str(payload["pin"])
            if not valid_pin(pin): raise HTTPException(400, "PIN 4–6 rəqəm olmalıdır")
            h, s = new_pin(pin)
            c.execute("UPDATE users SET pin_hash=?, salt=?, must_change=1, failed=0, locked_until=0 WHERE id=?", (h, s, uid))
            changes.append("PIN sıfırlandı")
        if payload.get("unlock"):
            c.execute("UPDATE users SET failed=0, locked_until=0 WHERE id=?", (uid,)); changes.append("kilid açıldı")
        audit(c, me(request), "İstifadəçi dəyişdirildi", f"{u['name']}: {', '.join(changes) or '—'}", approver)
    return {"ok": True}

@app.get("/api/audit")
def list_audit(request: Request, limit: int = 300, q: str = ""):
    need_admin(request)
    limit = max(1, min(limit, 2000))
    with db() as c:
        if q:
            like = f"%{q}%"
            rows = c.execute("""SELECT * FROM audit WHERE action LIKE ? OR detail LIKE ? OR user_name LIKE ? OR approver LIKE ?
                                ORDER BY id DESC LIMIT ?""", (like, like, like, like, limit)).fetchall()
        else:
            rows = c.execute("SELECT * FROM audit ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]

# ---------------- products ----------------
def prod_out(r, admin):
    d = dict(r)
    if not admin: d.pop("cost", None)
    return d

@app.get("/api/products")
def list_products(request: Request, all: int = 0):
    admin = me(request)["role"] == "admin"
    with db() as c:
        q = "SELECT * FROM products" + ("" if all else " WHERE active=1") + " ORDER BY active DESC, category, name"
        return [prod_out(r, admin) for r in c.execute(q)]

@app.get("/api/catalog-version")
def catalog_version():
    with db() as c:
        return {"v": c.execute("SELECT v FROM counters WHERE k='catalog_ver'").fetchone()["v"]}

@app.get("/api/categories")
def list_categories():
    with db() as c:
        return [r["category"] for r in c.execute("SELECT DISTINCT category FROM products WHERE category<>'' ORDER BY category")]

@app.post("/api/cart/remove")
def cart_remove(request: Request, payload: dict = Body(...)):
    """Satışdan əvvəl səbətdən mal silmək / sayını azaltmaq — admin PIN-i və jurnal (gizli satış silinməsinə qarşı)."""
    user = me(request)
    kind = payload.get("kind")
    if kind not in ("line", "decrease", "all"): raise HTTPException(400, "Naməlum əməliyyat")
    items = payload.get("items") or []
    if not isinstance(items, list) or not items or len(items) > 200: raise HTTPException(400, "Mal siyahısı boşdur")
    label = {"line": "Səbətdən mal silindi", "decrease": "Səbətdə say azaldıldı", "all": "Səbət tam təmizləndi"}[kind]
    approver = approve(request, payload.get("approve_pin"), label)
    parts, total = [], 0.0
    for it in items[:50]:
        try: q, p = float(it.get("qty") or 0), float(it.get("price") or 0)
        except (TypeError, ValueError): raise HTTPException(400, "Say və ya qiymət səhvdir")
        total += q * p
        parts.append(f"{str(it.get('name') or '?')[:40]} × {q:g}")
    with db() as c:
        audit(c, user, label, f"{'; '.join(parts)} · {az(round(total, 2))}", approver)
    return {"ok": True}

@app.get("/api/categories/standard")
def standard_categories(): return STD_CATEGORIES

# ---- barkod → beynəlxalq açıq baza (Open Food / Beauty / Products Facts) ----
OFF_SOURCES = [("https://world.openfoodfacts.org", None),
               ("https://world.openbeautyfacts.org", "Şəxsi gigiyena"),
               ("https://world.openproductsfacts.org", "Məişət kimyası")]
OFF_MAP = [  # (açar sözlər, bölmə) — sıra vacibdir
    (("tobacco", "cigarette", "cigar", "smoking"), "Tütün məhsulları"),
    (("alcoholic", "wine", "beer", "spirit", "vodka", "whisk", "cognac", "brandy", "liqueur", "champagne", "sparkling-wine"), "Spirtli içkilər"),
    (("teas", "tea-", "coffee"), "Çay və qəhvə"),
    (("baby", "infant"), "Uşaq malları"),
    (("beverage", "water", "juice", "soda", "drink", "nectar"), "Spirtsiz içkilər"),
    (("dair", "milk", "cheese", "yogurt", "yoghurt", "butter", "kefir", "egg"), "Süd məhsulları və yumurta"),
    (("chocolate", "candies", "candy", "confectioner", "biscuit", "cake", "sweet", "wafer", "cookie", "dessert", "chewing-gum"), "Şirniyyat və peçenye"),
    (("bread", "bakery", "flatbread", "lavash"), "Çörək və un məmulatları"),
    (("meat", "poultry", "chicken", "sausage", "fish", "seafood", "ham"), "Ət, toyuq, balıq"),
    (("canned", "preserve", "pickle", "jam"), "Konservlər"),
    (("fruit", "vegetable"), "Meyvə-tərəvəz"),
    (("cereal", "pasta", "rice", "flour", "sugar", "oil", "legume", "groat", "spice", "condiment", "sauce", "salt", "noodle"), "Quru ərzaq"),
    (("stationer", "notebook", "pencil", "office-supplies", "books", "school-supplies"), "Dəftərxana və kitab"),
    (("detergent", "cleaning", "household"), "Məişət kimyası"),
    (("shampoo", "soap", "toothpaste", "hygiene", "cosmetic", "deodorant"), "Şəxsi gigiyena"),
]
def off_category(tags, default):
    joined = " ".join(tags or []).lower().replace("non-alcoholic", "").replace("alcohol-free", "")
    for words, cat in OFF_MAP:
        if any(w in joined for w in words): return cat
    return default or ""

def _http_get(url, limit, timeout=6):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "KassaPro/1.0 (POS)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = r.read(limit + 1)
        if len(data) > limit: raise ValueError("too large")
        return data, (r.headers.get("Content-Type") or "")

_lookup_cache = {}
_image_urls = {}

CATALOG_DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "catalog", "catalog.db")
CATALOG_DEFAULT = {"beauty": "Şəxsi gigiyena", "products": "Məişət kimyası"}
def catalog_row(code):
    """Yerli kataloqda barkod; UPC-A (12 rəqəm) ↔ EAN-13 ("0"+kod) hər iki formada yoxlanır."""
    if not os.path.exists(CATALOG_DB): return None
    alts = [code] + (["0" + code] if len(code) == 12 else []) + ([code[1:]] if len(code) == 13 and code[0] == "0" else [])
    try:
        con = sqlite3.connect(f"file:{CATALOG_DB}?mode=ro", uri=True); con.row_factory = sqlite3.Row
        try:
            for a in alts:
                r = con.execute("SELECT * FROM items WHERE code=?", (a,)).fetchone()
                if r:
                    d = dict(r)
                    return {"product_name": d["name"], "product_name_az": d["name_az"], "product_name_ru": d["name_ru"],
                            "product_name_en": d["name_en"], "product_name_tr": d["name_tr"], "brands": d["brand"],
                            "quantity": d["quantity"], "categories_tags": d["cats"].split(), "image_front_url": d["image"],
                            "source": d["source"]}
        finally: con.close()
    except sqlite3.Error:
        return None
    return None

def catalog_info():
    if not os.path.exists(CATALOG_DB): return {"count": 0, "built": None}
    try:
        con = sqlite3.connect(f"file:{CATALOG_DB}?mode=ro", uri=True)
        try:
            n = con.execute("SELECT COUNT(*) FROM items").fetchone()[0]
            b = con.execute("SELECT v FROM meta WHERE k='built'").fetchone()
            return {"count": n, "built": b[0] if b else None}
        finally: con.close()
    except sqlite3.Error:
        return {"count": 0, "built": None}

def _off_result(code, p, default_cat, source):
    name = (p.get("product_name_az") or p.get("product_name") or p.get("product_name_en") or p.get("product_name_tr")
            or p.get("product_name_ru") or "").strip()
    brand = (p.get("brands") or "").split(",")[0].strip()
    btoks = [t for t in re.split(r"[\s/,.-]+", brand.lower()) if len(t) > 2 and t not in ("sa", "nv", "llc", "mmc", "ltd", "inc", "services", "company")]
    if brand and len(brand) <= 25 and not any(t in name.lower() for t in btoks): name = f"{brand} {name}".strip()
    if not name: return None
    res = {"found": True, "local": False, "name": name[:80], "label": (p.get("quantity") or "")[:30],
           "category": off_category(p.get("categories_tags"), default_cat), "has_image": False, "source": source}
    img = p.get("image_front_url") or ""
    if img.startswith("https://images.open") and any(h in img for h in ("openfoodfacts.org/", "openbeautyfacts.org/", "openproductsfacts.org/")):
        res["has_image"] = True; _image_urls[code] = img
    return res

def find_image_url(code):
    """Barkodun şəkil ünvanı: əvvəl yaddaş, sonra yerli kataloq, sonra internetdəki açıq baza."""
    if code in _image_urls: return _image_urls[code]
    cands = []
    row = catalog_row(code)
    if row and row.get("image_front_url"): cands.append(row["image_front_url"])
    if not cands:
        for base, _ in OFF_SOURCES:
            try:
                raw, _ = _http_get(f"{base}/api/v2/product/{code}.json?fields=image_front_url", 100_000)
                j = json.loads(raw)
            except Exception:
                continue
            u = (j.get("product") or {}).get("image_front_url") if j.get("status") == 1 else None
            if u: cands.append(u); break
    for img in cands:
        if img.startswith("https://images.open") and any(h in img for h in ("openfoodfacts.org/", "openbeautyfacts.org/", "openproductsfacts.org/")):
            _image_urls[code] = img; return img
    return None

def download_photo(code):
    if not re.fullmatch(r"\d{8,14}", code or ""): raise HTTPException(400, "Bu malın barkodu yoxdur — şəkli əllə əlavə edin")
    url = find_image_url(code)
    if not url: raise HTTPException(404, "Bazada bu barkodun şəkli yoxdur — şəkli əllə əlavə edin")
    try: data, _ = _http_get(url, 1_900_000, timeout=45)
    except Exception: raise HTTPException(504, "Şəkil serveri cavab vermədi — bir az sonra yenidən yoxlayın")
    if not (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n"): raise HTTPException(415, "Şəkil formatı uyğun deyil")
    mime = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(data).decode()

@app.get("/api/barcode-photo/{code}")
def barcode_photo(code: str, request: Request):
    me(request); return {"image_b64": download_photo(code)}

@app.post("/api/products/{pid}/fetch-image")
def product_fetch_image(pid: int, request: Request):
    """Şəkli olmayan mala şəkli barkoda görə bazadan yükləyir (yalnız admin; jurnala yazılır)."""
    need_admin(request); user = me(request)
    with db() as c:
        p = c.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
    if not p: raise HTTPException(404, "Məhsul tapılmadı")
    b64 = download_photo(p["barcode"])
    with lock, db() as c:
        path = save_image(pid, b64)
        c.execute("UPDATE products SET image=? WHERE id=?", (path, pid)); bump(c)
        audit(c, user, "Məhsul şəkli bazadan yükləndi", f"{p['name']} · barkod {p['barcode']}")
    return {"id": pid, "image": path}

@app.get("/api/catalog/info")
def catalog_info_api(request: Request):
    me(request); return catalog_info()

# ---- tərəzi barkodu (etiket tərəzisi): PP CCCCC VVVVV K — PP prefiks, CCCCC malın tərəzi kodu, VVVVV çəki (q) və ya məbləğ (qəpik) ----
SCALE_DEFAULT = {"enabled": True, "prefixes": ["20", "21", "22", "23", "24", "25", "26", "27", "28", "29"], "value": "weight"}
def scale_config(c):
    try: cfg = {**SCALE_DEFAULT, **json.loads(get_meta(c, "scale_cfg", "{}") or "{}")}
    except ValueError: cfg = dict(SCALE_DEFAULT)
    return cfg

@app.get("/api/scale-config")
def get_scale_config(request: Request):
    me(request)
    with db() as c: return scale_config(c)

@app.post("/api/scale-config")
def set_scale_config(request: Request, payload: dict = Body(...)):
    need_admin(request); user = me(request)
    prefixes = [p.strip() for p in str(payload.get("prefixes") or "").replace(";", ",").split(",") if p.strip()]
    if not prefixes or not all(re.fullmatch(r"\d{2}", p) for p in prefixes) or len(prefixes) > 10:
        raise HTTPException(400, "Prefikslər 2 rəqəmli olmalıdır, vergüllə: 20, 21, 22")
    value = payload.get("value")
    if value not in ("weight", "price"): raise HTTPException(400, "Barkodun içindəki dəyər: çəki və ya məbləğ")
    cfg = {"enabled": bool(payload.get("enabled")), "prefixes": prefixes, "value": value}
    approver = approve(request, payload.get("approve_pin"), "Tərəzi barkodu ayarı")
    with db() as c:
        set_meta(c, "scale_cfg", json.dumps(cfg)); bump(c)
        audit(c, user, "Tərəzi barkodu ayarı", f"{'açıq' if cfg['enabled'] else 'söndürülüb'} · prefiks {','.join(prefixes)} · "
              f"{'çəki' if value == 'weight' else 'məbləğ'}", approver)
    return cfg
@app.get("/api/barcode-image/{code}")
def barcode_image(code: str, request: Request):
    me(request)
    img = _image_urls.get(code)
    if not img: raise HTTPException(404, "Şəkil yoxdur")
    try:
        data, _ = _http_get(img, 1_900_000, timeout=45)   # şəkil serveri bəzən yavaş olur
    except Exception:
        raise HTTPException(504, "Şəkil yüklənmədi — sonra əllə əlavə edin")
    if not (data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n"): raise HTTPException(415, "Şəkil formatı uyğun deyil")
    mime = "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"
    return {"image_b64": f"data:{mime};base64," + base64.b64encode(data).decode()}

@app.get("/api/barcode-lookup/{code}")
def barcode_lookup(code: str, request: Request):
    me(request)
    if not re.fullmatch(r"\d{8,14}", code): raise HTTPException(400, "Barkod 8–14 rəqəm olmalıdır")
    with db() as c:
        r = c.execute("SELECT id, name FROM products WHERE barcode=?", (code,)).fetchone()
        if r: return {"found": True, "local": True, "id": r["id"], "name": r["name"]}
    if code in _lookup_cache: return _lookup_cache[code]
    res = {"found": False, "local": False}
    # 1) yerli kataloq (catalog/catalog.db) — internetsiz, dərhal
    row = catalog_row(code)
    if row:
        r = _off_result(code, row, CATALOG_DEFAULT.get(row.get("source")), "yerli kataloq")
        if r: res = r
    # 2) internetdə açıq baza
    fields = "product_name,product_name_az,product_name_ru,product_name_en,brands,quantity,categories_tags,image_front_url"
    for base, default_cat in ([] if res["found"] else OFF_SOURCES):
        try:
            raw, _ = _http_get(f"{base}/api/v2/product/{code}.json?fields={fields}", 400_000)
            j = json.loads(raw)
        except Exception:
            continue
        p = j.get("product") if j.get("status") == 1 else None
        if not p: continue
        r = _off_result(code, p, default_cat, base.replace("https://world.", ""))
        if r: res = r; break
    if len(_lookup_cache) > 500: _lookup_cache.clear()
    _lookup_cache[code] = res
    return res

def product_fields(p, admin, partial):
    f = {}
    def has(k): return (k in p) or not partial
    if has("name"): f["name"] = text(p.get("name"), "Məhsulun adı", 80, True)
    if has("category"): f["category"] = text(p.get("category"), "Kateqoriya", 40) or "Digər"
    if has("unit"):
        if p.get("unit") not in ("ədəd", "kq"): raise HTTPException(400, "Satış növü yanlışdır")
        f["unit"] = p["unit"]
    if has("label"): f["label"] = text(p.get("label"), "Qablaşdırma", 30)
    if has("price"):
        f["price"] = round2(num(p.get("price"), "Satış qiyməti"))
        if f["price"] <= 0: raise HTTPException(400, "Satış qiyməti 0-dan böyük olmalıdır")
    if admin and has("cost") and p.get("cost") not in (None, ""): f["cost"] = round2(num(p.get("cost"), "Alış qiyməti"))
    if has("barcode"):
        b = text(p.get("barcode"), "Barkod", 32)
        if b and not re.fullmatch(r"[0-9A-Za-z\-]+", b): raise HTTPException(400, "Barkod yalnız rəqəm/hərf ola bilər")
        f["barcode"] = b or None
    if has("stock"): f["stock"] = num(p.get("stock") or 0, "Stok miqdarı")
    if has("min_stock"): f["min_stock"] = num(p.get("min_stock") or 0, "Minimum limit")
    if "icon" in p: f["icon"] = text(p.get("icon"), "İkon", 8) or "📦"
    if "active" in p: f["active"] = 1 if p.get("active") else 0
    if "fav" in p: f["fav"] = 1 if p.get("fav") else 0
    return f

def save_image(pid, b64):
    data = b64.split(",", 1)[1] if b64.startswith("data:") else b64
    try: raw = base64.b64decode(data, validate=True)
    except Exception: raise HTTPException(400, "Şəkil oxunmadı")
    if len(raw) > 2_000_000: raise HTTPException(400, "Şəkil 2 MB-dan böyük olmamalıdır")
    if raw[:3] == b"\xff\xd8\xff": ext = "jpg"
    elif raw[:8] == b"\x89PNG\r\n\x1a\n": ext = "png"
    else: raise HTTPException(400, "Yalnız JPG və ya PNG şəkil")
    name = f"p{pid}_{int(time.time())}.{ext}"
    with open(os.path.join(IMG_DIR, name), "wb") as fh: fh.write(raw)
    return f"img/products/{name}"

def cat_colors(c, category, exclude_id=None):
    r = c.execute("SELECT cat_color, cat_bg FROM products WHERE category=? AND id<>? LIMIT 1", (category, exclude_id or -1)).fetchone()
    if r: return r["cat_color"], r["cat_bg"]
    n = c.execute("SELECT COUNT(DISTINCT category) n FROM products").fetchone()["n"]
    return CAT_PALETTE[n % len(CAT_PALETTE)]

@app.post("/api/products")
def create_product(request: Request, payload: dict = Body(...)):
    admin = me(request)["role"] == "admin"
    f = product_fields(payload, admin, partial=False)
    with db() as c:
        if f["barcode"] and c.execute("SELECT 1 FROM products WHERE barcode=?", (f["barcode"],)).fetchone():
            raise HTTPException(409, "Bu barkodla məhsul artıq var")
    approver = approve(request, payload.get("approve_pin"), "Yeni məhsul")
    with lock, db() as c:
        col, bg = cat_colors(c, f["category"])
        f.setdefault("icon", "📦"); f.setdefault("cost", 0)
        keys = list(f.keys()) + ["cat_color", "cat_bg"]
        pid = c.execute(f"INSERT INTO products({','.join(keys)}) VALUES({','.join('?' * len(keys))})",
                        [f[k] for k in f] + [col, bg]).lastrowid
        if payload.get("image_b64"):
            c.execute("UPDATE products SET image=? WHERE id=?", (save_image(pid, payload["image_b64"]), pid))
        bump(c)
        audit(c, me(request), "Məhsul əlavə edildi", f"{f['name']} · {az(f['price'])} · stok {f['stock']:g} {f['unit']}", approver)
        return prod_out(c.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone(), admin)

FIELD_AZ = {"name": "ad", "category": "kateqoriya", "unit": "satış növü", "label": "qablaşdırma", "price": "qiymət",
            "cost": "alış qiyməti", "barcode": "barkod", "stock": "stok", "min_stock": "min. limit", "icon": "ikon", "active": "aktiv", "fav": "tez-tez satılan"}

@app.put("/api/products/{pid}")
def update_product(pid: int, request: Request, payload: dict = Body(...)):
    admin = me(request)["role"] == "admin"
    f = product_fields(payload, admin, partial=True)
    with db() as c:
        old = c.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()
        if not old: raise HTTPException(404, "Məhsul tapılmadı")
        if f.get("barcode") and c.execute("SELECT 1 FROM products WHERE barcode=? AND id<>?", (f["barcode"], pid)).fetchone():
            raise HTTPException(409, "Bu barkodla başqa məhsul var")
    changes = [f"{FIELD_AZ[k]}: {old[k] if old[k] is not None else '—'} → {v if v is not None else '—'}"
               for k, v in f.items() if old[k] != v]
    if not changes and not payload.get("image_b64"): return prod_out(old, admin)
    approver = approve(request, payload.get("approve_pin"), "Stok/məhsul düzəlişi")
    with lock, db() as c:
        if "category" in f and f["category"] != old["category"]:
            f["cat_color"], f["cat_bg"] = cat_colors(c, f["category"], pid)
        if f:
            c.execute(f"UPDATE products SET {', '.join(k + '=?' for k in f)} WHERE id=?", list(f.values()) + [pid])
        if payload.get("image_b64"):
            c.execute("UPDATE products SET image=? WHERE id=?", (save_image(pid, payload["image_b64"]), pid))
            changes.append("şəkil yeniləndi")
        bump(c)
        audit(c, me(request), "Məhsul düzəlişi", f"{old['name']} — " + "; ".join(changes), approver)
        return prod_out(c.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone(), admin)

# ---------------- customers / nisyə ----------------
KIND_AZ = {"sale": "Nisyə satış", "payment": "Ödəniş", "return": "İadə", "writeoff": "Borc silindi"}

def debt_aging(c, cid):
    """Borcun yaşı: ödənişlər/iadələr ən köhnə borcdan bağlanır (FIFO). Qalan hər borc hissəsi öz tarixinə görə qruplanır."""
    queue = []   # [ts, qalıq]
    for e in c.execute("SELECT ts, amount FROM debt_entries WHERE customer_id=? ORDER BY id", (cid,)).fetchall():
        amt = float(e["amount"])
        if amt > 0: queue.append([e["ts"], amt])
        else:
            amt = -amt
            while amt > 1e-9 and queue:
                take = min(amt, queue[0][1]); queue[0][1] -= take; amt -= take
                if queue[0][1] <= 1e-9: queue.pop(0)
    today = now().date(); b = {"d0": 0.0, "d30": 0.0, "d60": 0.0, "d90": 0.0}; oldest = None
    for ts, left in queue:
        try: days = (today - datetime.date.fromisoformat(ts[:10])).days
        except ValueError: days = 0
        oldest = days if oldest is None else max(oldest, days)
        b["d0" if days <= 30 else "d30" if days <= 60 else "d60" if days <= 90 else "d90"] += left
    return {k: round2(v) for k, v in b.items()}, oldest

@app.get("/api/customers")
def list_customers():
    with db() as c:
        out = []
        for r in c.execute("SELECT * FROM customers WHERE active=1 ORDER BY name").fetchall():
            d = dict(r); d["debt"] = customer_debt(c, r["id"])
            d["oldest_days"] = debt_aging(c, r["id"])[1] if d["debt"] > 0 else None
            out.append(d)
        return out

@app.get("/api/customers/{cid}/statement")
def customer_statement(cid: int, request: Request):
    """Hesab çıxarışı: bütün hərəkətlər, hər sətirdən sonra qalıq."""
    me(request)
    with db() as c:
        r = c.execute("SELECT * FROM customers WHERE id=?", (cid,)).fetchone()
        if not r: raise HTTPException(404, "Müştəri tapılmadı")
        bal, rows = 0.0, []
        for e in c.execute("SELECT ts, kind, amount, note, method, user_name FROM debt_entries WHERE customer_id=? ORDER BY id", (cid,)).fetchall():
            bal = round2(bal + e["amount"])
            rows.append({**dict(e), "kind_az": KIND_AZ.get(e["kind"], e["kind"]), "balance": bal})
        aging, oldest = debt_aging(c, cid)
        return {"customer": {"name": r["name"], "phone": r["phone"], "gender": r["gender"], "limit_amt": r["limit_amt"]},
                "shop": SHOP, "generated": iso(), "rows": rows, "debt": customer_debt(c, cid), "aging": aging, "oldest_days": oldest}

@app.get("/api/customers/{cid}")
def get_customer(cid: int):
    with db() as c:
        r = c.execute("SELECT * FROM customers WHERE id=?", (cid,)).fetchone()
        if not r: raise HTTPException(404, "Müştəri tapılmadı")
        d = dict(r); d["debt"] = customer_debt(c, cid)
        hist = c.execute("SELECT * FROM debt_entries WHERE customer_id=? ORDER BY id DESC LIMIT 60", (cid,)).fetchall()
        d["history"] = [dict(h, kind_az=KIND_AZ.get(h["kind"], h["kind"])) for h in hist]
        last = c.execute("SELECT ts FROM debt_entries WHERE customer_id=? AND kind='sale' ORDER BY id DESC LIMIT 1", (cid,)).fetchone()
        d["last_debt_ts"] = last["ts"] if last else None
        d["aging"], d["oldest_days"] = debt_aging(c, cid)
        return d

@app.post("/api/customers")
def create_customer(request: Request, payload: dict = Body(...)):
    name = text(payload.get("name"), "Ad və Soyad", 60, True)
    gender = payload.get("gender") if payload.get("gender") in ("bəy", "xanım") else ""
    limit_amt = num(payload.get("limit_amt") or 0, "Borc limiti")
    start_debt = num(payload.get("start_debt") or 0, "Başlanğıc borc")
    with db() as c:
        cid = c.execute("INSERT INTO customers(name,phone,limit_amt,note,created,gender) VALUES(?,?,?,?,?,?)",
                        (name, text(payload.get("phone"), "Telefon", 30), limit_amt, text(payload.get("note"), "Qeyd", 200), iso(), gender)).lastrowid
        if start_debt:
            c.execute("INSERT INTO debt_entries(customer_id,ts,kind,amount,note,user_name) VALUES(?,?,?,?,?,?)",
                      (cid, iso(), "sale", start_debt, "Başlanğıc borc", me(request)["name"]))
        audit(c, me(request), "Nisyə müştərisi əlavə edildi", f"{name} · limit {az(limit_amt)}" + (f" · başlanğıc borc {az(start_debt)}" if start_debt else ""))
    return get_customer(cid)

@app.put("/api/customers/{cid}")
def update_customer(cid: int, request: Request, payload: dict = Body(...)):
    with db() as c:
        cu = c.execute("SELECT * FROM customers WHERE id=?", (cid,)).fetchone()
        if not cu: raise HTTPException(404, "Müştəri tapılmadı")
    f = {}
    if "gender" in payload: f["gender"] = payload["gender"] if payload["gender"] in ("bəy", "xanım") else ""
    if "phone" in payload: f["phone"] = text(payload["phone"], "Telefon", 30)
    if "note" in payload: f["note"] = text(payload["note"], "Qeyd", 200)
    if "name" in payload: f["name"] = text(payload["name"], "Ad", 60, True)
    approver = ""
    if "limit_amt" in payload:
        f["limit_amt"] = num(payload["limit_amt"], "Borc limiti")
        if f["limit_amt"] != cu["limit_amt"]: approver = approve(request, payload.get("approve_pin"), "Borc limiti dəyişikliyi")
    changes = [f"{k}: {cu[k]} → {v}" for k, v in f.items() if cu[k] != v]
    if changes:
        with db() as c:
            c.execute(f"UPDATE customers SET {', '.join(k + '=?' for k in f)} WHERE id=?", list(f.values()) + [cid])
            audit(c, me(request), "Müştəri məlumatı dəyişdirildi", f"{cu['name']} — " + "; ".join(changes), approver)
    return get_customer(cid)

@app.post("/api/customers/{cid}/payment")
def customer_payment(cid: int, request: Request, payload: dict = Body(...)):
    amount = round2(num(payload.get("amount"), "Məbləğ"))
    if amount <= 0: raise HTTPException(400, "Məbləğ müsbət olmalıdır")
    method = payload.get("method") if payload.get("method") in ("nağd", "kart") else "nağd"
    with db() as c:
        cu = c.execute("SELECT * FROM customers WHERE id=?", (cid,)).fetchone()
        if not cu: raise HTTPException(404, "Müştəri tapılmadı")
        debt = customer_debt(c, cid)
        if amount > debt + 1e-9: raise HTTPException(400, f"Ödəniş borcdan çoxdur (borc: {az(debt)})")
        c.execute("INSERT INTO debt_entries(customer_id,ts,kind,amount,note,method,user_name) VALUES(?,?,?,?,?,?,?)",
                  (cid, iso(), "payment", -amount, f"Ödəniş ({method})", method, me(request)["name"]))
        audit(c, me(request), "Nisyə ödənişi qəbul edildi", f"{cu['name']} · {az(amount)} · {method} · qalıq {az(debt - amount)}")
    return get_customer(cid)

@app.post("/api/customers/{cid}/writeoff")
def customer_writeoff(cid: int, request: Request, payload: dict = Body(...)):
    amount = round2(num(payload.get("amount"), "Məbləğ"))
    note = text(payload.get("note"), "Səbəb", 200, True)
    with db() as c:
        cu = c.execute("SELECT * FROM customers WHERE id=?", (cid,)).fetchone()
        if not cu: raise HTTPException(404, "Müştəri tapılmadı")
        debt = customer_debt(c, cid)
    if amount <= 0 or amount > debt + 1e-9: raise HTTPException(400, f"Məbləğ 0 ilə {az(debt)} arasında olmalıdır")
    approver = approve(request, payload.get("approve_pin"), "Nisyə borcunun silinməsi")
    with db() as c:
        c.execute("INSERT INTO debt_entries(customer_id,ts,kind,amount,note,user_name) VALUES(?,?,?,?,?,?)",
                  (cid, iso(), "writeoff", -amount, f"Borc silindi: {note}", me(request)["name"]))
        audit(c, me(request), "Nisyə borcu silindi", f"{cu['name']} · {az(amount)} · səbəb: {note}", approver)
    return get_customer(cid)

@app.post("/api/customers/{cid}/reminder-log")
def reminder_log(cid: int, request: Request):
    with db() as c:
        cu = c.execute("SELECT name FROM customers WHERE id=?", (cid,)).fetchone()
        if not cu: raise HTTPException(404, "Müştəri tapılmadı")
        audit(c, me(request), "WhatsApp xatırlatma", f"{cu['name']} · borc {az(customer_debt(c, cid))}")
    return {"ok": True}

# ---------------- fiscal (eKassam kassa aparatı) ----------------
import ekassam as EK

def _env_ekassam():
    """Real terminalın ünvanı/açarı: əvvəl İdarəetmə ayarı, yoxdursa mühit dəyişəni və ya layihənin .env faylı."""
    out = {k: os.environ.get(k, "") for k in ("EKASSAM_HOST", "EKASSAM_KEY")}
    for p in (os.path.join(HERE, ".env"), os.path.join(HERE, "..", "..", ".env")):
        if all(out.values()) or not os.path.exists(p): continue
        with open(p, encoding="utf-8-sig", errors="replace") as f:
            for line in f:
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1); k = k.strip()
                    if k in out and not out[k]: out[k] = v.strip()
    return out

def _norm_host(h):
    h = (h or "").strip().rstrip("/")
    if not h: return ""
    if not h.startswith("http"): h = "http://" + h
    if not re.search(r":\d+(/|$)", h.split("//", 1)[1]): h += ":9876"
    if "/api/v1" not in h: h = h.split("/api")[0] + "/api/v1"
    return h

def fiscal_settings(c):
    return {"mode": get_meta(c, "fiscal_mode", "test"), "vat": float(get_meta(c, "fiscal_vat", "2") or 0),
            "host": get_meta(c, "fiscal_host", ""), "key": get_meta(c, "fiscal_key", ""),
            "bank": get_meta(c, "fiscal_bank", "1") == "1", "auto_open": get_meta(c, "fiscal_auto_open", "1") == "1"}

def fiscal_client(c=None):
    """(mode, EKassam|None). test = firmanın rəsmi test serveri, live = mağazadakı terminal."""
    if c is None:
        with db() as c2: s = fiscal_settings(c2)
    else: s = fiscal_settings(c)
    if s["mode"] == "test":
        return "test", EK.EKassam(EK.TEST_BASE, EK.TEST_KEY, vat_percent=s["vat"], use_bank=False)
    if s["mode"] == "live":
        env = _env_ekassam()
        host, key = _norm_host(s["host"] or env["EKASSAM_HOST"]), s["key"] or env["EKASSAM_KEY"]
        if not host or not key:
            raise HTTPException(503, {"code": "fiscal", "message": "Kassa aparatı: real terminalın IP ünvanı və ya açarı yazılmayıb (İdarəetmə → Kassa aparatı)"})
        return "live", EK.EKassam(host, key, vat_percent=s["vat"], use_bank=s["bank"])
    return "off", None

def vat_percent(c):
    return float(get_meta(c, "fiscal_vat", "2") or 0)

def fiscal_fail(e):
    msg = getattr(e, "message", str(e)); code = getattr(e, "code", "")
    if code == "SHIFT_EXPIRED": msg = "Aparatda növbə 24 saatdan çox açıqdır — əvvəlcə Z-hesabat vurun"
    elif code == "CASHIER_NOT_LOGGED_IN": msg = "Terminalda kassir daxil olmayıb — terminalda girişi edin"
    elif code in ("AUTH_INVALID_TOKEN", "AUTH_INVALID_KEY"): msg = "Terminalın açarı Kassa Pro-dakı açarla eyni deyil"
    elif code == "AUTH_TIMESTAMP_EXPIRED": msg = "Kompüterin saatı ilə terminalın saatı arasında fərq 50 saniyədən çoxdur"
    if not msg.lower().startswith("kassa aparat"): msg = f"Kassa aparatı: {msg}"
    return HTTPException(502, {"code": "fiscal", "message": msg + (f" [{code}]" if code and code != "NETWORK" else "")})

_fiscal_shift_cache = {"t": 0}
def fiscal_call(cli, fn, user=None):
    """Növbə bağlıdırsa (ayar açıqdırsa) avtomatik açıb bir dəfə təkrarlayır."""
    try: return fn()
    except EK.FiscalError as e:
        if e.code == "SHIFT_NOT_OPEN":
            with db() as c: auto = fiscal_settings(c)["auto_open"]
            if auto:
                try: cli.open_shift()
                except EK.FiscalError as e2:
                    if e2.code != "SHIFT_ALREADY_OPEN": raise fiscal_fail(e2)
                with db() as c: audit(c, user, "Aparatda növbə açıldı", "avtomatik (ilk əməliyyatdan əvvəl)")
                _fiscal_shift_cache["t"] = 0
                try: return fn()
                except EK.FiscalError as e3: raise fiscal_fail(e3)
        raise fiscal_fail(e)

_device_cache = {}
def fiscal_header(mode, cli):
    """Çekin başlığı aparatın özündən: şirkət, VÖEN, obyekt, ünvan, kassa nömrəsi (10 dəq keş)."""
    k = (mode, getattr(cli, "base", ""))
    hit = _device_cache.get(k)
    if hit and time.time() - hit[0] < 600: return hit[1]
    try: dv = cli.device()
    except Exception: return hit[1] if hit else None
    h = {x: dv.get(x) for x in ("company_name", "company_tax_number", "object_name", "object_tax_number",
                                "object_address", "cashbox_tax_number", "cashbox_factory_number", "qr_code_url")}
    _device_cache[k] = (time.time(), h)
    return h

def fake_rrn():  # yalnız test serveri üçün: orada bank modulu yoxdur, kart "kənar POS" kimi göndərilir
    return "".join(secrets.choice("0123456789") for _ in range(12))

def _fiscal_lines(c, rows):
    out = []
    for r in rows:
        p = c.execute("SELECT barcode FROM products WHERE id=?", (r["product_id"],)).fetchone()
        out.append({"product_id": r["product_id"], "name": r["name"], "unit": r["unit"], "qty": r["qty"], "price": r["price"],
                    "line_total": r["line_total"], "barcode": p["barcode"] if p else ""})
    return out

# ---------------- sales ----------------
def _compute_cart(c, items):
    subtotal, lines = 0.0, []
    for it in items:
        p = c.execute("SELECT * FROM products WHERE id=?", (it.get("product_id"),)).fetchone()
        if not p: raise HTTPException(400, f"Məhsul tapılmadı: {it.get('product_id')}")
        qty = num(it.get("qty"), "Miqdar")
        if qty <= 0: raise HTTPException(400, "Miqdar müsbət olmalıdır")
        if p["unit"] == "ədəd" and qty != int(qty): raise HTTPException(400, f"'{p['name']}' ədədlə satılır")
        line_total = round2(qty * p["price"]); subtotal += line_total
        lines.append({"product_id": p["id"], "name": p["name"], "unit": p["unit"], "qty": qty, "price": p["price"],
                      "line_total": line_total, "stock": p["stock"], "active": p["active"], "barcode": p["barcode"] or ""})
    subtotal = round2(subtotal); vp = vat_percent(c)
    return subtotal, round2(subtotal * vp / (100 + vp)), lines

@app.get("/api/sales")
def list_sales(limit: int = 20, shift: int = 0):
    with db() as c:
        rows = c.execute(f"""SELECT s.*, cu.name AS customer_name FROM sales s LEFT JOIN customers cu ON cu.id=s.customer_id
                             WHERE s.void=0 {'AND s.z_id IS NULL' if shift else ''} ORDER BY s.id DESC LIMIT ?""", (min(limit, 500),)).fetchall()
        return [dict(r) for r in rows]

def sale_detail(c, s):
    d = dict(s)
    d["items"] = [dict(i) for i in c.execute("""SELECT si.*, COALESCE((SELECT SUM(ri.qty) FROM return_items ri WHERE ri.sale_item_id=si.id),0) AS returned
                                               FROM sale_items si WHERE si.sale_id=?""", (s["id"],))]
    d["customer_debt"] = customer_debt(c, s["customer_id"]) if s["customer_id"] else None
    d["returns"] = [dict(r) for r in c.execute("SELECT no, ts, total, method FROM returns WHERE sale_id=? ORDER BY id", (s["id"],))]
    return d

@app.get("/api/sales/by-no/{no}")
def sale_by_no(no: str):
    n = int(re.sub(r"\D", "", no) or 0)
    with db() as c:
        s = c.execute("""SELECT s.*, cu.name AS customer_name FROM sales s LEFT JOIN customers cu ON cu.id=s.customer_id
                         WHERE s.no=? AND s.void=0""", (n,)).fetchone()
        if not s: raise HTTPException(404, f"#{n:06d} nömrəli çek tapılmadı")
        return sale_detail(c, s)

@app.get("/api/sales/{sid}")
def get_sale(sid: int):
    with db() as c:
        s = c.execute("""SELECT s.*, cu.name AS customer_name FROM sales s LEFT JOIN customers cu ON cu.id=s.customer_id
                         WHERE s.id=?""", (sid,)).fetchone()
        if not s: raise HTTPException(404, "Çek tapılmadı")
        return sale_detail(c, s)

@app.post("/api/sales")
def create_sale(request: Request, payload: dict = Body(...)):
    items = payload.get("items") or []
    payment = payload.get("payment")
    if payment not in ("nağd", "kart", "nisyə"): raise HTTPException(400, "Ödəniş növü yanlışdır")
    customer_id = payload.get("customer_id") if payment == "nisyə" else None
    if payment == "nisyə" and not customer_id: raise HTTPException(400, "Nisyə üçün müştəri seçilməlidir")
    if not items: raise HTTPException(400, "Səbət boşdur")
    user, approver = me(request), ""
    if payment == "nisyə":
        with db() as c:
            cu = c.execute("SELECT * FROM customers WHERE id=? AND active=1", (customer_id,)).fetchone()
            if not cu: raise HTTPException(404, "Müştəri tapılmadı")
            debt = customer_debt(c, customer_id); subtotal, _, _ = _compute_cart(c, items)
        if cu["limit_amt"] > 0 and debt + subtotal > cu["limit_amt"] + 1e-9:
            if not payload.get("approve_pin"):
                raise HTTPException(409, {"code": "limit", "message":
                    f"{cu['name']}: borc {az(debt)} + bu satış {az(subtotal)} limiti ({az(cu['limit_amt'])}) aşır"})
            approver = approve(request, payload["approve_pin"], "Nisyə limitinin aşılması")
    with db() as c:
        subtotal, vat, lines = _compute_cart(c, items)
        for ln in lines:
            if not ln["active"]: raise HTTPException(409, f"'{ln['name']}' satışdan çıxarılıb")
            if ln["stock"] < ln["qty"] - 1e-9:
                raise HTTPException(409, f"'{ln['name']}' üçün stok kifayət etmir (qalıq: {ln['stock']:g})")
        mode, cli = fiscal_client(c)
    # --- kassa aparatı: çek əvvəl terminalda vurulur, alınmazsa satış yazılmır ---
    fis, rrn, fnote = {}, None, ""
    if cli and payment in ("nağd", "kart"):
        cash_given = payload.get("cash_given")
        if mode == "test" and payment == "kart": rrn = fake_rrn()
        fis = fiscal_call(cli, lambda: cli.sale(lines, payment, user["name"], cash_given=cash_given, rrn=rrn), user)
        rrn = fis.get("rrn") or rrn
    elif cli and payment == "nisyə":
        fnote = "Nisyə — aparata göndərilmədi"
    with lock, db() as c:
        subtotal, vat, lines = _compute_cart(c, items)
        no = next_no(c, "sale_no"); ts = iso()
        sid = c.execute("""INSERT INTO sales(no,ts,payment,customer_id,subtotal,vat,total,cashier,user_id,
                           fiscal_id,fiscal_no,fiscal_short,fiscal_mode,fiscal_rrn,fiscal_note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (no, ts, payment, customer_id, subtotal, vat, subtotal, user["name"], user["id"],
                         fis.get("document_id"), fis.get("document_number"), fis.get("short_document_id"),
                         mode if fis else None, rrn, fnote)).lastrowid
        for ln in lines:
            c.execute("INSERT INTO sale_items(sale_id,product_id,name,unit,qty,price,line_total) VALUES(?,?,?,?,?,?,?)",
                      (sid, ln["product_id"], ln["name"], ln["unit"], ln["qty"], ln["price"], ln["line_total"]))
            c.execute("UPDATE products SET stock = stock - ? WHERE id=?", (ln["qty"], ln["product_id"]))
        new_debt, cname = None, None
        if payment == "nisyə":
            c.execute("INSERT INTO debt_entries(customer_id,ts,kind,amount,note,sale_id,user_name) VALUES(?,?,?,?,?,?,?)",
                      (customer_id, ts, "sale", subtotal, f"Satış #{no:06d}", sid, user["name"]))
            new_debt = customer_debt(c, customer_id)
            cname = c.execute("SELECT name FROM customers WHERE id=?", (customer_id,)).fetchone()["name"]
        bump(c)
        audit(c, user, "Satış", f"#{no:06d} · {az(subtotal)} · {payment}" + (f" ({cname})" if cname else "")
              + (f" · aparat №{fis.get('document_number')} ({mode})" if fis else (f" · {fnote}" if fnote else "")), approver)
        vp = vat_percent(c)
    for ln in lines: ln.pop("stock", None); ln.pop("active", None); ln.pop("barcode", None)
    hdr = fiscal_header(mode, cli) if fis and cli else None
    return {"id": sid, "no": f"{no:06d}", "ts": ts, "payment": payment, "customer_id": customer_id, "customer_name": cname,
            "subtotal": subtotal, "vat": vat, "vat_percent": vp, "total": subtotal, "new_debt": new_debt, "shop": SHOP, "cashier": user["name"], "items": lines,
            "fiscal": {"mode": mode if fis else None, "no": fis.get("document_number"), "short": fis.get("short_document_id"),
                       "id": fis.get("document_id"), "shift_no": fis.get("shift_document_number"), "note": fnote,
                       "header": hdr}}

# ---------------- returns (iadə) ----------------
@app.post("/api/returns")
def create_return(request: Request, payload: dict = Body(...)):
    user = me(request)
    method = payload.get("method")
    if method not in ("nağd", "kart", "nisyə"): raise HTTPException(400, "Qaytarılma üsulu yanlışdır")
    reason = text(payload.get("reason"), "Səbəb", 100, True)
    note = text(payload.get("note"), "Qeyd", 200)
    req = [(int(i.get("sale_item_id")), num(i.get("qty"), "Miqdar")) for i in (payload.get("items") or []) if num(i.get("qty") or 0, "Miqdar") > 0]
    if not req: raise HTTPException(400, "Qaytarılacaq məhsul seçilməyib")

    def check(c):
        s = c.execute("SELECT * FROM sales WHERE id=? AND void=0", (payload.get("sale_id"),)).fetchone()
        if not s: raise HTTPException(404, "Çek tapılmadı")
        if method == "nisyə" and not s["customer_id"]: raise HTTPException(400, "Bu çekdə nisyə müştərisi yoxdur")
        # pul satışın gəldiyi yolla geri qayıdır: nisyə → borcdan, kart → karta, nağd → nağd.
        # İki istisna (admin PIN + səbəb məcburi): kart çekinə nağd (POS qaytara bilmir); borcu tam ödənmiş nisyə çekinə nağd.
        exc = None
        if method != s["payment"]:
            if s["payment"] == "kart" and method == "nağd": exc = "kart çekinə nağd qaytarış"
            elif s["payment"] == "nisyə" and method == "nağd" and s["customer_id"] and customer_debt(c, s["customer_id"]) <= 0.004:
                exc = "borcu ödənmiş nisyə çekinə nağd qaytarış"
            else:
                raise HTTPException(400, f"Bu çek {s['payment']} ilə ödənilib — qaytarış da yalnız {s['payment']} ilə olur")
            if not note: raise HTTPException(400, "İstisna qaytarış üçün səbəbi «Qeyd» xanasına yazın")
        lines, total = [], 0.0
        for si_id, qty in req:
            si = c.execute("""SELECT si.*, COALESCE((SELECT SUM(qty) FROM return_items WHERE sale_item_id=si.id),0) returned
                              FROM sale_items si WHERE si.id=? AND si.sale_id=?""", (si_id, s["id"])).fetchone()
            if not si: raise HTTPException(400, "Məhsul bu çekə aid deyil")
            left = si["qty"] - si["returned"]
            if qty > left + 1e-9: raise HTTPException(400, f"'{si['name']}': ən çox {left:g} {si['unit']} qaytarmaq olar")
            if si["unit"] == "ədəd" and qty != int(qty): raise HTTPException(400, f"'{si['name']}' ədədlə qaytarılır")
            lt = round2(qty * si["price"]); total += lt
            lines.append((si, qty, lt))
        return s, lines, round2(total), exc

    with db() as c: exc = check(c)[3]
    approver = approve(request, payload.get("approve_pin"), f"İadə — istisna: {exc}" if exc else "İadə")
    # --- kassa aparatı: satış çeki aparatdan keçibsə, qaytarma çeki də aparatda vurulur ---
    fis, fnote = {}, ""
    with db() as c:
        s, lines, total, exc = check(c)
        mode, cli = fiscal_client(c)
        flines = [dict(fl, qty=qty, line_total=lt) for fl, (si, qty, lt) in zip(_fiscal_lines(c, [l[0] for l in lines]), lines)]
    if cli and s["fiscal_id"]:
        if s["fiscal_mode"] != mode:
            fnote = f"Satış {s['fiscal_mode']} rejimində vurulub — qaytarma aparata göndərilmədi"
        elif method == "nisyə":
            fnote = "Nisyə qaytarması — aparata göndərilmədi"
        else:
            rrn = fake_rrn() if (mode == "test" and method == "kart") else None
            def _refund():
                if rrn:  # test serveri: kart qaytarması kənar POS kimi
                    body_lines = cli.items(flines)
                    p = {"sum": total, "cashSum": 0.0, "cashlessSum": total, "prepaymentSum": 0.0, "creditSum": 0.0, "bonusSum": 0.0}
                    return cli.write("/refunds", {"cashier": user["name"][:64], "currency": "AZN", "refundType": 0,
                                                  "parentDocument": s["fiscal_id"], "items": body_lines, **p, "rrn": rrn,
                                                  "vatAmounts": cli.vat_amounts(total)}, bank=False)
                return cli.refund(s["fiscal_id"], flines, method, user["name"])
            fis = fiscal_call(cli, _refund, user)
    elif cli and not s["fiscal_id"]:
        fnote = "Satış aparatdan keçməyib — qaytarma da göndərilmədi"
    with lock, db() as c:
        s, lines, total, exc = check(c)
        no = next_no(c, "return_no"); ts = iso()
        rid = c.execute("""INSERT INTO returns(no,ts,sale_id,sale_no,customer_id,method,reason,note,total,user_name,approver,
                           fiscal_id,fiscal_no,fiscal_short,fiscal_note) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                        (no, ts, s["id"], s["no"], s["customer_id"], method, reason, note, total, user["name"], approver,
                         fis.get("document_id"), fis.get("document_number"), fis.get("short_document_id"), fnote)).lastrowid
        for si, qty, lt in lines:
            c.execute("INSERT INTO return_items(return_id,sale_item_id,product_id,name,unit,qty,price,line_total) VALUES(?,?,?,?,?,?,?,?)",
                      (rid, si["id"], si["product_id"], si["name"], si["unit"], qty, si["price"], lt))
            c.execute("UPDATE products SET stock = stock + ? WHERE id=?", (qty, si["product_id"]))
        new_debt = None
        if method == "nisyə":
            c.execute("INSERT INTO debt_entries(customer_id,ts,kind,amount,note,sale_id,user_name) VALUES(?,?,?,?,?,?,?)",
                      (s["customer_id"], ts, "return", -total, f"İadə R-{no:04d} (çek #{s['no']:06d})", s["id"], user["name"]))
            new_debt = customer_debt(c, s["customer_id"])
        bump(c)
        items_txt = ", ".join(f"{si['name']} {qty:g}" for si, qty, _ in lines)
        audit(c, user, "İadə (İSTİSNA)" if exc else "İadə", f"R-{no:04d} · çek #{s['no']:06d} · {az(total)} · {method} · {items_txt} · səbəb: {reason}"
              + (f" · {exc.upper()} — qeyd: {note}" if exc else "")
              + (f" · aparat №{fis.get('document_number')}" if fis else (f" · {fnote}" if fnote else "")), approver)
    return {"id": rid, "no": f"R-{no:04d}", "ts": ts, "total": total, "method": method, "new_debt": new_debt,
            "fiscal": {"no": fis.get("document_number"), "short": fis.get("short_document_id"), "note": fnote}}

# ---------------- ləğv (storno) — yalnız cari növbədəki, iadəsi olmayan çek ----------------
@app.post("/api/sales/{sid}/void")
def void_sale(sid: int, request: Request, payload: dict = Body(default={})):
    user = me(request)
    def check(c):
        s = c.execute("SELECT * FROM sales WHERE id=?", (sid,)).fetchone()
        if not s: raise HTTPException(404, "Çek tapılmadı")
        if s["void"]: raise HTTPException(409, "Bu çek artıq ləğv edilib")
        if s["z_id"] is not None: raise HTTPException(409, "Növbə bağlanıb — ləğv mümkün deyil, İadə edin")
        if c.execute("SELECT 1 FROM returns WHERE sale_id=?", (sid,)).fetchone(): raise HTTPException(409, "Bu çek üzrə iadə olub — ləğv mümkün deyil")
        return s
    with db() as c: check(c)
    approver = approve(request, payload.get("approve_pin"), "Çekin ləğvi")
    fis, fnote = {}, ""
    with db() as c:
        s = check(c); mode, cli = fiscal_client(c)
    if cli and s["fiscal_id"]:
        if s["fiscal_mode"] != mode: fnote = f"Satış {s['fiscal_mode']} rejimində vurulub — ləğv aparata göndərilmədi"
        else:
            def _void():
                if mode == "test" and s["payment"] == "kart":
                    p = {"sum": s["total"], "cashSum": 0.0, "cashlessSum": s["total"], "prepaymentSum": 0.0, "creditSum": 0.0, "bonusSum": 0.0}
                    return cli.write("/voids", {"cashier": user["name"][:64], "currency": "AZN", "parentDocument": s["fiscal_id"], **p,
                                                "rrn": s["fiscal_rrn"], "vatAmounts": cli.vat_amounts(s["total"])}, bank=False)
                return cli.void(s["fiscal_id"], s["total"], s["payment"], user["name"])
            fis = fiscal_call(cli, _void, user)
    with lock, db() as c:
        s = check(c)
        c.execute("UPDATE sales SET void=1, status='voided', fiscal_note=? WHERE id=?",
                  ((f"Ləğv: aparat №{fis.get('document_number')}" if fis else fnote), sid))
        for it in c.execute("SELECT * FROM sale_items WHERE sale_id=?", (sid,)).fetchall():
            c.execute("UPDATE products SET stock = stock + ? WHERE id=?", (it["qty"], it["product_id"]))
        if s["payment"] == "nisyə" and s["customer_id"]:
            c.execute("INSERT INTO debt_entries(customer_id,ts,kind,amount,note,sale_id,user_name) VALUES(?,?,?,?,?,?,?)",
                      (s["customer_id"], iso(), "return", -s["total"], f"Ləğv: çek #{s['no']:06d}", sid, user["name"]))
        bump(c)
        audit(c, user, "Çek ləğv edildi", f"#{s['no']:06d} · {az(s['total'])} · {s['payment']}"
              + (f" · aparat №{fis.get('document_number')}" if fis else (f" · {fnote}" if fnote else "")), approver)
    return {"ok": True, "no": f"{s['no']:06d}", "fiscal": {"no": fis.get("document_number"), "note": fnote}}

@app.get("/api/returns")
def list_returns(limit: int = 30):
    with db() as c:
        return [dict(r) for r in c.execute("SELECT * FROM returns ORDER BY id DESC LIMIT ?", (min(limit, 500),))]

# ---------------- reports / Z ----------------
def shift_data(c):
    sales = c.execute("SELECT * FROM sales WHERE z_id IS NULL AND void=0").fetchall()
    rets = c.execute("SELECT * FROM returns WHERE z_id IS NULL").fetchall()
    pays = c.execute("SELECT * FROM debt_entries WHERE z_id IS NULL AND kind='payment'").fetchall()
    by = {"nağd": 0.0, "kart": 0.0, "nisyə": 0.0}; rby = dict(by); pby = {"nağd": 0.0, "kart": 0.0}
    hourly = {}
    for s in sales:
        by[s["payment"]] += s["total"]; h = s["ts"][11:13]; hourly[h] = hourly.get(h, 0) + s["total"]
    for r in rets: rby[r["method"]] += r["total"]
    for p in pays: pby[p["method"] or "nağd"] += -p["amount"]
    gross = sum(s["total"] for s in sales); ret_total = sum(r["total"] for r in rets)
    top = [dict(r) for r in c.execute("""SELECT si.name, si.unit, SUM(si.qty) qty, SUM(si.line_total) total FROM sale_items si
                                          JOIN sales s ON s.id=si.sale_id WHERE s.z_id IS NULL AND s.void=0
                                          GROUP BY si.product_id ORDER BY total DESC LIMIT 5""")]
    cnt = len(sales)
    mv = c.execute("""SELECT COALESCE(SUM(CASE WHEN kind='deposit' THEN amount END),0) i, COALESCE(SUM(CASE WHEN kind='withdraw' THEN amount END),0) o,
                      COUNT(*) n FROM cash_moves WHERE z_id IS NULL""").fetchone()
    cash_in, cash_out = round2(mv["i"]), round2(mv["o"])
    return {"shift_start": get_meta(c, "shift_start"), "count": cnt, "gross": round2(gross),
            "cash_in": cash_in, "cash_out": cash_out, "cash_moves_count": mv["n"],
            "net": round2(gross - ret_total), "avg": round2(gross / cnt) if cnt else 0,
            "sales": {k: round2(v) for k, v in by.items()}, "returns": {k: round2(v) for k, v in rby.items()},
            "returns_total": round2(ret_total), "returns_count": len(rets),
            "debt_payments": {k: round2(v) for k, v in pby.items()}, "payments_count": len(pays),
            "cash_expected": round2(by["nağd"] - rby["nağd"] + pby["nağd"] + cash_in - cash_out),
            "card_total": round2(by["kart"] - rby["kart"] + pby["kart"]),
            "hourly": [{"h": h, "total": round2(v)} for h, v in sorted(hourly.items())], "top": top}

@app.get("/api/reports/current")
def report_current():
    with db() as c: return shift_data(c)

@app.post("/api/reports/z")
def close_z(request: Request, payload: dict = Body(default={})):
    with db() as c: d = shift_data(c); mode, cli = fiscal_client(c)
    fshift = None
    if cli:
        try: fshift = cli.shift()
        except EK.FiscalError as e: raise fiscal_fail(e)
    if not (d["count"] or d["returns_count"] or d["payments_count"] or d["cash_moves_count"] or (fshift and fshift.get("shift_open"))):
        raise HTTPException(400, "Bu növbədə heç bir əməliyyat yoxdur")
    approver = approve(request, payload.get("approve_pin"), "Z-Hesabat (növbənin bağlanması)")
    fz = None
    if cli and fshift and fshift.get("shift_open"):
        try: fz = cli.close_shift()
        except EK.FiscalError as e:
            if e.code != "SHIFT_NOT_OPEN": raise fiscal_fail(e)
        _fiscal_shift_cache["t"] = 0
    with lock, db() as c:
        d = shift_data(c); no = next_no(c, "z_no"); closed = iso()
        if fz: d["fiscal"] = {"mode": mode, **fiscal_summary(fz)}
        zid = c.execute("INSERT INTO z_reports(no,opened,closed,user_name,approver,data_json) VALUES(?,?,?,?,?,?)",
                        (no, d["shift_start"], closed, me(request)["name"], approver, json.dumps(d, ensure_ascii=False))).lastrowid
        for t in ("sales", "returns", "debt_entries", "cash_moves"):
            c.execute(f"UPDATE {t} SET z_id=? WHERE z_id IS NULL", (zid,))
        set_meta(c, "shift_start", closed)
        audit(c, me(request), "Z-Hesabat vuruldu", f"Z-{no:04d} · xalis {az(d['net'])} · nağd kassada {az(d['cash_expected'])} · {d['count']} çek"
              + (f" · aparat Z №{d['fiscal']['report_no']} ({mode})" if fz else ""), approver)
    return {"no": f"Z-{no:04d}", "opened": d["shift_start"], "closed": closed, "user_name": me(request)["name"], "approver": approver, "data": d}

def fiscal_summary(r):
    """Aparatın X/Z cavabından qısa xülasə."""
    cur = (r.get("currencies") or [{}])[0]
    g = lambda k: round2(cur.get(k) or 0)
    return {"report_no": r.get("reportNumber"), "opened_utc": r.get("shiftOpenAtUtc"), "created_utc": r.get("createdAtUtc"),
            "first_doc": r.get("firstDocNumber"), "last_doc": r.get("lastDocNumber"), "unsent": r.get("docCountToSend"),
            "sale_count": cur.get("saleCount", 0), "sale_sum": g("saleSum"), "sale_cash": g("saleCashSum"), "sale_card": g("saleCashlessSum"),
            "sale_credit": g("saleCreditSum"), "refund_count": cur.get("moneyBackCount", 0), "refund_sum": g("moneyBackSum"),
            "void_count": cur.get("rollbackCount", 0), "void_sum": g("rollbackSum"),
            "deposit_sum": g("depositSum"), "withdraw_sum": g("withdrawSum"),
            "creditpay_count": cur.get("creditpayCount", 0), "creditpay_sum": g("creditpaySum")}

# ---------------- kassa aparatı: status / ayarlar / X / mədaxil-məxaric / surət ----------------
@app.get("/api/fiscal/status")
def fiscal_status(force: int = 0):
    now_t = time.time()
    if not force and now_t - _fiscal_shift_cache["t"] < 12 and "data" in _fiscal_shift_cache:
        return _fiscal_shift_cache["data"]
    with db() as c: s = fiscal_settings(c)
    out = {"mode": s["mode"], "vat": s["vat"], "connected": False, "shift_open": None, "shift_open_time": None, "error": ""}
    try:
        mode, cli = fiscal_client()
        if cli:
            sh = cli.shift(); out.update(connected=True, shift_open=sh.get("shift_open"), shift_open_time=sh.get("shift_open_time"))
            if force:
                dv = cli.device()
                out["device"] = {k: dv.get(k) for k in ("object_name", "company_name", "cashregister_model", "cashregister_factory_number",
                                                         "last_doc_number", "state", "firmware_version", "not_after")}
    except EK.FiscalError as e: out["error"] = fiscal_fail(e).detail["message"]
    except HTTPException as e: out["error"] = e.detail["message"] if isinstance(e.detail, dict) else str(e.detail)
    _fiscal_shift_cache.update(t=now_t, data=out)
    return out

@app.get("/api/fiscal/settings")
def fiscal_get_settings(request: Request):
    need_admin(request)
    with db() as c: s = fiscal_settings(c)
    env = _env_ekassam()
    return {"mode": s["mode"], "vat": s["vat"], "host": s["host"] or env["EKASSAM_HOST"], "key_set": bool(s["key"] or env["EKASSAM_KEY"]),
            "key_source": "ayar" if s["key"] else ("mühit (.env)" if env["EKASSAM_KEY"] else ""), "bank": s["bank"], "auto_open": s["auto_open"]}

@app.put("/api/fiscal/settings")
def fiscal_put_settings(request: Request, payload: dict = Body(...)):
    need_admin(request)
    with db() as c: old = fiscal_settings(c)
    ch = {}
    if "mode" in payload:
        if payload["mode"] not in ("off", "test", "live"): raise HTTPException(400, "Rejim yanlışdır")
        ch["fiscal_mode"] = payload["mode"]
    if "vat" in payload:
        v = num(payload["vat"], "ƏDV faizi")
        if v not in (0, 2, 8, 18): raise HTTPException(400, "ƏDV faizi yalnız 0, 2, 8 və ya 18 ola bilər")
        ch["fiscal_vat"] = f"{v:g}"
    if "host" in payload: ch["fiscal_host"] = text(payload["host"], "IP ünvanı", 80)
    if payload.get("key"): ch["fiscal_key"] = str(payload["key"]).strip()[:128]
    if "bank" in payload: ch["fiscal_bank"] = "1" if payload["bank"] else "0"
    if "auto_open" in payload: ch["fiscal_auto_open"] = "1" if payload["auto_open"] else "0"
    if not ch: return fiscal_get_settings(request)
    approver = approve(request, payload.get("approve_pin"), "Kassa aparatı ayarları")
    with db() as c:
        for k, v in ch.items(): set_meta(c, k, v)
        desc = ", ".join(f"{k.replace('fiscal_', '')}: {'••••' if k == 'fiscal_key' else v}" for k, v in ch.items())
        audit(c, me(request), "Kassa aparatı ayarları dəyişdi", desc + f" (əvvəl rejim: {old['mode']})", approver)
    _fiscal_shift_cache["t"] = 0
    return fiscal_get_settings(request)

@app.get("/api/fiscal/x-report")
def fiscal_x(request: Request):
    mode, cli = fiscal_client()
    if not cli: raise HTTPException(409, "Kassa aparatı söndürülüb")
    try: r = cli.x_report()
    except EK.FiscalError as e:
        if e.code == "SHIFT_NOT_OPEN": return {"mode": mode, "shift_open": False}
        raise fiscal_fail(e)
    return {"mode": mode, "shift_open": True, **fiscal_summary(r)}

@app.post("/api/fiscal/shift/open")
def fiscal_open(request: Request):
    mode, cli = fiscal_client()
    if not cli: raise HTTPException(409, "Kassa aparatı söndürülüb")
    try: cli.open_shift()
    except EK.FiscalError as e:
        if e.code != "SHIFT_ALREADY_OPEN": raise fiscal_fail(e)
        return {"ok": True, "already": True}
    with db() as c: audit(c, me(request), "Aparatda növbə açıldı", f"əl ilə ({mode})")
    _fiscal_shift_cache["t"] = 0
    return {"ok": True}

@app.post("/api/fiscal/cash")
def fiscal_cash(request: Request, payload: dict = Body(...)):
    kind = payload.get("kind")
    if kind not in ("deposit", "withdraw"): raise HTTPException(400, "Əməliyyat növü yanlışdır")
    amount = round2(num(payload.get("amount"), "Məbləğ"))
    if amount <= 0: raise HTTPException(400, "Məbləğ müsbət olmalıdır")
    note = text(payload.get("note"), "Qeyd", 120)
    label = "Kassaya mədaxil" if kind == "deposit" else "Kassadan məxaric"
    if kind == "withdraw":
        with db() as c: d = shift_data(c)
        if amount > d["cash_expected"] + 1e-9: raise HTTPException(400, f"Kassada {az(d['cash_expected'])} var — {az(amount)} çıxarmaq olmaz")
    approver = approve(request, payload.get("approve_pin"), label)
    user = me(request); fis = {}
    mode, cli = fiscal_client()
    if cli:
        fis = fiscal_call(cli, (lambda: cli.deposit(amount, user["name"])) if kind == "deposit" else (lambda: cli.withdraw(amount, user["name"])), user)
    with db() as c:
        c.execute("INSERT INTO cash_moves(ts,kind,amount,note,user_name,approver,fiscal_id,fiscal_no) VALUES(?,?,?,?,?,?,?,?)",
                  (iso(), kind, amount, note, user["name"], approver, fis.get("document_id"), fis.get("document_number")))
        audit(c, user, label, f"{az(amount)}" + (f" · {note}" if note else "") + (f" · aparat №{fis.get('document_number')}" if fis else ""), approver)
    return {"ok": True, "fiscal_no": fis.get("document_number")}

@app.post("/api/fiscal/copy/{sid}")
def fiscal_copy(sid: int, request: Request):
    with db() as c:
        s = c.execute("SELECT * FROM sales WHERE id=?", (sid,)).fetchone()
        if not s: raise HTTPException(404, "Çek tapılmadı")
        mode, cli = fiscal_client(c)
    if not s["fiscal_id"]: raise HTTPException(409, "Bu çek kassa aparatından keçməyib")
    if not cli or s["fiscal_mode"] != mode: raise HTTPException(409, f"Bu çek '{s['fiscal_mode']}' rejimində vurulub — indiki rejimdə çap olunmur")
    try: r = cli.copy(s["fiscal_id"])
    except EK.FiscalError as e: raise fiscal_fail(e)
    with db() as c: audit(c, me(request), "Çekin surəti çap edildi", f"#{s['no']:06d} · aparat №{s['fiscal_no']}")
    return {"ok": True, "printed": r.get("printed"), "short": r.get("shortFiscalId")}

@app.get("/api/reports/z")
def list_z(limit: int = 30):
    with db() as c:
        return [{"no": f"Z-{r['no']:04d}", "opened": r["opened"], "closed": r["closed"], "user_name": r["user_name"],
                 "approver": r["approver"], "data": json.loads(r["data_json"])}
                for r in c.execute("SELECT * FROM z_reports ORDER BY id DESC LIMIT ?", (min(limit, 365),))]

# ---------------- parked ----------------
@app.get("/api/parked")
def list_parked():
    with db() as c:
        rows = c.execute("""SELECT p.*, cu.name AS customer_name FROM parked p LEFT JOIN customers cu ON cu.id=p.customer_id
                            ORDER BY p.id DESC""").fetchall()
        return [dict(r, items=json.loads(r["items_json"])) for r in rows]

@app.post("/api/parked")
def park_cart(payload: dict = Body(...)):
    items = payload.get("items") or []
    if not items: raise HTTPException(400, "Səbət boşdur")
    with db() as c:
        subtotal, _, lines = _compute_cart(c, items)
        for ln in lines: ln.pop("stock", None); ln.pop("active", None)
        no = next_no(c, "park_no")
        pid = c.execute("INSERT INTO parked(no,ts,customer_id,items_json,subtotal) VALUES(?,?,?,?,?)",
                        (f"H-{no:03d}", iso(), payload.get("customer_id"), json.dumps(lines, ensure_ascii=False), subtotal)).lastrowid
        return {"id": pid, "no": f"H-{no:03d}"}

@app.delete("/api/parked/{pid}")
def unpark(pid: int, request: Request):
    """Gözləyən çeki səbətə qaytarmaq (bərpa). Silmək üçün /discard — admin PIN-i ilə."""
    user = me(request)
    with db() as c:
        if c.execute("DELETE FROM parked WHERE id=?", (pid,)).rowcount:
            audit(c, user, "Gözləyən çek bərpa olundu", f"#{pid}")
    return {"ok": True}

@app.post("/api/parked/{pid}/discard")
def discard_parked(pid: int, request: Request, payload: dict = Body(...)):
    user = me(request)
    approver = approve(request, payload.get("approve_pin"), "Gözləyən çekin silinməsi")
    with db() as c:
        r = c.execute("SELECT * FROM parked WHERE id=?", (pid,)).fetchone()
        if not r: raise HTTPException(404, "Çek tapılmadı")
        c.execute("DELETE FROM parked WHERE id=?", (pid,))
        audit(c, user, "Gözləyən çek silindi", f"#{pid}", approver)
    return {"ok": True}

# ---------------- backup ----------------
def _backup():
    try:
        dst = os.path.join(DATA, "backups", f"kassa_{now().strftime('%Y%m%d')}.db")
        if not os.path.exists(dst):
            with lock, db() as c: c.execute("VACUUM INTO ?", (dst,))
    except Exception as e:
        print("backup xətası:", e)

def _backup_loop():
    while True:
        _backup(); time.sleep(3600)

threading.Thread(target=_backup_loop, daemon=True).start()

# ---------------- mal qəbulu (receiving.py) ----------------
import receiving
receiving.register(app, {"db": db, "lock": lock, "me": me, "approve": approve, "audit": audit, "bump": bump, "iso": iso,
                         "az": az, "round2": round2, "text": text, "cat_colors": cat_colors, "next_no": next_no,
                         "need_admin": need_admin, "save_image": save_image})

app.mount("/", StaticFiles(directory=os.path.join(HERE, "app"), html=True), name="app")

if __name__ == "__main__":
    print(f"QM Kassa Pro: http://localhost:{PORT}")
    uvicorn.run(app, host=HOST, port=PORT)
