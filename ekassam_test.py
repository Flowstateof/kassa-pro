"""eKassam (Sunmi P2 SE) terminalı ilə ilk bağlantı testi.

İstifadə (evdə, terminal eyni Wi-Fi şəbəkəsində olanda):
  python tools/kassa_pro/ekassam_test.py health          -> terminalın əlçatanlığı
  python tools/kassa_pro/ekassam_test.py shift           -> cari növbənin vəziyyəti
  python tools/kassa_pro/ekassam_test.py openshift       -> növbə açıq deyilsə, aç
  python tools/kassa_pro/ekassam_test.py sale            -> 1 manatlıq sınaq satışı göndər (çek çap olunur)

Lazımdır (mühit dəyişənləri, .env-ə əlavə et):
  EKASSAM_HOST = terminalın yerli IP-si + HTTP Port (terminalda Operations > Settings > About-da görünür), məs. http://172.16.80.134:9876/api/v1
  EKASSAM_KEY  = terminalda Operations > Settings > Security bölməsində sənin özünün qoyduğun gizli açar ("Key-in")
"""
import os, sys, json, hashlib, secrets, urllib.request, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def env():
    out = dict(os.environ)
    p = os.path.join(ROOT, ".env")
    if os.path.exists(p):
        with open(p, encoding="utf-8-sig", errors="replace") as f:
            for line in f:
                if "=" in line and not line.lstrip().startswith("#"):
                    k, v = line.split("=", 1)
                    out.setdefault(k.strip(), v.strip())
    return out


E = env()
HOST = E.get("EKASSAM_HOST", "").rstrip("/")
KEY = E.get("EKASSAM_KEY", "")


def sign():
    ts = datetime.datetime.now().strftime("%Y%m%d%H%M%S")  # terminal checks Baku local time, not UTC
    nonce = secrets.token_hex(5)
    sig = hashlib.sha256((hashlib.sha256(ts.encode()).hexdigest() + ":" + nonce + ":" + KEY).encode()).hexdigest()
    return {"X-Auth-Timestamp": ts, "X-Auth-Nonce": nonce, "X-Auth-Signature": sig}


def call(method, path, body=None):
    url = HOST + path
    print("->", method, url)
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={**sign(), "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        print("HTTP", e.code, "body:", e.read().decode("utf-8", "replace"))
        raise


if __name__ == "__main__":
    if not HOST or not KEY:
        missing = [n for n, v in (("EKASSAM_HOST", HOST), ("EKASSAM_KEY", KEY)) if not v]
        print("Tapılmadı:", ", ".join(missing))
        p = os.path.join(ROOT, ".env")
        if os.path.exists(p):
            with open(p, encoding="utf-8-sig", errors="replace") as f:
                names = [ln.split("=", 1)[0].strip() for ln in f if "=" in ln and not ln.lstrip().startswith("#")]
            print(".env-də tapılan dəyişən adları (dəyərlər göstərilmir):", names)
        else:
            print(".env faylı tapılmadı:", p)
        sys.exit(1)
    cmd = sys.argv[1] if len(sys.argv) > 1 else "health"
    if cmd == "clockprobe":
        base = datetime.datetime.now(datetime.timezone.utc)
        for om in (0, -1, 1, -5, 5, -60, 60, -240, 240, -480, 480):
            ts = (base + datetime.timedelta(minutes=om)).strftime("%Y%m%d%H%M%S")
            nonce = secrets.token_hex(5)
            sig = hashlib.sha256((hashlib.sha256(ts.encode()).hexdigest() + ":" + nonce + ":" + KEY).encode()).hexdigest()
            req = urllib.request.Request(HOST + "/health", method="GET", headers={"X-Auth-Timestamp": ts, "X-Auth-Nonce": nonce, "X-Auth-Signature": sig})
            try:
                with urllib.request.urlopen(req, timeout=8) as r:
                    print(f"{om:+5d} dəq -> OK {r.status}")
            except urllib.error.HTTPError as e:
                print(f"{om:+5d} dəq -> {e.code} {json.loads(e.read()).get('code')}")
    elif cmd == "health":
        with urllib.request.urlopen(HOST.rsplit("/api/", 1)[0] + "/health", timeout=10) as r:
            print(r.read().decode("utf-8"))
    elif cmd == "device":
        print(call("GET", "/device"))
    elif cmd == "lastdoc":
        print(json.dumps(call("GET", "/documents/last"), ensure_ascii=False, indent=1))
    elif cmd == "shift":
        print(call("GET", "/shift"))
    elif cmd == "openshift":
        print(call("POST", "/shift/open", {"cashier": {"name": "Test Kassir"}}))
    elif cmd == "sale":
        body = {
            "items": [{"name": "Test məhsul", "quantity": 1, "price": 100, "sum": 100, "vatPercent": 0}],
            "payments": {"cash": 100},
            "cashier": {"name": "Test Kassir"},
        }
        print(call("POST", "/sales", body))
    else:
        print("Naməlum əmr:", cmd)
