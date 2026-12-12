"""eKassam v1 API müştərisi (Kassa Pro üçün).

Sənəd: docs/ekassam_openapi_v1_az.yaml. Hər sorğu imzalanır:
  X-Auth-Signature = SHA256(SHA256(ts) + ":" + nonce + ":" + key)
ts terminalın YERLİ saatı ilə (Bakı) yoxlanılır — UTC göndərmək AUTH_TIMESTAMP_EXPIRED verir.

Yazma sorğularına X-Request-Id (UUID) qoşulur. Cavab itərsə (şəbəkə qırılması),
GET /operations/{id} ilə sənədin yaranıb-yaranmadığı yoxlanılır — ikiqat çek vurulmur.
"""
import json, hashlib, secrets, uuid, re, datetime, urllib.request, urllib.error

TEST_BASE = "http://94.20.99.23:19876/api/v1"   # firmanın rəsmi "Canlı Test Mühiti"
TEST_KEY = "key_for_test"                       # sənəddəki açıq test açarı

ALLOWED_NAME = re.compile(r"[^\t\n\r\"'#$%&@()\[\]{}|+\-*/<=>.,:;?!^_~«»§©®°±×÷№ 0-9A-Za-zÇƏĞIİÖŞÜçəğıöşüҒӘЈҜӨҮҺҸғәјҝөүһҹЎўА-Яа-яЁё]")

class FiscalError(Exception):
    def __init__(self, code, message, data=None, status=None):
        super().__init__(message); self.code, self.message, self.data, self.status = code, message, data, status

def r2(x): return round(float(x) + 1e-9, 2)
def r3(x): return round(float(x) + 1e-9, 3)

UNIT_QTY_TYPE = {"ədəd": 0, "kq": 1, "kg": 1, "qr": 1, "l": 2, "litr": 2, "m": 3, "metr": 3}

def item_code(barcode, product_id):
    b = (barcode or "").strip()
    if b.isdigit() and len(b) == 13: return 2, b
    if b.isdigit() and len(b) == 8: return 1, b
    if b: return 0, b[:32]
    return 0, f"P{product_id or 0}"

def clean_name(name):
    s = ALLOWED_NAME.sub(" ", str(name or "")).strip()
    return re.sub(r"\s+", " ", s)[:120] or "Mal"

class EKassam:
    def __init__(self, base, key, vat_percent=18.0, use_bank=True, timeout=25, bank_timeout=150):
        self.base, self.key = base.rstrip("/"), key
        self.vat = float(vat_percent); self.use_bank = use_bank
        self.timeout, self.bank_timeout = timeout, bank_timeout

    # ---------- transport ----------
    def _headers(self):
        ts = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
        nonce = secrets.token_hex(6)
        sig = hashlib.sha256((hashlib.sha256(ts.encode()).hexdigest() + ":" + nonce + ":" + self.key).encode()).hexdigest()
        return {"X-Auth-Timestamp": ts, "X-Auth-Nonce": nonce, "X-Auth-Signature": sig}

    def _raw(self, method, path, body=None, extra=None, timeout=None, base=None):
        h = {**self._headers(), "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8"); h["Content-Type"] = "application/json; charset=UTF-8"
        h.update(extra or {})
        req = urllib.request.Request((base or self.base) + path, data=data, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                return r.status, json.loads(r.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            try: env = json.loads(e.read().decode("utf-8") or "{}")
            except Exception: env = {"ok": False, "code": f"HTTP_{e.code}", "message": f"Terminal HTTP {e.code} qaytardı"}
            return e.code, env

    def _check(self, status, env):
        if env.get("ok"): return env.get("data") or {}
        raise FiscalError(env.get("code") or f"HTTP_{status}", env.get("message") or "Terminal xətası", env.get("data"), status)

    def get(self, path):
        try: return self._check(*self._raw("GET", path))
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise FiscalError("NETWORK", f"Kassa aparatına qoşulmaq olmur ({e.__class__.__name__}). Terminal yanılıdırmı, 'Əməliyyatlar' ekranı açıqdırmı?")

    def write(self, path, body, bank=False, print_receipt=True, note=None):
        """Fiskal sənəd yaradan sorğu — idempotent (X-Request-Id)."""
        rid = str(uuid.uuid4())
        extra = {"X-Request-Id": rid}
        if bank is not None and path in ("/sales", "/prepayments", "/credit-payments", "/voids", "/refunds"):
            extra["X-Use-Terminal-Bank"] = "true" if (bank and self.use_bank) else "false"
        if not print_receipt: extra["X-Auto-Print"] = "false"
        if note: extra["X-Receipt-Note"] = str(note)[:255]
        tmo = self.bank_timeout if bank else max(self.timeout, 40)
        for attempt in range(2):
            try:
                st, env = self._raw("POST", path, body, extra, tmo)
                data = self._check(st, env); data["_request_id"] = rid
                return data
            except (urllib.error.URLError, TimeoutError, OSError):
                # cavab itdi — sənəd yaranıbmı?
                try:
                    st, env = self._raw("GET", f"/operations/{rid}")
                    if st == 200 and env.get("ok"): d = env.get("data") or {}; d["_request_id"] = rid; return d
                    if st != 404: break
                except (urllib.error.URLError, TimeoutError, OSError):
                    break
        raise FiscalError("NETWORK", "Kassa aparatından cavab alınmadı. Çekin vurulub-vurulmadığını terminalda yoxlayın (Son sorğular).",
                          {"request_id": rid})

    # ---------- read ----------
    def health(self):
        base = self.base.rsplit("/v1", 1)[0]
        try:
            st, env = self._raw("GET", "/health", base=base)
            return env.get("ok", False)
        except Exception: return False
    def device(self): return self.get("/device")
    def shift(self): return self.get("/shift")
    def x_report(self): return self.get("/shift/x-report")
    def control_tape(self): return self.get("/shift/control-tape")
    def last_doc(self): return self.get("/documents/last")
    def exists(self, fid): return self.get(f"/documents/{fid}/exists")
    def operation(self, rid): return self.get(f"/operations/{rid}")

    # ---------- shift ----------
    def open_shift(self): return self.write("/shift/open", {}, bank=None)
    def close_shift(self): return self.write("/shift/close", {}, bank=None, )
    def copy(self, fid):
        try: return self._check(*self._raw("POST", f"/documents/{fid}/copy", {}))
        except (urllib.error.URLError, TimeoutError, OSError):
            raise FiscalError("NETWORK", "Kassa aparatına qoşulmaq olmur")
    def periodic_z(self, frm, to): return self._check(*self._raw("POST", "/reports/periodic-z", {"from": frm, "to": to}))

    # ---------- documents ----------
    def items(self, lines, credit_shares=None):
        out = []
        for i, ln in enumerate(lines):
            ct, code = item_code(ln.get("barcode"), ln.get("product_id"))
            qty = r3(ln["qty"]); price = r2(ln["price"])
            it = {"itemName": clean_name(ln["name"]), "itemCodeType": ct, "itemCode": code,
                  "itemQuantityType": UNIT_QTY_TYPE.get(str(ln.get("unit") or "").lower(), 0),
                  "itemQuantity": qty, "itemPrice": price, "itemSum": r2(ln.get("line_total", qty * price)),
                  "itemVatPercent": self.vat}
            if credit_shares is not None: it["itemCreditpaySum"] = r2(credit_shares[i])
            out.append(it)
        # eyni itemCode iki dəfə ola bilməz — birləşdirmək əvəzinə koda sıra əlavə edirik
        seen = {}
        for it in out:
            k = it["itemCode"]
            if k in seen:
                seen[k] += 1; it["itemCodeType"] = 0; it["itemCode"] = f"{k[:28]}-{seen[k]}"
            else: seen[k] = 0
        return out

    def vat_amounts(self, s):
        v = {"vatSum": r2(s)}
        if self.vat: v["vatPercent"] = self.vat
        return [v]

    def _pay(self, total, method, cash_given=None):
        total = r2(total)
        p = {"sum": total, "cashSum": 0.0, "cashlessSum": 0.0, "prepaymentSum": 0.0, "creditSum": 0.0, "bonusSum": 0.0}
        if method == "nağd":
            p["cashSum"] = total
            inc = r2(cash_given) if cash_given and float(cash_given) >= total else total
            p["incomingSum"] = inc; p["changeSum"] = r2(inc - total)
        elif method == "kart":
            p["cashlessSum"] = total
        else: raise ValueError(method)
        return p

    def sale(self, lines, method, cashier, cash_given=None, rrn=None, note=None):
        total = r2(sum(r2(l["line_total"]) for l in lines))
        body = {"cashier": cashier[:64], "currency": "AZN", "items": self.items(lines), **self._pay(total, method, cash_given),
                "vatAmounts": self.vat_amounts(total)}
        if method == "kart" and rrn: body["rrn"] = rrn
        return self.write("/sales", body, bank=(method == "kart" and not rrn), note=note)

    def credit_sale(self, lines, cashier, contract, note=None):
        """Bütün məbləğ nisyəyə: sum=0, creditSum=cəm."""
        total = r2(sum(r2(l["line_total"]) for l in lines))
        body = {"cashier": cashier[:64], "currency": "AZN", "creditContract": contract,
                "items": self.items(lines, credit_shares=[0.0] * len(lines) if len(lines) > 1 else None),
                "sum": 0.0, "cashSum": 0.0, "cashlessSum": 0.0, "prepaymentSum": 0.0, "creditSum": total, "bonusSum": 0.0,
                "vatAmounts": self.vat_amounts(0)}
        return self.write("/sales", body, bank=False, note=note)

    def credit_payment(self, parent, contract, number, residue_after, lines, amount, method, cashier, shares):
        body = {"cashier": cashier[:64], "currency": "AZN", "parentDocument": parent, "creditContract": contract,
                "paymentNumber": int(number), "residue": r2(residue_after),
                "items": self.items(lines, credit_shares=shares), **self._pay(amount, method),
                "vatAmounts": self.vat_amounts(amount)}
        return self.write("/credit-payments", body, bank=(method == "kart"))

    def refund(self, parent, lines, method, cashier, refund_type=0):
        total = r2(sum(r2(l["line_total"]) for l in lines))
        p = {"sum": total, "cashSum": 0.0, "cashlessSum": 0.0, "prepaymentSum": 0.0, "creditSum": 0.0, "bonusSum": 0.0}
        if method == "kart": p["cashlessSum"] = total
        elif method == "nisyə": p["sum"] = 0.0; p["creditSum"] = total
        else: p["cashSum"] = total
        body = {"cashier": cashier[:64], "currency": "AZN", "refundType": refund_type, "parentDocument": parent,
                "items": self.items(lines), **p, "vatAmounts": self.vat_amounts(p["sum"])}
        return self.write("/refunds", body, bank=(method == "kart"))

    def void(self, parent, total, method, cashier):
        p = {"sum": r2(total), "cashSum": 0.0, "cashlessSum": 0.0, "prepaymentSum": 0.0, "creditSum": 0.0, "bonusSum": 0.0}
        p["cashlessSum" if method == "kart" else "cashSum"] = r2(total)
        body = {"cashier": cashier[:64], "currency": "AZN", "parentDocument": parent, **p, "vatAmounts": self.vat_amounts(total)}
        return self.write("/voids", body, bank=(method == "kart"))

    def deposit(self, amount, cashier):
        return self.write("/cash/deposits", {"cashier": cashier[:64], "currency": "AZN", "sum": r2(amount)}, bank=None)
    def withdraw(self, amount, cashier):
        return self.write("/cash/withdrawals", {"cashier": cashier[:64], "currency": "AZN", "sum": r2(amount)}, bank=None)
