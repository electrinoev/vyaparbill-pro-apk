# -*- coding: utf-8 -*-
"""
VyaparBill Pro  -  Offline billing app (Kivy + SQLite + fpdf)
Single file app.  Run on PC/Pydroid:  python main.py
Key generator (seller side):          python main.py genkey 5
"""
import os, gc, sys, re, csv, json, hmac, shutil, sqlite3, hashlib, calendar, webbrowser
from datetime import date, datetime, timedelta
from urllib.parse import quote

# =====================================================================
#  SETTINGS  (build karne se pehle ye 3 cheezein badal lena)
# =====================================================================
APP_NAME = "VyaparBill Pro"
SELLER_WHATSAPP = "918941875809"     # <-- apna WhatsApp number (country code ke saath, bina +)
PRO_PRICE_TEXT = "Rs 999 (6 mahine)"  # <-- apna price
LICENSE_MONTHS = 6                   # key kitne mahine chalegi (activate karne ke din se)
RENEW_WINDOW_DAYS = 30               # expiry se itne din pehle renew allowed
VERIFY_URL = ""                      # optional: apna server URL (neeche online_verify dekho). Khali = offline
SECRET = b"CHANGE-THIS-SECRET-BEFORE-BUILD-2026"   # <-- apna lamba secret; keys isi se bante hain
FREE_BILL_LIMIT = 15                 # free version me max bills (0 = unlimited)

# =====================================================================
#  LICENSE (HMAC based)   key format: VPRO-XXXX-XXXX-XXXX
# =====================================================================
ALPH = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _sig(body):
    h = hmac.new(SECRET, body.encode(), hashlib.sha256).digest()
    return "".join(ALPH[b % 32] for b in h[:4])


def make_key(seed):
    h = hashlib.sha256(("seed:" + str(seed)).encode() + SECRET).digest()
    g = "".join(ALPH[b % 32] for b in h[:8])
    g1, g2 = g[:4], g[4:]
    return "VPRO-%s-%s-%s" % (g1, g2, _sig("VPRO" + g1 + g2))


ALLOW_TEST_KEYS = False     # sirf testing me True karo; bechne wali build me False hi rakho
TEST_KEYS = ["VPRO-TEST-7777-AAAA", "VPRO-TEST-8888-BBBB"]   # testing ke liye 2 keys


def norm_key(key):
    """Space / dash / chhota-bada akshar sab theek kar deta hai."""
    k = re.sub(r"[^A-Z0-9]", "", str(key).upper())
    if len(k) == 16 and k.startswith("VPRO"):
        return "VPRO-%s-%s-%s" % (k[4:8], k[8:12], k[12:16])
    return k


def check_key(key):
    k = norm_key(key)
    if ALLOW_TEST_KEYS and k in TEST_KEYS:
        return True
    p = k.split("-")
    if len(p) != 4 or p[0] != "VPRO" or any(len(x) != 4 for x in p):
        return False
    if any(c not in ALPH for c in "".join(p[1:])):
        return False
    return hmac.compare_digest(_sig("VPRO" + p[1] + p[2]), p[3])


def online_verify(key):
    """Optional online check. VERIFY_URL khali ho to hamesha True (offline).
    URL set ho to  GET VERIFY_URL?key=<KEY>  ka jawab JSON hona chahiye:  {"valid": true}  ya  {"valid": false}
    Internet na ho / server na mile to key ko valid maana jata hai (offline user atke nahi)."""
    if not VERIFY_URL:
        return True
    try:
        from urllib.request import urlopen
        with urlopen(VERIFY_URL + ("&" if "?" in VERIFY_URL else "?") + "key=" + quote(key), timeout=6) as r:
            return bool(json.loads(r.read().decode("utf-8")).get("valid", False))
    except Exception:
        return True


if __name__ == "__main__" and len(sys.argv) > 2 and sys.argv[1] == "checkkey":
    print("VALID" if check_key(sys.argv[2]) else "INVALID", "->", norm_key(sys.argv[2]))
    sys.exit(0)

if __name__ == "__main__" and len(sys.argv) > 1 and sys.argv[1] == "genkey":
    if SECRET.startswith(b"CHANGE-THIS"):
        print("WARNING: SECRET abhi default hai - pehle badlo, warna koi bhi key bana lega!")
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 5
    import time
    for i in range(n):
        print(make_key("%s-%s" % (time.time(), i)))
    sys.exit(0)

# =====================================================================
#  PURE LOGIC  (numbers, DB, billing, reports, PDF)
# =====================================================================
STATES = ["Andhra Pradesh", "Arunachal Pradesh", "Assam", "Bihar", "Chhattisgarh", "Goa", "Gujarat", "Haryana",
          "Himachal Pradesh", "Jharkhand", "Karnataka", "Kerala", "Madhya Pradesh", "Maharashtra", "Manipur",
          "Meghalaya", "Mizoram", "Nagaland", "Odisha", "Punjab", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana",
          "Tripura", "Uttar Pradesh", "Uttarakhand", "West Bengal", "Delhi", "Jammu & Kashmir", "Ladakh",
          "Chandigarh", "Puducherry", "Andaman & Nicobar", "Dadra & Nagar Haveli and Daman & Diu", "Lakshadweep"]
KINDS = ["Cash Memo", "GST Invoice", "Estimate", "Challan"]
KIND_LABEL = {"Cash Memo": "Cash Memo / Non-GST Bill", "GST Invoice": "GST Tax Invoice",
              "Estimate": "Estimate / Quotation", "Challan": "Delivery Challan"}
PAY_MODES = ["Cash", "UPI", "Card", "Bank", "Credit / Udhaar"]
GST_OPTS = ["GST 0%", "GST 5%", "GST 12%", "GST 18%", "GST 28%"]
WAR_OPTS = ["No Warranty", "3 Months", "6 Months", "12 Months", "18 Months", "24 Months", "36 Months"]
UNITS = ["Pcs", "Kg", "Gm", "Ltr", "Mtr", "Box", "Set", "Pair", "Dozen", "Nos"]
SALE_KINDS = "('GST Invoice','Cash Memo')"


def num(s, default=0.0):
    try:
        return float(str(s).strip().replace(",", ""))
    except Exception:
        return default


def pnum(s):
    m = re.search(r"[\d.]+", str(s))
    return float(m.group()) if m else 0.0


def fmt(v):
    try:
        v = float(v)
        return str(int(v)) if v == int(v) else ("%.4f" % v).rstrip("0").rstrip(".")
    except Exception:
        return str(v or "")


def gst_text(v):
    return "GST %s%%" % fmt(v)


def war_text(m):
    return "No Warranty" if not m else "%d Months" % int(m)


def add_months(d, m):
    y = d.year + (d.month - 1 + m) // 12
    mo = (d.month - 1 + m) % 12 + 1
    return date(y, mo, min(d.day, calendar.monthrange(y, mo)[1]))


def inr_words(n):
    n = int(round(n))
    if n == 0:
        return "Zero Rupees Only"
    ones = ("Zero One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve Thirteen Fourteen Fifteen "
            "Sixteen Seventeen Eighteen Nineteen").split()
    tens = ["", ""] + "Twenty Thirty Forty Fifty Sixty Seventy Eighty Ninety".split()

    def two(x):
        return ones[x] if x < 20 else tens[x // 10] + (" " + ones[x % 10] if x % 10 else "")

    def three(x):
        s = ""
        if x >= 100:
            s = ones[x // 100] + " Hundred"
            x %= 100
        if x:
            s += (" " if s else "") + two(x)
        return s

    parts = []
    for div, name in ((10 ** 7, "Crore"), (10 ** 5, "Lakh"), (1000, "Thousand")):
        q, n = divmod(n, div)
        if q:
            parts.append(three(q) + " " + name)
    if n:
        parts.append(three(n))
    return " ".join(parts) + " Rupees Only"


def calc_lines(lines, taxed, inter, extra=0.0):
    """lines: dicts with qty, rate, disc, gst. Returns (calculated_lines, totals)."""
    out = []
    t = dict(sub=0.0, disc=0.0, taxable=0.0, cgst=0.0, sgst=0.0, igst=0.0)
    for l in lines:
        q, r, d = l["qty"], l["rate"], l["disc"]
        g = l["gst"] if taxed else 0.0
        base = q * r
        taxable = base * (1 - d / 100.0)
        tax = taxable * g / 100.0
        c = dict(l)
        c.update(gst=g, taxable=round(taxable, 2), tax=round(tax, 2), amount=round(taxable + tax, 2))
        out.append(c)
        t["sub"] += base
        t["disc"] += base - taxable
        t["taxable"] += taxable
        if inter:
            t["igst"] += tax
        else:
            t["cgst"] += tax / 2
            t["sgst"] += tax / 2
    for k in t:
        t[k] = round(t[k], 2)
    raw = t["taxable"] + t["cgst"] + t["sgst"] + t["igst"] + extra
    t["extra"] = extra
    t["total"] = float(round(raw))
    t["roundoff"] = round(t["total"] - raw, 2)
    return out, t


SCHEMA = """
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS firms(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, gst_on INT DEFAULT 0,
  gstin TEXT DEFAULT '', state TEXT DEFAULT 'Delhi', prefix TEXT DEFAULT 'INV', phone TEXT DEFAULT '',
  upi TEXT DEFAULT '', address TEXT DEFAULT '', terms TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS parties(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, phone TEXT DEFAULT '',
  gstin TEXT DEFAULT '', address TEXT DEFAULT '', state TEXT DEFAULT '', kind TEXT DEFAULT 'Customer');
CREATE TABLE IF NOT EXISTS ledger(id INTEGER PRIMARY KEY AUTOINCREMENT, party_id INT, d TEXT, kind TEXT,
  amount REAL, note TEXT DEFAULT '', bill_id INT);
CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, hsn TEXT DEFAULT '',
  unit TEXT DEFAULT 'Pcs', buy REAL DEFAULT 0, sale REAL DEFAULT 0, gst REAL DEFAULT 0, warranty INT DEFAULT 0,
  stock REAL DEFAULT 0, low REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS bills(id INTEGER PRIMARY KEY AUTOINCREMENT, firm_id INT, kind TEXT, seq INT, no TEXT,
  d TEXT, cname TEXT, cphone TEXT, cgstin TEXT, caddr TEXT, cstate TEXT, party_id INT, sub REAL, taxable REAL,
  cgst REAL, sgst REAL, igst REAL, extra REAL, roundoff REAL, total REAL, mode TEXT, paid REAL, due REAL,
  firm_json TEXT, refund REAL DEFAULT 0);
CREATE TABLE IF NOT EXISTS bill_items(id INTEGER PRIMARY KEY AUTOINCREMENT, bill_id INT, item_id INT, name TEXT,
  hsn TEXT, qty REAL, unit TEXT, rate REAL, disc REAL, gst REAL, warranty INT, serial TEXT, taxable REAL,
  tax REAL, amount REAL);
CREATE TABLE IF NOT EXISTS expenses(id INTEGER PRIMARY KEY AUTOINCREMENT, d TEXT, title TEXT, amount REAL,
  note TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY AUTOINCREMENT, bill_id INT, d TEXT, amount REAL,
  mode TEXT DEFAULT 'Cash', note TEXT DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_bills_firm ON bills(firm_id, d);
CREATE INDEX IF NOT EXISTS ix_items_bill ON bill_items(bill_id);
CREATE INDEX IF NOT EXISTS ix_pay_bill ON payments(bill_id);
CREATE INDEX IF NOT EXISTS ix_ledger_party ON ledger(party_id);
"""


class DB:
    def __init__(self, path):
        self.c = sqlite3.connect(path)
        self.c.row_factory = sqlite3.Row
        self.c.execute("PRAGMA synchronous=NORMAL")
        self.c.execute("PRAGMA cache_size=-2000")
        self.c.execute("PRAGMA temp_store=FILE")
        self.c.executescript(SCHEMA)
        try:
            self.c.execute("ALTER TABLE bills ADD COLUMN refund REAL DEFAULT 0")
        except Exception:
            pass
        # purane bills ka paid amount payment record me daalo (ek baar)
        self.c.execute("INSERT INTO payments(bill_id,d,amount,mode,note) SELECT id,d,paid,'Cash','Bill ke waqt' "
                       "FROM bills WHERE paid>0 AND id NOT IN (SELECT bill_id FROM payments)")
        self.c.commit()
        if not self.val("SELECT COUNT(*) FROM firms"):
            self.x("INSERT INTO firms(name,gst_on,state,prefix,terms) VALUES(?,?,?,?,?)",
                   ("My Shop", 0, "Delhi", "INV", "Thank you! Visit again."))

    def q(self, sql, a=()):
        return [dict(r) for r in self.c.execute(sql, a).fetchall()]

    def row(self, sql, a=()):
        r = self.q(sql, a)
        return r[0] if r else None

    def val(self, sql, a=()):
        r = self.c.execute(sql, a).fetchone()
        return r[0] if r else None

    def x(self, sql, a=()):
        cur = self.c.execute(sql, a)
        self.c.commit()
        return cur.lastrowid

    def get(self, k, d=""):
        v = self.val("SELECT v FROM kv WHERE k=?", (k,))
        return d if v is None else v

    def set(self, k, v):
        self.x("INSERT OR REPLACE INTO kv(k,v) VALUES(?,?)", (k, str(v)))


def create_bill(db, firm, kind, cust, lines, extra, mode, paid_txt, party_id, pro, refund_mode="return", bdate=None):
    """Saves bill, items, stock and khata. Returns (bill_id, bill_no)."""
    taxed = bool(firm["gst_on"]) and kind in ("GST Invoice", "Estimate")
    inter = bool(cust.get("state")) and cust.get("state") != firm.get("state")
    cl, t = calc_lines(lines, taxed, inter, extra)
    total = t["total"]
    if str(paid_txt).strip() == "":
        received = 0.0 if mode.startswith("Credit") else total
    else:
        received = max(0.0, num(paid_txt))
    paid = min(received, total)
    refund = round(max(0.0, received - total), 2)
    due = round(total - paid, 2)
    if kind in ("Estimate", "Challan"):
        paid, due, refund = 0.0, 0.0, 0.0
    advance = 0.0
    if refund > 0 and refund_mode == "advance" and pro and cust.get("name"):
        advance, refund = refund, 0.0
    prefix = {"GST Invoice": firm.get("prefix") or "INV", "Cash Memo": "CM", "Estimate": "EST", "Challan": "DC"}[kind]
    seq = (db.val("SELECT COALESCE(MAX(seq),0) FROM bills WHERE firm_id=? AND kind=?", (firm["id"], kind)) or 0) + 1
    no = "%s-%04d" % (prefix, seq)
    today = bdate or date.today().isoformat()
    if pro and kind in ("GST Invoice", "Cash Memo") and cust.get("name") and not party_id and (due > 0 or advance > 0):
        ex = db.row("SELECT id FROM parties WHERE name=? AND phone=?", (cust["name"], cust.get("phone", "")))
        party_id = ex["id"] if ex else db.x(
            "INSERT INTO parties(name,phone,gstin,address,state,kind) VALUES(?,?,?,?,?,'Customer')",
            (cust["name"], cust.get("phone", ""), cust.get("gstin", ""), cust.get("addr", ""), cust.get("state", "")))
    cur = db.c.execute(
        "INSERT INTO bills(firm_id,kind,seq,no,d,cname,cphone,cgstin,caddr,cstate,party_id,sub,taxable,cgst,sgst,"
        "igst,extra,roundoff,total,mode,paid,due,firm_json,refund) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (firm["id"], kind, seq, no, today, cust.get("name", ""), cust.get("phone", ""), cust.get("gstin", ""),
         cust.get("addr", ""), cust.get("state", ""), party_id, t["sub"], t["taxable"], t["cgst"], t["sgst"],
         t["igst"], extra, t["roundoff"], total, mode, paid, due, json.dumps(firm), refund))
    bid = cur.lastrowid
    for l in cl:
        db.c.execute(
            "INSERT INTO bill_items(bill_id,item_id,name,hsn,qty,unit,rate,disc,gst,warranty,serial,taxable,tax,"
            "amount) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (bid, l.get("item_id"), l["name"], l.get("hsn", ""), l["qty"], l.get("unit", ""), l["rate"], l["disc"],
             l["gst"], l.get("warranty", 0), l.get("serial", ""), l["taxable"], l["tax"], l["amount"]))
        if l.get("item_id") and kind != "Estimate":
            db.c.execute("UPDATE items SET stock=stock-? WHERE id=?", (l["qty"], l["item_id"]))
    if paid > 0:
        db.c.execute("INSERT INTO payments(bill_id,d,amount,mode,note) VALUES(?,?,?,?,?)",
                     (bid, today, paid, "Cash" if mode.startswith("Credit") else mode, "Bill ke waqt"))
    if party_id and kind in ("GST Invoice", "Cash Memo"):
        sync_ledger(db, bid)
    if party_id and advance > 0:
        db.c.execute("INSERT INTO ledger(party_id,d,kind,amount,note,bill_id) VALUES(?,?,?,?,?,NULL)",
                     (party_id, today, "Jama", advance, "Advance - Bill " + no))
    db.c.execute("INSERT OR REPLACE INTO kv(k,v) VALUES(?,?)", ("bills_made", str(bills_made(db) + 1)))
    db.c.commit()
    return bid, no


SALE = ("GST Invoice", "Cash Memo")


def recompute(db, bid):
    """payments se bill ka paid / due / refund dobara nikalo."""
    b = db.row("SELECT * FROM bills WHERE id=?", (bid,))
    if not b or b["kind"] not in SALE:
        return
    net = round(db.val("SELECT COALESCE(SUM(amount),0) FROM payments WHERE bill_id=?", (bid,)) or 0, 2)
    paid = min(net, b["total"])
    due = round(b["total"] - paid, 2)
    refund = round(net - b["total"], 2) if net > b["total"] + 0.005 else (b["refund"] or 0)
    db.c.execute("UPDATE bills SET paid=?, due=?, refund=? WHERE id=?", (paid, due, refund, bid))


def sync_ledger(db, bid):
    """Party khata: Bill (total) + har payment ek Jama entry."""
    b = db.row("SELECT * FROM bills WHERE id=?", (bid,))
    db.c.execute("DELETE FROM ledger WHERE bill_id=?", (bid,))
    if not b or not b["party_id"] or b["kind"] not in SALE:
        return
    db.c.execute("INSERT INTO ledger(party_id,d,kind,amount,note,bill_id) VALUES(?,?,?,?,?,?)",
                 (b["party_id"], b["d"], "Bill", b["total"], "Bill " + b["no"], bid))
    for p in db.q("SELECT * FROM payments WHERE bill_id=? ORDER BY id", (bid,)):
        db.c.execute("INSERT INTO ledger(party_id,d,kind,amount,note,bill_id) VALUES(?,?,?,?,?,?)",
                     (b["party_id"], p["d"], "Jama", p["amount"], "Payment - " + b["no"], bid))


def add_payment(db, bid, amount, mode="Cash", note="", pdate=None):
    """Kisht / jama. Error text return karta hai, sahi ho to None."""
    b = db.row("SELECT * FROM bills WHERE id=?", (bid,))
    if not b or b["kind"] not in SALE:
        return "Is bill par payment nahi li ja sakti."
    amount = round(num(amount), 2)
    if amount <= 0:
        return "Amount 0 se zyada daalo."
    if amount > b["due"] + 0.005:
        return "Baaki sirf Rs %.2f hai. Isse zyada jama nahi ho sakta." % b["due"]
    db.c.execute("INSERT INTO payments(bill_id,d,amount,mode,note) VALUES(?,?,?,?,?)",
                 (bid, pdate or date.today().isoformat(), amount, mode, note))
    recompute(db, bid)
    sync_ledger(db, bid)
    db.c.commit()
    return None


def delete_payment(db, pid):
    p = db.row("SELECT * FROM payments WHERE id=?", (pid,))
    if not p:
        return
    db.c.execute("DELETE FROM payments WHERE id=?", (pid,))
    recompute(db, p["bill_id"])
    sync_ledger(db, p["bill_id"])
    db.c.commit()


def update_bill(db, bid, cust, lines, extra, mode, pro, bdate=None):
    """Bill edit: customer, items, extra badlo. Payments wahi rehte hain, baaki dobara nikalta hai."""
    b = db.row("SELECT * FROM bills WHERE id=?", (bid,))
    firm, kind = json.loads(b["firm_json"]), b["kind"]
    taxed = bool(firm["gst_on"]) and kind in ("GST Invoice", "Estimate")
    inter = bool(cust.get("state")) and cust.get("state") != firm.get("state")
    cl, t = calc_lines(lines, taxed, inter, extra)
    if kind != "Estimate":
        for it in db.q("SELECT item_id,qty FROM bill_items WHERE bill_id=? AND item_id IS NOT NULL", (bid,)):
            db.c.execute("UPDATE items SET stock=stock+? WHERE id=?", (it["qty"], it["item_id"]))
    db.c.execute("DELETE FROM bill_items WHERE bill_id=?", (bid,))
    for l in cl:
        db.c.execute(
            "INSERT INTO bill_items(bill_id,item_id,name,hsn,qty,unit,rate,disc,gst,warranty,serial,taxable,tax,"
            "amount) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (bid, l.get("item_id"), l["name"], l.get("hsn", ""), l["qty"], l.get("unit", ""), l["rate"], l["disc"],
             l["gst"], l.get("warranty", 0), l.get("serial", ""), l["taxable"], l["tax"], l["amount"]))
        if l.get("item_id") and kind != "Estimate":
            db.c.execute("UPDATE items SET stock=stock-? WHERE id=?", (l["qty"], l["item_id"]))
    db.c.execute(
        "UPDATE bills SET cname=?,cphone=?,cgstin=?,caddr=?,cstate=?,sub=?,taxable=?,cgst=?,sgst=?,igst=?,extra=?,"
        "roundoff=?,total=?,mode=?,refund=0 WHERE id=?",
        (cust.get("name", ""), cust.get("phone", ""), cust.get("gstin", ""), cust.get("addr", ""),
         cust.get("state", ""), t["sub"], t["taxable"], t["cgst"], t["sgst"], t["igst"], extra, t["roundoff"],
         t["total"], mode, bid))
    if bdate:
        db.c.execute("UPDATE bills SET d=? WHERE id=?", (bdate, bid))
        db.c.execute("UPDATE payments SET d=? WHERE bill_id=? AND note='Bill ke waqt'", (bdate, bid))
    if kind in ("Estimate", "Challan"):
        db.c.execute("UPDATE bills SET paid=0, due=0 WHERE id=?", (bid,))
    else:
        recompute(db, bid)
    nb = db.row("SELECT * FROM bills WHERE id=?", (bid,))
    if pro and kind in SALE and cust.get("name") and not nb["party_id"] and nb["due"] > 0:
        ex = db.row("SELECT id FROM parties WHERE name=? AND phone=?", (cust["name"], cust.get("phone", "")))
        pid = ex["id"] if ex else db.x(
            "INSERT INTO parties(name,phone,gstin,address,state,kind) VALUES(?,?,?,?,?,'Customer')",
            (cust["name"], cust.get("phone", ""), cust.get("gstin", ""), cust.get("addr", ""), cust.get("state", "")))
        db.c.execute("UPDATE bills SET party_id=? WHERE id=?", (pid, bid))
    sync_ledger(db, bid)
    db.c.commit()


def delete_bill(db, bid):
    b = db.row("SELECT kind FROM bills WHERE id=?", (bid,))
    if b and b["kind"] != "Estimate":
        for it in db.q("SELECT item_id,qty FROM bill_items WHERE bill_id=? AND item_id IS NOT NULL", (bid,)):
            db.c.execute("UPDATE items SET stock=stock+? WHERE id=?", (it["qty"], it["item_id"]))
    db.c.execute("DELETE FROM ledger WHERE bill_id=?", (bid,))
    db.c.execute("DELETE FROM payments WHERE bill_id=?", (bid,))
    db.c.execute("DELETE FROM bill_items WHERE bill_id=?", (bid,))
    db.c.execute("DELETE FROM bills WHERE id=?", (bid,))
    db.c.commit()


def _today_safe(db):
    """Phone ki date peeche karke license badhane se bachata hai."""
    t = date.today()
    try:
        last = date.fromisoformat(db.get("last_run") or "2000-01-01")
    except Exception:
        last = date(2000, 1, 1)
    if last > t:
        t = last
    else:
        db.set("last_run", t.isoformat())
    return t


def license_status(db):
    """returns (active, expiry_date or None, days_left)"""
    k = db.get("key")
    if not k or not check_key(k):
        return False, None, 0
    try:
        exp = date.fromisoformat(db.get("key_exp") or "")
    except Exception:
        return False, None, 0
    left = (exp - _today_safe(db)).days
    return left >= 0, exp, max(left, 0)


def activate_license(db, key):
    """Key lagao. Error text return karta hai, sahi ho to None."""
    k = norm_key(key)
    if not check_key(k):
        return "Ye key sahi nahi hai.\nTumne daali: %s\nFormat: VPRO-XXXX-XXXX-XXXX" % (k or "(khali)")
    used = [x for x in (db.get("used_keys") or "").split(",") if x]
    if k in used and k not in TEST_KEYS:
        return "Ye key pehle use ho chuki hai (har key sirf 6 mahine ke liye ek baar chalti hai).\nNayi key lo."
    if not online_verify(k):
        return "Ye key verify nahi hui (revoke ho chuki hai)."
    active, exp, left = license_status(db)
    base = _today_safe(db)
    if active and exp and exp > base:
        base = exp
    db.set("key", k)
    db.set("key_exp", add_months(base, LICENSE_MONTHS).isoformat())
    if k not in used:
        used.append(k)
    db.set("used_keys", ",".join(used))
    return None


def bills_made(db):
    """Free limit ke liye: bill delete karne se count kam nahi hota."""
    try:
        n = int(db.get("bills_made", 0) or 0)
    except Exception:
        n = 0
    return max(n, db.val("SELECT COUNT(*) FROM bills") or 0)


def period_range(name):
    t = date.today()
    if name == "This Month":
        return t.replace(day=1).isoformat(), t.isoformat()
    if name == "Last Month":
        e = t.replace(day=1) - timedelta(days=1)
        return e.replace(day=1).isoformat(), e.isoformat()
    if name == "This Year":
        return t.replace(month=1, day=1).isoformat(), t.isoformat()
    return "2000-01-01", "2999-12-31"


def gst_report(db, firm_id, d1, d2):
    base = "FROM bill_items bi JOIN bills b ON b.id=bi.bill_id WHERE b.firm_id=? AND b.kind='GST Invoice' " \
           "AND b.d BETWEEN ? AND ?"
    a = (firm_id, d1, d2)
    rep = {}
    rep["b2b"] = db.q("SELECT no,d,cgstin,cname,cstate,taxable,cgst,sgst,igst,total FROM bills WHERE firm_id=? AND "
                      "kind='GST Invoice' AND d BETWEEN ? AND ? AND cgstin<>'' ORDER BY d,id", a)
    rep["b2c"] = db.row("SELECT COUNT(*) n, COALESCE(SUM(taxable),0) taxable, COALESCE(SUM(cgst+sgst+igst),0) tax, "
                        "COALESCE(SUM(total),0) total FROM bills WHERE firm_id=? AND kind='GST Invoice' AND d "
                        "BETWEEN ? AND ? AND cgstin=''", a)
    rep["rates"] = db.q("SELECT bi.gst gst, SUM(bi.taxable) taxable, SUM(bi.tax) tax, "
                        "SUM(CASE WHEN b.igst>0 THEN bi.tax ELSE 0 END) igst " + base + " GROUP BY bi.gst ORDER BY bi.gst", a)
    rep["hsn"] = db.q("SELECT bi.hsn hsn, bi.gst gst, SUM(bi.qty) qty, SUM(bi.taxable) taxable, SUM(bi.tax) tax, "
                      "SUM(bi.amount) amount " + base + " GROUP BY bi.hsn, bi.gst ORDER BY bi.hsn", a)
    return rep


def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    return path


def export_all(db, firm_id, d1, d2, folder):
    os.makedirs(folder, exist_ok=True)
    rep = gst_report(db, firm_id, d1, d2)
    st = datetime.now().strftime("%Y%m%d_%H%M")
    files = []

    def put(name, header, rows):
        files.append(write_csv(os.path.join(folder, "%s_%s.csv" % (name, st)), header, rows))

    put("bills", ["No", "Date", "Type", "Customer", "Phone", "GSTIN", "Taxable", "CGST", "SGST", "IGST", "Total",
                  "Mode", "Paid", "Due"],
        [[b["no"], b["d"], b["kind"], b["cname"], b["cphone"], b["cgstin"], b["taxable"], b["cgst"], b["sgst"],
          b["igst"], b["total"], b["mode"], b["paid"], b["due"]]
         for b in db.q("SELECT * FROM bills WHERE firm_id=? AND d BETWEEN ? AND ? ORDER BY d,id", (firm_id, d1, d2))])
    put("gstr1_b2b", ["Invoice", "Date", "GSTIN", "Party", "State", "Taxable", "CGST", "SGST", "IGST", "Total"],
        [[r["no"], r["d"], r["cgstin"], r["cname"], r["cstate"], r["taxable"], r["cgst"], r["sgst"], r["igst"],
          r["total"]] for r in rep["b2b"]])
    put("gstr1_rate_summary", ["GST%", "Taxable", "Tax", "IGST part"],
        [[r["gst"], r["taxable"], r["tax"], r["igst"]] for r in rep["rates"]])
    put("hsn_summary", ["HSN", "GST%", "Qty", "Taxable", "Tax", "Amount"],
        [[r["hsn"], r["gst"], r["qty"], r["taxable"], r["tax"], r["amount"]] for r in rep["hsn"]])
    put("inventory", ["Item", "HSN", "Unit", "Buy", "Sale", "GST%", "Warranty(M)", "Stock", "LowAlert"],
        [[i["name"], i["hsn"], i["unit"], i["buy"], i["sale"], i["gst"], i["warranty"], i["stock"], i["low"]]
         for i in db.q("SELECT * FROM items ORDER BY name")])
    put("parties", ["Name", "Phone", "GSTIN", "Type", "Balance"],
        [[p["name"], p["phone"], p["gstin"], p["kind"], p["bal"]] for p in party_balances(db)])
    put("expenses", ["Date", "Title", "Amount", "Note"],
        [[e["d"], e["title"], e["amount"], e["note"]] for e in
         db.q("SELECT * FROM expenses WHERE d BETWEEN ? AND ? ORDER BY d", (d1, d2))])
    return files


def party_balances(db):
    return db.q("SELECT p.*, COALESCE(SUM(CASE WHEN l.kind='Jama' THEN -l.amount ELSE l.amount END),0) bal "
                "FROM parties p LEFT JOIN ledger l ON l.party_id=p.id GROUP BY p.id ORDER BY p.name")


def bill_text(bill, lines, firm, pays=None):
    """WhatsApp / SMS ke liye plain text bill."""
    gstmode = bool(firm.get("gst_on")) and bill["kind"] in ("GST Invoice", "Estimate")
    inter = (bill["igst"] or 0) > 0
    title = {"GST Invoice": "TAX INVOICE", "Cash Memo": "CASH MEMO", "Estimate": "ESTIMATE",
             "Challan": "DELIVERY CHALLAN"}[bill["kind"]]
    o = [firm["name"]]
    if firm.get("address"):
        o.append(firm["address"])
    if firm.get("phone"):
        o.append("Ph: " + firm["phone"])
    if firm.get("gst_on") and firm.get("gstin"):
        o.append("GSTIN: " + firm["gstin"])
    o += ["------------------------", title, "No: %s   Date: %s" % (bill["no"], bill["d"])]
    if bill.get("cname"):
        o.append("Customer: " + bill["cname"])
    o.append("------------------------")
    for i, l in enumerate(lines, 1):
        t = "%d. %s\n   %s %s x %.2f" % (i, l["name"], fmt(l["qty"]), l.get("unit", ""), l["rate"])
        if l["disc"]:
            t += " (-%s%%)" % fmt(l["disc"])
        if gstmode and l["gst"]:
            t += " +GST %s%%" % fmt(l["gst"])
        t += " = %.2f" % l["amount"]
        if l.get("serial"):
            t += "\n   S/N: " + l["serial"]
        if l.get("warranty"):
            t += "\n   Warranty: %d Months" % int(l["warranty"])
        o.append(t)
    o.append("------------------------")
    if gstmode:
        o.append("Taxable: %.2f" % bill["taxable"])
        o.append(("IGST: %.2f" % bill["igst"]) if inter else ("CGST: %.2f  SGST: %.2f" % (bill["cgst"], bill["sgst"])))
    if bill["extra"]:
        o.append("Extra: %.2f" % bill["extra"])
    o.append("TOTAL: Rs %.2f" % bill["total"])
    if bill["kind"] in ("GST Invoice", "Cash Memo"):
        if pays:
            o.append("Payment record:")
            for p in pays:
                o.append("  %s  %s  %.2f" % (p["d"], p["mode"], p["amount"]))
        o.append("Total Mila: %.2f" % bill["paid"])
        if bill["due"]:
            o.append("BAAKI (Due): Rs %.2f" % bill["due"])
        if bill.get("refund"):
            o.append("Change returned: %.2f" % bill["refund"])
    o.append(inr_words(bill["total"]))
    if firm.get("upi"):
        o.append("UPI: " + firm["upi"])
    o.append(firm.get("terms") or "Thank you! Visit again.")
    return "\n".join(o)


def bill_html(bill, lines, firm, pays=None, thermal=False):
    """Print ke liye HTML bill (Hindi naam bhi sahi chhapte hain)."""
    from html import escape
    H = lambda x: escape(str(x if x is not None else ""))
    gstmode = bool(firm.get("gst_on")) and bill["kind"] in ("GST Invoice", "Estimate")
    inter = (bill["igst"] or 0) > 0
    sale = bill["kind"] in ("GST Invoice", "Cash Memo")
    title = {"GST Invoice": "TAX INVOICE", "Cash Memo": "CASH MEMO / BILL OF SUPPLY",
             "Estimate": "ESTIMATE / QUOTATION", "Challan": "DELIVERY CHALLAN"}[bill["kind"]]
    css = ("body{font-family:sans-serif;font-size:FS;margin:6px;color:#111}table{border-collapse:collapse;width:100%}"
           "td,th{border:1px solid #333;padding:3px 4px;vertical-align:top}th{background:#e8e8ee}.r{text-align:right}"
           ".c{text-align:center}.nb td{border:none}h2{margin:0;text-align:center}"
           ".t{background:#eef;text-align:center;font-weight:bold;font-size:14px;padding:5px;border:1px solid #333}"
           ".s{font-size:10px;color:#444}.due{color:#b00;font-weight:bold;font-size:15px}.ok{color:#080;font-weight:bold}"
           ).replace("FS", "11px" if thermal else "12px")
    o = ["<html><head><meta charset='utf-8'><style>", css, "</style></head><body>"]
    o.append("<h2>%s</h2>" % H(firm["name"]))
    if firm.get("address"):
        o.append("<div class='c s'>%s</div>" % H(firm["address"]))
    info = []
    if firm.get("phone"):
        info.append("Ph: " + firm["phone"])
    if firm.get("gst_on") and firm.get("gstin"):
        info.append("GSTIN: " + firm["gstin"])
    if info:
        o.append("<div class='c s'>%s</div>" % H("   ".join(info)))
    o.append("<div class='t' style='margin:6px 0'>%s</div>" % title)
    left = "<b>Bill To:</b> %s" % H(bill.get("cname") or "Cash Customer")
    for k, lbl in (("cphone", "Phone"), ("cgstin", "GSTIN"), ("caddr", "Address")):
        if bill.get(k):
            left += "<br>%s: %s" % (lbl, H(bill[k]))
    right = "<b>No:</b> %s<br><b>Date:</b> %s" % (H(bill["no"]), H(bill["d"]))
    if bill.get("cstate") and gstmode:
        right += "<br>Place of Supply: %s" % H(bill["cstate"])
    o.append("<table><tr><td width='60%'>" + left + "</td><td>" + right + "</td></tr></table><br>")
    hdr = ["Item", "Qty", "Rate", "Amount"] if thermal else ["#", "Item", "HSN", "Qty", "Rate", "Disc%", "GST%", "Amount"]
    o.append("<table><tr>" + "".join("<th>%s</th>" % h for h in hdr) + "</tr>")
    for i, l in enumerate(lines, 1):
        ex = []
        if l.get("serial"):
            ex.append("S/N: " + l["serial"])
        if l.get("warranty"):
            try:
                till = add_months(date.fromisoformat(bill["d"]), int(l["warranty"])).strftime("%d-%m-%Y")
            except Exception:
                till = "-"
            ex.append("Warranty %d M (till %s)" % (int(l["warranty"]), till))
        name = H(l["name"]) + (("<br><span class='s'>%s</span>" % H(" | ".join(ex))) if ex else "")
        qty = "%s %s" % (fmt(l["qty"]), H(l.get("unit", "")))
        if thermal:
            cells = [name, qty, "%.2f" % l["rate"], "%.2f" % l["amount"]]
            cls = ["", "c", "r", "r"]
        else:
            cells = [str(i), name, H(l.get("hsn", "")), qty, "%.2f" % l["rate"], fmt(l["disc"]),
                     fmt(l["gst"]) if gstmode else "-", "%.2f" % l["amount"]]
            cls = ["c", "", "", "c", "r", "c", "c", "r"]
        o.append("<tr>" + "".join("<td class='%s'>%s</td>" % (c, v) for c, v in zip(cls, cells)) + "</tr>")
    o.append("</table><br>")
    rows = []
    if gstmode:
        rows.append(("Taxable Value", "%.2f" % bill["taxable"]))
        if inter:
            rows.append(("IGST", "%.2f" % bill["igst"]))
        else:
            rows.append(("CGST", "%.2f" % bill["cgst"]))
            rows.append(("SGST", "%.2f" % bill["sgst"]))
    if bill["extra"]:
        rows.append(("Extra Charges", "%.2f" % bill["extra"]))
    if bill["roundoff"]:
        rows.append(("Round Off", "%.2f" % bill["roundoff"]))
    rows.append(("<b>GRAND TOTAL</b>", "<b>Rs %.2f</b>" % bill["total"]))
    o.append("<table style='width:60%;margin-left:auto'>" +
             "".join("<tr><td>%s</td><td class='r'>%s</td></tr>" % r for r in rows) + "</table>")
    o.append("<p class='s'><b>Amount in words:</b> %s</p>" % H(inr_words(bill["total"])))
    if sale:
        o.append("<table><tr><th colspan='4'>PAYMENT RECORD (Jama / Kisht)</th></tr>"
                 "<tr><th>Date</th><th>Mode</th><th>Note</th><th>Amount</th></tr>")
        for p in (pays or []):
            o.append("<tr><td>%s</td><td>%s</td><td>%s</td><td class='r'>%.2f</td></tr>" % (
                H(p["d"]), H(p["mode"]), H(p.get("note", "")), p["amount"]))
        o.append("<tr><td colspan='3' class='r'><b>Total Mila</b></td><td class='r'><b>%.2f</b></td></tr>" % bill["paid"])
        if bill["due"]:
            o.append("<tr><td colspan='3' class='r due'>BAAKI (Remaining)</td><td class='r due'>Rs %.2f</td></tr>" % bill["due"])
        else:
            o.append("<tr><td colspan='4' class='c ok'>POORA PAID</td></tr>")
        if bill.get("refund"):
            o.append("<tr><td colspan='3' class='r'>Change Returned</td><td class='r'>%.2f</td></tr>" % bill["refund"])
        o.append("</table>")
    if firm.get("upi"):
        o.append("<p>UPI: %s</p>" % H(firm["upi"]))
    o.append("<p class='s'>%s</p>" % H(firm.get("terms") or "Thank you! Visit again."))
    o.append("<p style='text-align:right'><b>For %s</b><br><br>Authorised Signatory</p></body></html>" % H(firm["name"]))
    return "".join(o)


_FONT_CANDIDATES = [
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "NotoSansDevanagari-Regular.ttf"),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "unicode.ttf"),
    "/system/fonts/NotoSansDevanagari-Regular.ttf", "/system/fonts/NotoSerifDevanagari-Regular.ttf",
    "/system/fonts/DroidSansFallback.ttf", "/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf",
    "C:/Windows/Fonts/mangal.ttf", "C:/Windows/Fonts/Nirmala.ttf", "/Library/Fonts/Arial Unicode.ttf"]


def _pdf_unicode_font(bill, lines, firm, pays):
    """Agar bill me Hindi / non-latin akshar hain aur koi unicode .ttf mile, to uska path; warna None."""
    try:
        txt = json.dumps([bill, lines, firm, pays or []], default=str, ensure_ascii=False)
        txt.encode("latin-1")
        return None
    except UnicodeEncodeError:
        pass
    from fpdf import FPDF
    for f in _FONT_CANDIDATES:
        if os.path.exists(f):
            try:
                t = FPDF()
                try:
                    t.add_font("UNI", "", f, uni=True)
                except TypeError:
                    t.add_font("UNI", "", f)
                return f
            except Exception:
                continue
    return None


def make_pdf(bill, lines, firm, path, thermal=False, pays=None):
    from fpdf import FPDF

    uni = _pdf_unicode_font(bill, lines, firm, pays)

    def L(s):
        s = str(s if s is not None else "")
        return s if uni else s.encode("latin-1", "replace").decode("latin-1")

    reg = {}

    def sf(style, size):
        if uni:
            if reg.get("id") != id(pdf):
                try:
                    pdf.add_font("UNI", "", uni, uni=True)
                except TypeError:
                    pdf.add_font("UNI", "", uni)
                reg["id"] = id(pdf)
            pdf.set_font("UNI", "", size)
        else:
            pdf.set_font("Arial", style, size)

    title = {"GST Invoice": "TAX INVOICE", "Cash Memo": "CASH MEMO / BILL OF SUPPLY",
             "Estimate": "ESTIMATE / QUOTATION", "Challan": "DELIVERY CHALLAN"}[bill["kind"]]
    gstmode = bool(firm.get("gst_on")) and bill["kind"] in ("GST Invoice", "Estimate")
    inter = (bill["igst"] or 0) > 0
    show_price = True
    info = []
    if firm.get("phone"):
        info.append("Ph: " + firm["phone"])
    if firm.get("gst_on") and firm.get("gstin"):
        info.append("GSTIN: " + firm["gstin"])

    def warr(l):
        if not l.get("warranty"):
            return ""
        try:
            till = add_months(date.fromisoformat(bill["d"]), int(l["warranty"])).strftime("%d-%m-%Y")
        except Exception:
            till = ""
        return "Warranty: %d M (till %s)" % (int(l["warranty"]), till)

    if thermal:
        h = 120 + 16 * len(lines) + (12 if firm.get("address") else 0)
        pdf = FPDF("P", "mm", (80, h))
        pdf.set_margins(3, 3, 3)
        pdf.set_auto_page_break(True, 3)
        pdf.add_page()
        sf("B", 11)
        pdf.multi_cell(0, 5, L(firm["name"]), 0, "C")
        sf("", 7)
        if firm.get("address"):
            pdf.multi_cell(0, 3.5, L(firm["address"]), 0, "C")
        if info:
            pdf.multi_cell(0, 3.5, L("  ".join(info)), 0, "C")
        pdf.ln(1)
        sf("B", 9)
        pdf.cell(0, 5, title.split(" /")[0], 0, 1, "C")
        sf("", 8)
        pdf.cell(0, 4, L("No: %s   Date: %s" % (bill["no"], bill["d"])), 0, 1)
        if bill.get("cname"):
            pdf.cell(0, 4, L("Cust: " + bill["cname"]), 0, 1)
        if bill.get("cphone"):
            pdf.cell(0, 4, L("Ph: " + bill["cphone"]), 0, 1)
        pdf.cell(0, 3, "-" * 58, 0, 1)
        for l in lines:
            sf("B", 8)
            pdf.multi_cell(0, 4, L(l["name"]), 0, "L")
            sf("", 8)
            t = "%s %s x %.2f" % (fmt(l["qty"]), l.get("unit", ""), l["rate"])
            if l["disc"]:
                t += " -%s%%" % fmt(l["disc"])
            if gstmode and l["gst"]:
                t += " +%s%%" % fmt(l["gst"])
            pdf.cell(48, 4, L(t), 0, 0)
            pdf.cell(0, 4, "%.2f" % l["amount"], 0, 1, "R")
            if l.get("serial"):
                sf("I", 7)
                pdf.cell(0, 3.5, L("S/N: " + l["serial"]), 0, 1)
            if warr(l):
                sf("I", 7)
                pdf.cell(0, 3.5, L(warr(l)), 0, 1)
        sf("", 8)
        pdf.cell(0, 3, "-" * 58, 0, 1)

        def tr(lbl, val, bold=False):
            sf("B" if bold else "", 9 if bold else 8)
            pdf.cell(40, 4.5, L(lbl), 0, 0)
            pdf.cell(0, 4.5, val, 0, 1, "R")

        if gstmode:
            tr("Taxable", "%.2f" % bill["taxable"])
            if inter:
                tr("IGST", "%.2f" % bill["igst"])
            else:
                tr("CGST", "%.2f" % bill["cgst"])
                tr("SGST", "%.2f" % bill["sgst"])
        if bill["extra"]:
            tr("Extra", "%.2f" % bill["extra"])
        if bill["roundoff"]:
            tr("Round off", "%.2f" % bill["roundoff"])
        tr("TOTAL", "%.2f" % bill["total"], True)
        if bill["kind"] in ("GST Invoice", "Cash Memo"):
            tr("Paid (%s)" % bill["mode"].split(" /")[0], "%.2f" % bill["paid"])
            if bill["due"]:
                tr("Balance Due", "%.2f" % bill["due"], True)
        if bill.get("refund"):
            tr("Change Returned", "%.2f" % bill["refund"])
        if pays and bill["kind"] in ("GST Invoice", "Cash Memo"):
            sf("", 7)
            for p in pays:
                pdf.cell(0, 3.5, L("%s %s  %.2f" % (p["d"], p["mode"], p["amount"])), 0, 1)
        sf("I", 7)
        pdf.multi_cell(0, 3.5, L(inr_words(bill["total"])), 0, "L")
        if firm.get("upi"):
            pdf.cell(0, 4, L("UPI: " + firm["upi"]), 0, 1, "C")
        sf("", 7)
        pdf.multi_cell(0, 3.5, L(firm.get("terms") or "Thank you! Visit again."), 0, "C")
        pdf.output(path, "F")
        return path

    # ---------------- A4 ----------------
    pdf = FPDF("P", "mm", "A4")
    pdf.set_margins(10, 10, 10)
    pdf.set_auto_page_break(True, 15)
    pdf.add_page()
    sf("B", 16)
    pdf.cell(0, 8, L(firm["name"]), 0, 1, "C")
    sf("", 9)
    if firm.get("address"):
        pdf.multi_cell(0, 4.5, L(firm["address"]), 0, "C")
    if info:
        pdf.cell(0, 4.5, L("   ".join(info)), 0, 1, "C")
    pdf.ln(2)
    sf("B", 12)
    pdf.cell(0, 8, title, 1, 1, "C")
    sf("", 9)
    left = "Bill To: %s\n" % (bill.get("cname") or "Cash Customer")
    if bill.get("cphone"):
        left += "Phone: %s\n" % bill["cphone"]
    if bill.get("cgstin"):
        left += "GSTIN: %s\n" % bill["cgstin"]
    if bill.get("caddr"):
        left += "Address: %s\n" % bill["caddr"]
    right = "No: %s\nDate: %s\n" % (bill["no"], bill["d"])
    if bill.get("cstate"):
        right += "Place of Supply: %s\n" % bill["cstate"]
    y = pdf.get_y()
    pdf.set_xy(10, y)
    pdf.multi_cell(115, 5, L(left.rstrip()), 0, "L")
    y2 = pdf.get_y()
    pdf.set_xy(125, y)
    pdf.multi_cell(75, 5, L(right.rstrip()), 0, "L")
    y3 = max(y2, pdf.get_y())
    pdf.rect(10, y, 190, y3 - y)
    pdf.set_y(y3 + 2)
    W = [8, 62, 20, 16, 22, 12, 12, 38]
    sf("B", 8)
    for w, h in zip(W, ["#", "Item", "HSN/SAC", "Qty", "Rate", "Disc%", "GST%", "Amount"]):
        pdf.cell(w, 6, h, 1, 0, "C")
    pdf.ln(6)
    for i, l in enumerate(lines, 1):
        sf("", 8)
        vals = [str(i), L(l["name"])[:36], L(l.get("hsn", "")), "%s %s" % (fmt(l["qty"]), L(l.get("unit", ""))),
                "%.2f" % l["rate"], fmt(l["disc"]), fmt(l["gst"]) if gstmode else "-", "%.2f" % l["amount"]]
        for k, (w, v) in enumerate(zip(W, vals)):
            pdf.cell(w, 6, v, 1, 0, "L" if k in (1, 2) else "R" if k > 2 else "C")
        pdf.ln(6)
        extra = "  ".join(x for x in (("S/N: " + l["serial"]) if l.get("serial") else "", warr(l)) if x)
        if extra:
            sf("I", 7)
            pdf.cell(190, 4, L("     " + extra), 1, 1)
    pdf.ln(2)

    def tr(lbl, val, bold=False):
        sf("B" if bold else "", 10 if bold else 9)
        pdf.cell(120, 5.5, "", 0, 0)
        pdf.cell(40, 5.5, L(lbl), 0, 0)
        pdf.cell(30, 5.5, val, 0, 1, "R")

    if gstmode:
        tr("Taxable Value", "%.2f" % bill["taxable"])
        if inter:
            tr("IGST", "%.2f" % bill["igst"])
        else:
            tr("CGST", "%.2f" % bill["cgst"])
            tr("SGST", "%.2f" % bill["sgst"])
    if bill["extra"]:
        tr("Extra Charges", "%.2f" % bill["extra"])
    if bill["roundoff"]:
        tr("Round Off", "%.2f" % bill["roundoff"])
    tr("GRAND TOTAL", "%.2f" % bill["total"], True)
    if bill["kind"] in ("GST Invoice", "Cash Memo"):
        tr("Paid (%s)" % bill["mode"].split(" /")[0], "%.2f" % bill["paid"])
        if bill["due"]:
            tr("Balance Due", "%.2f" % bill["due"], True)
    if bill.get("refund"):
        tr("Change Returned", "%.2f" % bill["refund"])
    if pays and bill["kind"] in ("GST Invoice", "Cash Memo"):
        pdf.ln(1)
        sf("B", 9)
        pdf.cell(0, 5, "Payment Record (Jama)", 0, 1)
        sf("", 8)
        for p in pays:
            pdf.cell(30, 4.5, L(p["d"]), 0, 0)
            pdf.cell(30, 4.5, L(p["mode"]), 0, 0)
            pdf.cell(30, 4.5, "%.2f" % p["amount"], 0, 0, "R")
            pdf.cell(0, 4.5, L("  " + (p.get("note") or "")), 0, 1)
    pdf.ln(2)
    sf("B", 9)
    pdf.multi_cell(0, 5, L("Amount in words: " + inr_words(bill["total"])), 0, "L")
    if firm.get("upi"):
        sf("", 9)
        pdf.cell(0, 5, L("Pay via UPI: " + firm["upi"]), 0, 1)
    pdf.ln(2)
    sf("", 8)
    pdf.multi_cell(0, 4, L("Terms: " + (firm.get("terms") or "Goods once sold will not be taken back.")), 0, "L")
    pdf.ln(6)
    sf("B", 9)
    pdf.cell(0, 5, L("For " + firm["name"]), 0, 1, "R")
    pdf.output(path, "F")
    return path


# ===== UI =====
# =====================================================================
#  KIVY UI
# =====================================================================
os.environ.setdefault("KIVY_NO_ARGS", "1")
from kivy.config import Config
Config.set("graphics", "maxfps", "30")
Config.set("graphics", "multisamples", "0")
Config.set("kivy", "exit_on_escape", "0")
from kivy.app import App
from kivy.lang import Builder
from kivy.metrics import dp, sp
from kivy.core.window import Window
from kivy.utils import platform, escape_markup
from kivy.clock import Clock
from kivy.graphics import Color, RoundedRectangle, Rectangle, Line
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.gridlayout import GridLayout
from kivy.uix.scrollview import ScrollView
from kivy.uix.label import Label
from kivy.uix.button import Button
from kivy.uix.textinput import TextInput
from kivy.uix.spinner import Spinner
from kivy.uix.popup import Popup
from kivy.uix.modalview import ModalView
from kivy.uix.widget import Widget

Builder.load_string("""
<Lbl>:
    color: .12, .13, .2, 1
    text_size: self.width, self.height
    halign: 'left'
    valign: 'middle'
    markup: True
<Btn>:
    background_normal: ''
    background_color: .27, .24, .78, 1
    color: 1, 1, 1, 1
    size_hint_y: None
    height: dp(44)
    bold: True
    markup: True
<TI>:
    multiline: False
    size_hint_y: None
    height: dp(42)
    write_tab: False
    padding: [dp(8), dp(11), dp(8), dp(6)]
""")

GREY = (.5, .52, .58, 1)
RED = (.8, .2, .2, 1)
GREEN = (.1, .6, .35, 1)


class Lbl(Label):
    pass


class Btn(Button):
    pass


class TI(TextInput):
    pass


class Sp(Spinner):
    def __init__(self, **kw):
        kw.setdefault("size_hint_y", None)
        kw.setdefault("height", dp(42))
        super().__init__(background_normal="", background_color=(.88, .89, .97, 1), color=(.1, .1, .25, 1), **kw)


class Panel(BoxLayout):
    def __init__(self, bg=(1, 1, 1, 1), rad=10, **kw):
        super().__init__(**kw)
        with self.canvas.before:
            Color(*bg)
            self._r = RoundedRectangle(pos=self.pos, size=self.size, radius=[dp(rad)])
        self.bind(pos=self._u, size=self._u)

    def _u(self, *a):
        self._r.pos = self.pos
        self._r.size = self.size


class Cell(Lbl):
    """Border wala box - asli bill ki table jaisa."""

    def __init__(self, fill=None, border=True, **kw):
        kw.setdefault("padding", (dp(3), dp(1)))
        super().__init__(**kw)
        with self.canvas.before:
            Color(*(fill or (1, 1, 1, 0)))
            self._fr = Rectangle(pos=self.pos, size=self.size)
        self._b = border
        if border:
            with self.canvas.after:
                Color(.25, .25, .35, 1)
                self._ln = Line(rectangle=(self.x, self.y, self.width, self.height), width=1)
        self.bind(pos=self._u, size=self._u)

    def _u(self, *a):
        self._fr.pos, self._fr.size = self.pos, self.size
        if self._b:
            self._ln.rectangle = (self.x, self.y, self.width, self.height)


class Sheet(Panel):
    """Kaagaz jaisa white page, bahar kaali line."""

    def __init__(self, **kw):
        super().__init__(**kw)
        with self.canvas.after:
            Color(0, 0, 0, 1)
            self._sl = Line(rectangle=(self.x, self.y, self.width, self.height), width=1.2)
        self.bind(pos=self._su, size=self._su)

    def _su(self, *a):
        self._sl.rectangle = (self.x, self.y, self.width, self.height)


def card(h, **kw):
    kw.setdefault("orientation", "vertical")
    kw.setdefault("padding", dp(8))
    kw.setdefault("spacing", dp(4))
    return Panel(size_hint_y=None, height=dp(h), **kw)


def scroll_list(spacing=8):
    sv = ScrollView()
    g = GridLayout(cols=1, spacing=dp(spacing), size_hint_y=None, padding=dp(8))
    g.bind(minimum_height=g.setter("height"))
    sv.add_widget(g)
    return sv, g


def popup(title, content, h=300, w=.94):
    p = Popup(title=title, content=content, size_hint=(w, None), height=min(dp(h), Window.height * .92),
              background="", background_color=(.97, .97, 1, 1), title_color=(.1, .1, .3, 1),
              separator_color=(.27, .24, .78, 1))
    p.open()
    return p


def msg(title, text, h=250):
    b = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(4))
    b.add_widget(Lbl(text=text, valign="top"))
    ok = Btn(text="OK")
    b.add_widget(ok)
    p = popup(title, b, h)
    ok.bind(on_release=p.dismiss)
    return p


def confirm(title, text, cb):
    b = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(4))
    b.add_widget(Lbl(text=text, valign="top"))
    r = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
    no = Btn(text="Cancel", background_color=GREY)
    yes = Btn(text="Haan", background_color=RED)
    r.add_widget(no)
    r.add_widget(yes)
    b.add_widget(r)
    p = popup(title, b, 230)
    no.bind(on_release=p.dismiss)
    yes.bind(on_release=lambda *a: (p.dismiss(), cb()))


MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def fdate(iso):
    try:
        return date.fromisoformat(iso).strftime("%d-%m-%Y")
    except Exception:
        return str(iso or "")


def pick_date(initial, cb, allow_clear=False):
    """Din / Mahina / Saal chunne wala chhota popup."""
    t = date.today()
    try:
        d = date.fromisoformat(initial)
    except Exception:
        d = t
    box = BoxLayout(orientation="vertical", spacing=dp(8), padding=dp(4))
    box.add_widget(Lbl(text="Tarikh chuno:  Din / Mahina / Saal", size_hint_y=None, height=dp(24)))
    r = BoxLayout(size_hint_y=None, height=dp(46), spacing=dp(6))
    ds = Sp(text=str(d.day), values=[str(i) for i in range(1, 32)], size_hint_x=.28)
    ms = Sp(text=MONTHS[d.month - 1], values=MONTHS, size_hint_x=.36)
    ys = Sp(text=str(d.year), values=[str(y) for y in range(min(d.year, t.year - 5), max(d.year, t.year + 2) + 1)],
            size_hint_x=.36)
    for x in (ds, ms, ys):
        r.add_widget(x)
    box.add_widget(r)
    q = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(6))
    b1 = Btn(text="Aaj", background_color=(.1, .5, .6, 1))
    b2 = Btn(text="Kal", background_color=(.1, .5, .6, 1))
    q.add_widget(b1)
    q.add_widget(b2)
    box.add_widget(q)
    ok = Btn(text="OK", background_color=GREEN)
    box.add_widget(ok)
    if allow_clear:
        cl = Btn(text="Date hatao (sab dikhao)", background_color=RED)
        box.add_widget(cl)
    cn = Btn(text="Cancel", background_color=GREY)
    box.add_widget(cn)
    p = popup("Date", box, 420)

    def done(dt):
        p.dismiss()
        cb(dt.isoformat() if dt else "")

    def pick(*a):
        y, m = int(ys.text), MONTHS.index(ms.text) + 1
        done(date(y, m, min(int(ds.text), calendar.monthrange(y, m)[1])))

    ok.bind(on_release=pick)
    b1.bind(on_release=lambda *a: done(t))
    b2.bind(on_release=lambda *a: done(t - timedelta(days=1)))
    if allow_clear:
        cl.bind(on_release=lambda *a: done(None))
    cn.bind(on_release=p.dismiss)


class DateField(Btn):
    """Tap karke tarikh chuno. .value = 'YYYY-MM-DD' (khali = koi date nahi)."""

    def __init__(self, value="", on_change=None, empty_text="Date chuno", allow_clear=False, **kw):
        kw.setdefault("height", dp(42))
        super().__init__(background_color=(.88, .89, .97, 1), color=(.1, .1, .25, 1), bold=False, **kw)
        self.value, self.on_change, self.empty_text, self.allow_clear = value or "", on_change, empty_text, allow_clear
        self._show()
        self.bind(on_release=lambda *a: pick_date(self.value, lambda v: self.set(v, True), self.allow_clear))

    def _show(self):
        self.text = ("Date:  " + fdate(self.value)) if self.value else self.empty_text

    def set(self, v, notify=False):
        self.value = v or ""
        self._show()
        if notify and self.on_change:
            self.on_change(self.value)


def form(title, fields, on_ok, init=None, ok_text="Save"):
    """fields: (key, label, type, options)   type: text | num | spin"""
    init = init or {}
    sv, g = scroll_list(4)
    w = {}
    for f in fields:
        key, label, typ = f[0], f[1], f[2]
        opts = f[3] if len(f) > 3 else None
        g.add_widget(Lbl(text=label, size_hint_y=None, height=dp(20), font_size=sp(12)))
        val = init.get(key, "")
        if typ == "spin":
            x = Sp(text=str(val) if val not in ("", None) else opts[0], values=opts)
        elif typ == "date":
            x = DateField(value=val or date.today().isoformat())
        else:
            x = TI(text="" if val in (None, "") else (fmt(val) if typ == "num" and not isinstance(val, str) else str(val)),
                   input_filter="float" if typ == "num" else None)
        g.add_widget(x)
        w[key] = x
    box = BoxLayout(orientation="vertical", spacing=dp(6))
    box.add_widget(sv)
    r = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(8))
    c = Btn(text="Cancel", background_color=GREY)
    ok = Btn(text=ok_text)
    r.add_widget(c)
    r.add_widget(ok)
    box.add_widget(r)
    p = popup(title, box, 640)
    c.bind(on_release=p.dismiss)

    def go(*a):
        data = {k: (x.text.strip() if isinstance(x, TextInput) else (x.value if isinstance(x, DateField) else x.text))
                for k, x in w.items()}
        if on_ok(data) is not False:
            p.dismiss()

    ok.bind(on_release=go)
    return p


def open_url(url):
    try:
        if platform == "android":
            from jnius import autoclass
            Intent = autoclass("android.content.Intent")
            Uri = autoclass("android.net.Uri")
            PA = autoclass("org.kivy.android.PythonActivity")
            it = Intent(Intent.ACTION_VIEW, Uri.parse(url))
            PA.mActivity.startActivity(it)
        else:
            webbrowser.open(url)
    except Exception as e:
        msg("Error", str(e))


def open_file(path, mime="application/pdf", share=False):
    if platform == "android":
        from jnius import autoclass, cast
        PA = autoclass("org.kivy.android.PythonActivity")
        Intent = autoclass("android.content.Intent")
        Uri = autoclass("android.net.Uri")
        File = autoclass("java.io.File")
        StrictMode = autoclass("android.os.StrictMode")
        Builder_ = autoclass("android.os.StrictMode$VmPolicy$Builder")
        StrictMode.setVmPolicy(Builder_().build())          # file:// uri allow
        uri = Uri.fromFile(File(path))
        if share:
            it = Intent(Intent.ACTION_SEND)
            it.setType(mime)
            it.putExtra(Intent.EXTRA_STREAM, cast("android.os.Parcelable", uri))
            it = Intent.createChooser(it, "Share")
        else:
            it = Intent(Intent.ACTION_VIEW)
            it.setDataAndType(uri, mime)
        it.addFlags(0x10000000 | 1)
        PA.mActivity.startActivity(it)
    else:
        webbrowser.open("file://" + path)


def share_text(text):
    """Seedha WhatsApp/SMS me bill text bhejna (hamesha chalta hai)."""
    if platform == "android":
        from jnius import autoclass
        PA = autoclass("org.kivy.android.PythonActivity")
        Intent = autoclass("android.content.Intent")
        it = Intent(Intent.ACTION_SEND)
        it.setType("text/plain")
        it.putExtra(Intent.EXTRA_TEXT, text)
        PA.mActivity.startActivity(Intent.createChooser(it, "Bill Share karo"))
    else:
        msg("Bill Text", text, 520)


def android_print(html, job):
    """Android ka apna print dialog (printer ya 'Save as PDF' dono)."""
    if platform != "android":
        p = os.path.join(out_dir(), "print_preview.html")
        with open(p, "w", encoding="utf-8") as f:
            f.write(html)
        webbrowser.open("file://" + p)
        return
    from jnius import autoclass, cast
    from android.runnable import run_on_ui_thread
    PA = autoclass("org.kivy.android.PythonActivity")
    WebView = autoclass("android.webkit.WebView")
    Context = autoclass("android.content.Context")
    act = PA.mActivity
    hold = {}

    @run_on_ui_thread
    def make():
        wv = WebView(act)
        wv.loadDataWithBaseURL(None, html, "text/html", "utf-8", None)
        hold["wv"] = wv

    @run_on_ui_thread
    def go():
        pm = cast("android.print.PrintManager", act.getSystemService(Context.PRINT_SERVICE))
        pm.print(job, hold["wv"].createPrintDocumentAdapter(job), None)

    make()
    Clock.schedule_once(lambda dt: go(), 1.5)


def out_dir():
    cands = []
    if platform == "android":
        cands.append("/storage/emulated/0/Download/VyaparBill")
    cands.append(os.path.join(App.get_running_app().user_data_dir, "exports"))
    for c in cands:
        try:
            os.makedirs(c, exist_ok=True)
            t = os.path.join(c, ".t")
            open(t, "w").close()
            os.remove(t)
            return c
        except Exception:
            continue
    return cands[-1]


# ---------------------------------------------------------------- Dashboard
class BarChart(Widget):
    def __init__(self, a, b, **kw):
        super().__init__(**kw)
        self.a, self.b = a, b
        self.bind(pos=self.draw, size=self.draw)

    def draw(self, *x):
        self.canvas.clear()
        mx = max(self.a + self.b + [1])
        slot = self.width / len(self.a)
        with self.canvas:
            for i in range(len(self.a)):
                x0 = self.x + i * slot
                Color(.27, .24, .78, 1)
                Rectangle(pos=(x0 + slot * .1, self.y), size=(slot * .38, max(1, self.height * self.a[i] / mx)))
                Color(.9, .3, .3, 1)
                Rectangle(pos=(x0 + slot * .52, self.y), size=(slot * .38, max(1, self.height * self.b[i] / mx)))


class DashScreen(BoxLayout):
    def __init__(self, app, **kw):
        super().__init__(orientation="vertical", **kw)
        db, fid = app.db, app.firm_id
        today = date.today()
        m1 = today.replace(day=1).isoformat()
        ssum = lambda a, b: db.val("SELECT COALESCE(SUM(total),0) FROM bills WHERE firm_id=? AND kind IN %s AND d "
                                   "BETWEEN ? AND ?" % SALE_KINDS, (fid, a, b))
        sv, g = scroll_list(8)
        self.add_widget(sv)
        nb = bills_made(db)
        if not app.pro:
            p = Panel(bg=(1, .93, .75, 1), orientation="vertical", size_hint_y=None, height=dp(120), padding=dp(8),
                      spacing=dp(4))
            p.add_widget(Lbl(text="[b]FREE version[/b]: Dashboard, Bill banana aur Bills list free hain.\n"
                                  "Baaki sab (GST, Inventory, Warranty, Khata, Reports...) ke liye Pro Key lo.",
                             font_size=sp(13)))
            b = Btn(text="Upgrade to Pro / Enter Access Key", background_color=(.85, .45, .1, 1))
            b.bind(on_release=lambda *a: app.show("lic"))
            p.add_widget(b)
            g.add_widget(p)
        if app.pro:
            _a, _e, _l = license_status(db)
            if _l <= 15:
                g.add_widget(Lbl(text="[color=#c0392b][b]Pro %d din me expire hoga (%s). Renew karo.[/b][/color]" % (_l, fdate(_e.isoformat())),
                                 size_hint_y=None, height=dp(36), font_size=sp(13)))
        gr = GridLayout(cols=2, spacing=dp(8), size_hint_y=None, height=dp(88) * 3 + dp(16))
        exp_m = db.val("SELECT COALESCE(SUM(amount),0) FROM expenses WHERE d>=?", (m1,)) if app.pro else None
        low = db.val("SELECT COUNT(*) FROM items WHERE stock<=low AND low>0") if app.pro else None
        due = db.val("SELECT COALESCE(SUM(due),0) FROM bills WHERE firm_id=?", (fid,))
        lock = "[color=#c0392b]PRO[/color]"
        kp = [("Aaj ki Sale", "Rs %.0f" % ssum(today.isoformat(), today.isoformat()), "#1b2a6b"),
              ("Is Mahine ki Sale", "Rs %.0f" % ssum(m1, today.isoformat()), "#1b2a6b"),
              ("Baaki (Due)", "Rs %.0f" % due, "#c0392b"),
              ("Bills" + ("" if app.pro else " (free limit)"),
               str(nb) + ("" if app.pro or not FREE_BILL_LIMIT else " / %d" % FREE_BILL_LIMIT), "#1b2a6b"),
              ("Kharcha (Mahina)", ("Rs %.0f" % exp_m) if app.pro else lock, "#8e44ad"),
              ("Low Stock Items", str(low) if app.pro else lock, "#d35400")]
        for t, v, c in kp:
            k = card(80)
            k.add_widget(Lbl(text=t, font_size=sp(12), color=(.4, .4, .5, 1)))
            k.add_widget(Lbl(text="[b][color=%s]%s[/color][/b]" % (c, v), font_size=sp(20)))
            gr.add_widget(k)
        g.add_widget(gr)
        days = [today - timedelta(days=i) for i in range(6, -1, -1)]
        d0 = days[0].isoformat()
        sm = {r["d"]: r["s"] for r in db.q("SELECT d, SUM(total) s FROM bills WHERE firm_id=? AND kind IN %s AND d>=? "
                                           "GROUP BY d" % SALE_KINDS, (fid, d0))}
        em = {r["d"]: r["s"] for r in db.q("SELECT d, SUM(amount) s FROM expenses WHERE d>=? GROUP BY d", (d0,))} \
            if app.pro else {}
        a = [float(sm.get(d.isoformat(), 0)) for d in days]
        b = [float(em.get(d.isoformat(), 0)) for d in days]
        ch = card(230)
        ch.add_widget(Lbl(text="[b]Last 7 din[/b]  (blue = sale%s)" % (", red = kharcha" if app.pro else ""),
                          size_hint_y=None, height=dp(24)))
        ch.add_widget(BarChart([float(x) for x in a], [float(x) for x in b]))
        lr = BoxLayout(size_hint_y=None, height=dp(36))
        for d, v in zip(days, a):
            lr.add_widget(Lbl(text="%s\n%.0f" % (d.strftime("%a"), v), font_size=sp(10), halign="center"))
        ch.add_widget(lr)
        g.add_widget(ch)
        if not app.pro:
            e = Btn(text="Shop Details Edit karo (naam, phone, address)")
            e.bind(on_release=lambda *a: app.edit_firm(app.firm(), basic=True))
            g.add_widget(e)


# ---------------------------------------------------------------- Billing
class LineRow(Panel):
    def __init__(self, owner, d=None, **kw):
        super().__init__(orientation="vertical", size_hint_y=None, height=dp(250), padding=dp(6), spacing=dp(4),
                         bg=(.93, .94, 1, 1), **kw)
        d = d or {}
        self.owner, self._lock, self.item_id = owner, False, d.get("item_id")
        self.name = TI(hint_text="Item name", text=d.get("name", ""))
        self.hsn = TI(hint_text="HSN/SAC", text=d.get("hsn", ""), size_hint_x=.4)
        self.qty = TI(hint_text="Qty", text=fmt(d.get("qty", 1)), input_filter="float", size_hint_x=.2)
        self.unit = Sp(text=d.get("unit", "Pcs"), values=UNITS, size_hint_x=.25)
        self.rate = TI(hint_text="Rate", text=fmt(d.get("rate", "")) if d.get("rate") else "", input_filter="float")
        self.disc = TI(hint_text="Disc%", text=fmt(d.get("disc", "")) if d.get("disc") else "", input_filter="float",
                       size_hint_x=.22)
        self.gst = Sp(text=gst_text(d.get("gst", 0)), values=GST_OPTS)
        self.war = Sp(text=war_text(d.get("warranty", 0)), values=WAR_OPTS)
        self.serial = TI(hint_text="Serial / IMEI No.", text=d.get("serial", ""))
        self.amt = TI(hint_text="Amount", input_filter="float")
        rm = Btn(text="X", size_hint_x=.18, background_color=RED)
        rm.bind(on_release=lambda *a: owner.remove_row(self))

        def row(*ws):
            r = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(4))
            for x in ws:
                r.add_widget(x)
            self.add_widget(r)

        row(self.name, self.hsn)
        row(self.qty, self.unit, self.rate, self.disc)
        row(self.gst, self.war)
        row(self.serial)
        row(Lbl(text="Amount\n(GST sahit)", font_size=sp(11), size_hint_x=.28), self.amt, rm)
        for w in (self.qty, self.rate, self.disc):
            w.bind(text=self.recalc)
        for w in (self.gst, self.unit):
            w.bind(text=self.recalc)
        self.amt.bind(focus=lambda i, f: (not f) and self.amt_done())
        self.amt.bind(on_text_validate=lambda *a: self.amt_done())

    def vals(self):
        return num(self.qty.text), num(self.rate.text), num(self.disc.text), pnum(self.gst.text)

    def recalc(self, *a):
        if self._lock:
            return
        q, r, d, g = self.vals()
        g = g if self.owner.taxed() else 0
        self._lock = True
        self.amt.text = "%.2f" % (q * r * (1 - d / 100.0) * (1 + g / 100.0))
        self._lock = False
        self.owner.totals()

    def amt_done(self):
        """Reverse calc: Amount -> Rate"""
        if self._lock:
            return
        amt = num(self.amt.text)
        q, r, d, g = self.vals()
        g = g if self.owner.taxed() else 0
        den = q * (1 + g / 100.0) * (1 - d / 100.0)
        if den > 0 and amt > 0:
            self._lock = True
            self.rate.text = fmt(round(amt / den, 6))
            self._lock = False
            self.recalc()

    def get(self):
        n = self.name.text.strip()
        if not n:
            return None
        q, r, d, g = self.vals()
        return dict(item_id=self.item_id, name=n, hsn=self.hsn.text.strip(), qty=q, unit=self.unit.text, rate=r,
                    disc=d, gst=g, warranty=int(pnum(self.war.text)) if self.war.text[0].isdigit() else 0,
                    serial=self.serial.text.strip())


class BillScreen(BoxLayout):
    def __init__(self, app, edit_bid=None, **kw):
        super().__init__(orientation="vertical", **kw)
        self.app, self.rows, self.party_id = app, [], None
        self.edit_bid = edit_bid
        eb = app.db.row("SELECT * FROM bills WHERE id=?", (edit_bid,)) if edit_bid else None
        self.firm = json.loads(eb["firm_json"]) if eb else app.firm()
        if eb:
            self.party_id = eb["party_id"]
        sv, g = scroll_list(6)
        self.add_widget(sv)
        self.g = g
        labels = [KIND_LABEL[k] + ("" if (app.pro or k == "Cash Memo") else " [PRO]") for k in KINDS]
        self.labels = dict(zip(labels, KINDS))
        default = eb["kind"] if eb else ("GST Invoice" if (app.pro and self.firm["gst_on"]) else "Cash Memo")
        self.kind = Sp(text=labels[KINDS.index(default)], values=labels)
        if eb:
            self.kind.disabled = True
        self.last_kind = self.kind.text
        g.add_widget(Lbl(text="[b]%s[/b]  -  Firm: %s%s" % (("BILL EDIT: " + eb["no"]) if eb else "Bill Type",
                                                              escape_markup(self.firm["name"]),
                                                              " (GST)" if self.firm["gst_on"] else ""),
                         size_hint_y=None, height=dp(24)))
        g.add_widget(self.kind)
        g.add_widget(Lbl(text="Bill Date (tarikh)", size_hint_y=None, height=dp(20), font_size=sp(12)))
        self.bdate = DateField(value=eb["d"] if eb else date.today().isoformat())
        g.add_widget(self.bdate)
        g.add_widget(Lbl(text="[b]Customer[/b]", size_hint_y=None, height=dp(24)))
        self.pmap = {}
        if app.pro and not eb:
            ps = app.db.q("SELECT * FROM parties ORDER BY name")
            self.pmap = {p["name"] + (" - " + p["phone"] if p["phone"] else ""): p for p in ps}
            self.psp = Sp(text="-- Naya / Walk-in customer --", values=["-- Naya / Walk-in customer --"] + list(self.pmap))
            self.psp.bind(text=self.pick_party)
            g.add_widget(self.psp)
        self.cname = TI(hint_text="Customer name", text=(eb["cname"] or "") if eb else "")
        self.cphone = TI(hint_text="Phone", input_filter="int", text=(eb["cphone"] or "") if eb else "")
        self.cgstin = TI(hint_text="Customer GSTIN (optional)", text=(eb["cgstin"] or "") if eb else "")
        self.caddr = TI(hint_text="Customer Address", text=(eb["caddr"] or "") if eb else "")
        self.cstate = Sp(text=((eb["cstate"] if eb and eb["cstate"] else self.firm["state"]) or "Delhi"), values=STATES)
        for w in (self.cname, self.cphone, self.cgstin, self.caddr):
            g.add_widget(w)
        g.add_widget(Lbl(text="Place of Supply (State)", size_hint_y=None, height=dp(20), font_size=sp(12)))
        g.add_widget(self.cstate)
        g.add_widget(Lbl(text="[b]Items[/b]", size_hint_y=None, height=dp(24)))
        self.rowbox = GridLayout(cols=1, spacing=dp(6), size_hint_y=None)
        self.rowbox.bind(minimum_height=self.rowbox.setter("height"))
        g.add_widget(self.rowbox)
        br = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(6))
        a1 = Btn(text="+ Item Manual")
        a2 = Btn(text="+ Inventory se" + ("" if app.pro else " (PRO)"), background_color=(.1, .5, .6, 1))
        a1.bind(on_release=lambda *a: self.add_row())
        a2.bind(on_release=lambda *a: self.pick_item())
        br.add_widget(a1)
        br.add_widget(a2)
        g.add_widget(br)
        self.extra = TI(hint_text="Extra charges (packing/transport) Rs", input_filter="float",
                        text=fmt(eb["extra"]) if eb and eb["extra"] else "")
        self.extra.bind(text=lambda *a: self.totals())
        self.mode = Sp(text=(eb["mode"] if eb else "Cash"), values=PAY_MODES)
        self.paid = TI(hint_text="Paid amount (khali = poora paid)", input_filter="float")
        g.add_widget(self.extra)
        g.add_widget(self.mode)
        if eb:
            g.add_widget(Lbl(text="Jama / payment badalne ke liye: Bills me [b]Jama[/b] dabao.\nBaaki amount neeche apne aap nikalega.",
                             size_hint_y=None, height=dp(44), font_size=sp(12)))
        else:
            g.add_widget(self.paid)
        self.paid.bind(text=lambda *a: self.totals())
        self.mode.bind(text=lambda *a: self.totals())
        self.tot = Lbl(text="", size_hint_y=None, height=dp(175), valign="top")
        g.add_widget(self.tot)
        sb = Btn(text="UPDATE BILL" if eb else "SAVE BILL + PDF", height=dp(52), background_color=GREEN)
        sb.bind(on_release=lambda *a: self.save())
        g.add_widget(sb)
        self.kind.bind(text=self.on_kind)
        self.cstate.bind(text=lambda *a: self.refresh_rows())
        if eb:
            for it in app.db.q("SELECT * FROM bill_items WHERE bill_id=? ORDER BY id", (edit_bid,)):
                self.add_row(it)
        else:
            self.add_row()

    # ---- helpers
    def kind_key(self):
        return self.labels[self.kind.text]

    def taxed(self):
        return bool(self.firm["gst_on"]) and self.kind_key() in ("GST Invoice", "Estimate")

    def inter(self):
        return bool(self.cstate.text) and self.cstate.text != self.firm["state"]

    def on_kind(self, sp_, text):
        if "[PRO]" in text and not self.app.pro:
            self.kind.text = self.last_kind
            return self.app.upsell("GST Invoice / Estimate / Challan")
        if self.kind_key() == "GST Invoice" and not self.firm["gst_on"]:
            self.kind.text = self.last_kind
            return msg("GST Invoice", "Is firm me GST ON nahi hai.\nMenu > Manage Firms me firm edit karke GST Registered karo.")
        self.last_kind = text
        self.refresh_rows()

    def refresh_rows(self, *a):
        for r in self.rows:
            r.recalc()
        self.totals()

    def add_row(self, d=None):
        r = LineRow(self, d)
        self.rows.append(r)
        self.rowbox.add_widget(r)
        r.recalc()

    def remove_row(self, r):
        if len(self.rows) > 1:
            self.rows.remove(r)
            self.rowbox.remove_widget(r)
            self.totals()

    def pick_party(self, sp_, text):
        p = self.pmap.get(text)
        self.party_id = p["id"] if p else None
        if p:
            self.cname.text, self.cphone.text, self.cgstin.text = p["name"], p["phone"], p["gstin"]
            self.caddr.text = p["address"]
            if p["state"]:
                self.cstate.text = p["state"]

    def pick_item(self):
        if not self.app.pro:
            return self.app.upsell("Inventory se item uthana")
        items = self.app.db.q("SELECT * FROM items ORDER BY name")
        if not items:
            return msg("Inventory", "Inventory khali hai. Pehle Inventory me item add karo.")
        b = BoxLayout(orientation="vertical", spacing=dp(6))
        s = TI(hint_text="Search item...")
        b.add_widget(s)
        sv, g = scroll_list(4)
        b.add_widget(sv)
        p = popup("Item chuno", b, 560)

        def fill(*a):
            g.clear_widgets()
            t = s.text.lower()
            for it in [i for i in items if t in i["name"].lower()][:60]:
                bt = Btn(text="%s  |  Rs %s  |  Stock %s" % (it["name"], fmt(it["sale"]), fmt(it["stock"])),
                         background_color=(.9, .91, 1, 1), color=(.1, .1, .3, 1), font_size=sp(13))
                bt.bind(on_release=lambda x, it=it: (p.dismiss(), self.use_item(it)))
                g.add_widget(bt)

        s.bind(text=fill)
        fill()

    def use_item(self, it):
        d = dict(item_id=it["id"], name=it["name"], hsn=it["hsn"], qty=1, unit=it["unit"], rate=it["sale"],
                 gst=it["gst"], warranty=it["warranty"])
        if len(self.rows) == 1 and not self.rows[0].name.text.strip():
            self.rowbox.remove_widget(self.rows[0])
            self.rows = []
        self.add_row(d)

    def lines(self):
        return [l for l in (r.get() for r in self.rows) if l]

    def totals(self, *a):
        if not hasattr(self, "tot"):
            return
        _, t = calc_lines(self.lines(), self.taxed(), self.inter(), num(self.extra.text))
        s = "Sub-total: Rs %.2f\nDiscount: Rs %.2f\n" % (t["sub"], t["disc"])
        if self.taxed():
            s += "Taxable: Rs %.2f\n" % t["taxable"]
            s += ("IGST: Rs %.2f\n" % t["igst"]) if self.inter() else ("CGST: Rs %.2f   SGST: Rs %.2f\n" % (t["cgst"], t["sgst"]))
        s += "Extra: Rs %.2f   Round-off: %.2f\n[b][size=20sp]TOTAL: Rs %.0f[/size][/b]" % (t["extra"], t["roundoff"], t["total"])
        if self.kind_key() in ("Cash Memo", "GST Invoice") and not self.edit_bid:
            txt = self.paid.text.strip()
            rec = (0.0 if self.mode.text.startswith("Credit") else t["total"]) if txt == "" else num(txt)
            d = round(rec - t["total"], 2)
            if d > 0.005:
                s += "\n[color=#c0392b][b]ZYADA mila: Rs %.2f wapas dena hai![/b][/color]" % d
            elif d < -0.005:
                s += "\n[color=#d35400][b]Baaki (udhaar): Rs %.2f[/b][/color]" % -d
        self.tot.text = s

    def save(self):
        app = self.app
        lines = self.lines()
        if not lines or any(l["qty"] <= 0 for l in lines):
            return msg("Bill", "Kam se kam ek item daalo (Qty 0 se zyada).")
        if not app.pro and FREE_BILL_LIMIT and not self.edit_bid and bills_made(app.db) >= FREE_BILL_LIMIT:
            return app.upsell("Free version me sirf %d bills" % FREE_BILL_LIMIT)
        kind = self.kind_key()
        cust = dict(name=self.cname.text.strip(), phone=self.cphone.text.strip(), gstin=self.cgstin.text.strip().upper(),
                    addr=self.caddr.text.strip(), state=self.cstate.text)
        if kind == "GST Invoice" and not cust["name"]:
            return msg("Bill", "GST Invoice ke liye customer ka naam zaroori hai.")
        if self.edit_bid:
            try:
                update_bill(app.db, self.edit_bid, cust, lines, num(self.extra.text), self.mode.text, app.pro, self.bdate.value)
            except Exception as e:
                return msg("Error", str(e))
            bid = self.edit_bid
            app.show("bills")
            return app.view_bill(bid)
        _, t = calc_lines(lines, self.taxed(), self.inter(), num(self.extra.text))
        total, txt = t["total"], self.paid.text.strip()
        credit = self.mode.text.startswith("Credit")
        received = (0.0 if credit else total) if txt == "" else num(txt)
        diff = round(received - total, 2)
        if kind in ("Cash Memo", "GST Invoice"):
            if diff < -0.005 and not cust["name"]:
                return msg("Baaki / Udhaar", "Rs %.2f baaki rahega.\nUdhaar ke liye customer ka naam daalo, ya poora paisa lo." % -diff, 290)
            if diff > 0.005:
                return self.ask_refund(lines, kind, cust, total, received, diff)
            if diff < -0.005 and txt != "" and not credit:
                return self.ask_short(lines, kind, cust, total, received, -diff)
        return self.finish(lines, kind, cust, "return")

    def ask_refund(self, lines, kind, cust, total, received, diff):
        app = self.app
        b = BoxLayout(orientation="vertical", spacing=dp(6))
        b.add_widget(Lbl(text="[b][color=#c0392b]Customer ne ZYADA paisa diya![/color][/b]\nBill: Rs %.2f\nMila: Rs %.2f\n"
                              "[b]Wapas dena hai: Rs %.2f[/b]" % (total, received, diff), valign="top"))
        p = popup("Zyada Payment", b, 400)

        def go(mode):
            p.dismiss()
            self.finish(lines, kind, cust, mode)

        def adv():
            if not app.pro:
                p.dismiss()
                return app.upsell("Advance (Jama) khata me rakhna")
            if not cust["name"]:
                return msg("Advance", "Advance ke liye customer ka naam daalo.")
            go("advance")

        r1 = Btn(text="Rs %.2f wapas de diye (Return)" % diff, background_color=GREEN)
        r2 = Btn(text="Advance / Jama me rakho" + ("" if app.pro else " (PRO)"), background_color=(.1, .5, .6, 1))
        r3 = Btn(text="Cancel - Paid amount badlo", background_color=GREY)
        r1.bind(on_release=lambda *a: go("return"))
        r2.bind(on_release=lambda *a: adv())
        r3.bind(on_release=p.dismiss)
        for x in (r1, r2, r3):
            b.add_widget(x)

    def ask_short(self, lines, kind, cust, total, received, short):
        b = BoxLayout(orientation="vertical", spacing=dp(6))
        b.add_widget(Lbl(text="[b][color=#d35400]Paisa KAM mila![/color][/b]\nBill: Rs %.2f\nMila: Rs %.2f\n"
                              "[b]Baaki (udhaar) rahega: Rs %.2f[/b]\nCustomer: %s" % (total, received, short,
                                                                                     escape_markup(cust["name"])), valign="top"))
        p = popup("Kam Payment", b, 380)
        y = Btn(text="Haan, baaki udhaar me save karo", background_color=GREEN)
        n = Btn(text="Wapas jao (amount sahi karo)", background_color=GREY)
        y.bind(on_release=lambda *a: (p.dismiss(), self.finish(lines, kind, cust, "return")))
        n.bind(on_release=p.dismiss)
        b.add_widget(y)
        b.add_widget(n)

    def finish(self, lines, kind, cust, refund_mode):
        app = self.app
        try:
            bid, no = create_bill(app.db, self.firm, kind, cust, lines, num(self.extra.text), self.mode.text,
                                  self.paid.text, self.party_id, app.pro, refund_mode, self.bdate.value)
        except Exception as e:
            return msg("Error", str(e))
        b = BoxLayout(orientation="vertical", spacing=dp(6))
        b.add_widget(Lbl(text="[b]Bill %s save ho gaya![/b]" % no, size_hint_y=None, height=dp(30)))
        p = popup("Done", b, 330)
        for txt, fn, col in (("Bill Dekho (A4)", lambda: app.view_bill(bid), None),
                             ("80mm Receipt" + ("" if app.pro else " (PRO)"), lambda: app.view_bill(bid, True), (.1, .5, .6, 1)),
                             ("WhatsApp / Text Share", lambda: app.share_bill_text(bid), (.1, .6, .35, 1)),
                             ("Naya Bill", lambda: app.show("bill"), GREY)):
            bt = Btn(text=txt)
            if col:
                bt.background_color = col
            bt.bind(on_release=lambda x, fn=fn, t=txt: ((p.dismiss() if t == "Naya Bill" else None), fn()))
            b.add_widget(bt)


# ---------------------------------------------------------------- Bills list
class BillsScreen(BoxLayout):
    PAGE = 25

    def __init__(self, app, **kw):
        super().__init__(orientation="vertical", **kw)
        self.app, self.limit = app, self.PAGE
        self.s = TI(hint_text="Search: bill no / customer / phone", size_hint_y=None)
        self.add_widget(self.s)
        top = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(6), padding=(dp(8), 0))
        self.flt = Sp(text="Sab Bills", values=["Sab Bills", "Baaki wale", "Poore Paid"], size_hint_x=.45)
        self.tot = Lbl(text="", font_size=sp(13))
        top.add_widget(self.flt)
        top.add_widget(self.tot)
        self.add_widget(top)
        dr = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(4), padding=(dp(8), 0))
        self.d1 = DateField(empty_text="Se: date chuno", allow_clear=True, on_change=lambda v: self.reset())
        self.d2 = DateField(empty_text="Tak: date chuno", allow_clear=True, on_change=lambda v: self.reset())
        dr.add_widget(self.d1)
        dr.add_widget(self.d2)
        self.add_widget(dr)
        sv, self.g = scroll_list(8)
        self.add_widget(sv)
        self.s.bind(text=lambda *a: self.reset())
        self.flt.bind(text=lambda *a: self.reset())
        self.fill()

    def reset(self):
        self.limit = self.PAGE
        self.fill()

    def more(self):
        self.limit += self.PAGE
        self.fill()

    def fill(self):
        app, g = self.app, self.g
        g.clear_widgets()
        t = "%" + self.s.text.strip() + "%"
        where = "firm_id=? AND (no LIKE ? OR cname LIKE ? OR cphone LIKE ?)"
        if self.flt.text == "Baaki wale":
            where += " AND due>0.005"
        elif self.flt.text == "Poore Paid":
            where += " AND due<=0.005 AND kind IN %s" % SALE_KINDS
        self.tot.text = "Kul baaki: [b][color=#c0392b]Rs %.0f[/color][/b]" % app.db.val(
            "SELECT COALESCE(SUM(due),0) FROM bills WHERE firm_id=?", (app.firm_id,))
        prm = [app.firm_id, t, t, t]
        if self.d1.value:
            where += " AND d>=?"
            prm.append(self.d1.value)
        if self.d2.value:
            where += " AND d<=?"
            prm.append(self.d2.value)
        rows = app.db.q("SELECT * FROM bills WHERE " + where + " ORDER BY d DESC, id DESC LIMIT ?",
                        tuple(prm + [self.limit]))
        E = escape_markup
        for b in rows:
            c = card(132)
            c.add_widget(Lbl(text="[b]%s[/b]   %s   [color=#6b6b80]%s[/color]" % (b["no"], b["d"], KIND_LABEL[b["kind"]]),
                             size_hint_y=None, height=dp(22), font_size=sp(13)))
            c.add_widget(Lbl(text="%s    [b]Rs %.0f[/b]" % (E(b["cname"] or "Cash Customer"), b["total"]),
                             size_hint_y=None, height=dp(24)))
            if b["kind"] in SALE:
                st = ("[color=#1e8e4e]Mila Rs %.0f[/color]    [color=#c0392b][b]BAAKI Rs %.0f[/b][/color]" % (b["paid"], b["due"])) \
                    if b["due"] > 0.005 else "[color=#1e8e4e][b]Poora paid[/b][/color]"
            else:
                st = ""
            c.add_widget(Lbl(text=st, size_hint_y=None, height=dp(24), font_size=sp(13)))
            r = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(4))
            for txt, fn, col in (("Dekho", lambda b=b: app.view_bill(b["id"]), None),
                                 ("Jama", lambda b=b: app.payments_popup(b["id"], self.fill), GREEN),
                                 ("Edit", lambda b=b: app.edit_bill(b["id"]), (.85, .45, .1, 1)),
                                 ("Delete", lambda b=b: confirm("Delete", "Bill %s delete karein?" % b["no"],
                                                                lambda: (delete_bill(app.db, b["id"]), self.fill())), RED)):
                bt = Btn(text=txt, height=dp(40), font_size=sp(13))
                if col:
                    bt.background_color = col
                bt.bind(on_release=lambda x, fn=fn: fn())
                r.add_widget(bt)
            c.add_widget(r)
            g.add_widget(c)
        if not rows:
            g.add_widget(Lbl(text="Koi bill nahi mila.", size_hint_y=None, height=dp(40)))
        elif len(rows) >= self.limit:
            mb = Btn(text="Aur dikhao (%d aur)" % self.PAGE, background_color=GREY)
            mb.bind(on_release=lambda *a: self.more())
            g.add_widget(mb)


# ---------------------------------------------------------------- Inventory
class InvScreen(BoxLayout):
    FIELDS = [("name", "Item Name", "text"), ("hsn", "HSN / SAC", "text"), ("unit", "Unit", "spin", UNITS),
              ("buy", "Purchase Price", "num"), ("sale", "Sale Price (GST se pehle)", "num"),
              ("gst", "GST %", "spin", GST_OPTS), ("warranty", "Default Warranty", "spin", WAR_OPTS),
              ("stock", "Stock Qty", "num"), ("low", "Low stock alert (qty)", "num")]

    def __init__(self, app, **kw):
        super().__init__(orientation="vertical", **kw)
        self.app = app
        top = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(6), padding=(dp(8), 0))
        self.s = TI(hint_text="Search item...")
        ad = Btn(text="+ Add", size_hint_x=.3)
        ad.bind(on_release=lambda *a: self.edit({}))
        top.add_widget(self.s)
        top.add_widget(ad)
        self.add_widget(top)
        sv, self.g = scroll_list(8)
        self.add_widget(sv)
        self.s.bind(text=lambda *a: self.fill())
        self.fill()

    def fill(self):
        g = self.g
        g.clear_widgets()
        for it in self.app.db.q("SELECT * FROM items WHERE name LIKE ? ORDER BY name LIMIT 60", ("%" + self.s.text + "%",)):
            lowflag = it["low"] > 0 and it["stock"] <= it["low"]
            c = card(100)
            c.add_widget(Lbl(text="[b]%s[/b]   HSN %s%s" % (it["name"], it["hsn"] or "-",
                                                          "   [color=#c0392b][b]LOW STOCK[/b][/color]" if lowflag else ""),
                             size_hint_y=None, height=dp(24)))
            c.add_widget(Lbl(text="Sale Rs %s | Buy Rs %s | GST %s%% | Warranty %s | Stock [b]%s[/b] %s" % (
                fmt(it["sale"]), fmt(it["buy"]), fmt(it["gst"]), war_text(it["warranty"]), fmt(it["stock"]), it["unit"]),
                size_hint_y=None, height=dp(34), font_size=sp(12)))
            r = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(6))
            e, d = Btn(text="Edit", height=dp(34)), Btn(text="Delete", height=dp(34), background_color=RED)
            e.bind(on_release=lambda x, it=it: self.edit(it))
            d.bind(on_release=lambda x, it=it: confirm("Delete", "%s delete karein?" % it["name"], lambda: (
                self.app.db.x("DELETE FROM items WHERE id=?", (it["id"],)), self.fill())))
            r.add_widget(e)
            r.add_widget(d)
            c.add_widget(r)
            g.add_widget(c)

    def edit(self, it):
        init = dict(it)
        if it:
            init["gst"], init["warranty"] = gst_text(it["gst"]), war_text(it["warranty"])

        def ok(d):
            if not d["name"]:
                msg("Item", "Naam zaroori hai.")
                return False
            vals = (d["name"], d["hsn"], d["unit"], num(d["buy"]), num(d["sale"]), pnum(d["gst"]),
                    int(pnum(d["warranty"])) if d["warranty"][0].isdigit() else 0, num(d["stock"]), num(d["low"]))
            if it:
                self.app.db.x("UPDATE items SET name=?,hsn=?,unit=?,buy=?,sale=?,gst=?,warranty=?,stock=?,low=? WHERE id=?",
                              vals + (it["id"],))
            else:
                self.app.db.x("INSERT INTO items(name,hsn,unit,buy,sale,gst,warranty,stock,low) VALUES(?,?,?,?,?,?,?,?,?)", vals)
            self.fill()

        form("Item" if it else "Naya Item", self.FIELDS, ok, init)


# ---------------------------------------------------------------- Warranty
class WarScreen(BoxLayout):
    def __init__(self, app, **kw):
        super().__init__(orientation="vertical", **kw)
        self.app = app
        self.s = TI(hint_text="Search: Serial / IMEI / item / customer", size_hint_y=None)
        self.add_widget(self.s)
        sv, self.g = scroll_list(8)
        self.add_widget(sv)
        self.s.bind(text=lambda *a: self.fill())
        self.fill()

    def fill(self):
        g, t = self.g, "%" + self.s.text.strip() + "%"
        g.clear_widgets()
        today = date.today()
        rows = self.app.db.q("SELECT bi.*, b.d, b.no, b.cname, b.cphone FROM bill_items bi JOIN bills b ON b.id=bi.bill_id "
                             "WHERE b.firm_id=? AND bi.warranty>0 AND b.kind IN ('GST Invoice','Cash Memo') AND "
                             "(bi.serial LIKE ? OR bi.name LIKE ? OR b.cname LIKE ? OR b.cphone LIKE ?) ORDER BY b.id DESC LIMIT 60",
                             (self.app.firm_id, t, t, t, t))
        for r in rows:
            buy = date.fromisoformat(r["d"])
            till = add_months(buy, int(r["warranty"]))
            left = (till - today).days
            if left < 0:
                badge = "[color=#c0392b][b]EXPIRED[/b][/color]"
            elif left <= 30:
                badge = "[color=#d35400][b]EXPIRING SOON (%dd)[/b][/color]" % left
            else:
                badge = "[color=#1e8e4e][b]ACTIVE (%dd)[/b][/color]" % left
            c = card(112)
            c.add_widget(Lbl(text="[b]%s[/b]   %s" % (r["name"], badge), size_hint_y=None, height=dp(24)))
            c.add_widget(Lbl(text="S/N: %s\nCustomer: %s %s   Bill: %s\nKharida: %s   Valid till: [b]%s[/b]  (%d Months)" % (
                r["serial"] or "-", r["cname"] or "-", r["cphone"] or "", r["no"], buy.strftime("%d-%m-%Y"),
                till.strftime("%d-%m-%Y"), r["warranty"]), font_size=sp(12)))
            g.add_widget(c)
        if not rows:
            g.add_widget(Lbl(text="Koi warranty item nahi mila. Bill banate waqt item me Warranty chuno.",
                             size_hint_y=None, height=dp(50)))


# ---------------------------------------------------------------- Khata
class KhataScreen(BoxLayout):
    FIELDS = [("name", "Party Name", "text"), ("phone", "Phone", "text"), ("gstin", "GSTIN", "text"),
              ("address", "Address", "text"), ("state", "State", "spin", STATES),
              ("kind", "Type", "spin", ["Customer", "Supplier"])]

    def __init__(self, app, **kw):
        super().__init__(orientation="vertical", **kw)
        self.app = app
        self.head = Lbl(text="", size_hint_y=None, height=dp(40), padding=(dp(8), 0))
        top = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(6), padding=(dp(8), 0))
        ad = Btn(text="+ Nayi Party")
        ad.bind(on_release=lambda *a: self.edit({}))
        top.add_widget(ad)
        self.add_widget(self.head)
        self.add_widget(top)
        sv, self.g = scroll_list(8)
        self.add_widget(sv)
        self.fill()

    def fill(self):
        g = self.g
        g.clear_widgets()
        ps = party_balances(self.app.db)
        rec = sum(p["bal"] for p in ps if p["bal"] > 0)
        pay = -sum(p["bal"] for p in ps if p["bal"] < 0)
        self.head.text = "Lena hai: [b][color=#c0392b]Rs %.0f[/color][/b]     Dena hai: [b][color=#1e8e4e]Rs %.0f[/color][/b]" % (rec, pay)
        for p in ps:
            c = card(120)
            bal = p["bal"]
            btxt = ("[color=#c0392b]Lena hai Rs %.0f[/color]" % bal) if bal > 0 else (
                ("[color=#1e8e4e]Dena hai Rs %.0f[/color]" % -bal) if bal < 0 else "Hisaab barabar")
            c.add_widget(Lbl(text="[b]%s[/b] (%s)  %s" % (p["name"], p["kind"], p["phone"]), size_hint_y=None, height=dp(24)))
            c.add_widget(Lbl(text=btxt, size_hint_y=None, height=dp(24)))
            r = BoxLayout(size_hint_y=None, height=dp(38), spacing=dp(3))
            for txt, fn, col in (("Jama", lambda p=p: self.entry(p, "Jama"), GREEN),
                                 ("Udhaar", lambda p=p: self.entry(p, "Udhaar"), (.85, .45, .1, 1)),
                                 ("History", lambda p=p: self.history(p), (.1, .5, .6, 1)),
                                 ("Edit", lambda p=p: self.edit(p), None),
                                 ("Del", lambda p=p: confirm("Delete", "%s aur uska hisaab delete karein?" % p["name"], lambda: self.delete(p)), RED)):
                bt = Btn(text=txt, height=dp(38), font_size=sp(11))
                if col:
                    bt.background_color = col
                bt.bind(on_release=lambda x, fn=fn: fn())
                r.add_widget(bt)
            c.add_widget(r)
            g.add_widget(c)

    def entry(self, p, kind):
        def ok(d):
            a = num(d["amount"])
            if a <= 0:
                return False
            self.app.db.x("INSERT INTO ledger(party_id,d,kind,amount,note) VALUES(?,?,?,?,?)",
                          (p["id"], d["d"] or date.today().isoformat(), kind, a, d["note"]))
            self.fill()

        form("%s - %s" % ("Jama (payment mili/di)" if kind == "Jama" else "Udhaar add", p["name"]),
             [("amount", "Amount Rs", "num"), ("d", "Tarikh (Date)", "date"), ("note", "Note", "text")], ok,
             {"d": date.today().isoformat()})

    def history(self, p):
        sv, g = scroll_list(2)
        for l in self.app.db.q("SELECT * FROM ledger WHERE party_id=? ORDER BY id DESC LIMIT 100", (p["id"],)):
            col = "#1e8e4e" if l["kind"] == "Jama" else "#c0392b"
            g.add_widget(Lbl(text="%s  [color=%s][b]%s Rs %.0f[/b][/color]  %s" % (l["d"], col, l["kind"], l["amount"], l["note"]),
                             size_hint_y=None, height=dp(30), font_size=sp(13)))
        b = BoxLayout(orientation="vertical")
        b.add_widget(sv)
        ok = Btn(text="Close")
        b.add_widget(ok)
        pp = popup("Hisaab - " + p["name"], b, 520)
        ok.bind(on_release=pp.dismiss)

    def delete(self, p):
        self.app.db.x("UPDATE bills SET party_id=NULL WHERE party_id=?", (p["id"],))
        self.app.db.x("DELETE FROM ledger WHERE party_id=?", (p["id"],))
        self.app.db.x("DELETE FROM parties WHERE id=?", (p["id"],))
        self.fill()

    def edit(self, p):
        init = dict(p) if p else {"state": "Delhi"}

        def ok(d):
            if not d["name"]:
                msg("Party", "Naam zaroori hai.")
                return False
            v = (d["name"], d["phone"], d["gstin"].upper(), d["address"], d["state"], d["kind"])
            if p:
                self.app.db.x("UPDATE parties SET name=?,phone=?,gstin=?,address=?,state=?,kind=? WHERE id=?", v + (p["id"],))
            else:
                self.app.db.x("INSERT INTO parties(name,phone,gstin,address,state,kind) VALUES(?,?,?,?,?,?)", v)
            self.fill()

        form("Party", self.FIELDS, ok, init)


# ---------------------------------------------------------------- Expenses
class ExpScreen(BoxLayout):
    def __init__(self, app, **kw):
        super().__init__(orientation="vertical", **kw)
        self.app = app
        self.head = Lbl(text="", size_hint_y=None, height=dp(36), padding=(dp(8), 0))
        ad = Btn(text="+ Kharcha Add karo")
        ad.bind(on_release=lambda *a: self.add())
        self.add_widget(self.head)
        self.add_widget(ad)
        sv, self.g = scroll_list(6)
        self.add_widget(sv)
        self.fill()

    def fill(self):
        db, g = self.app.db, self.g
        g.clear_widgets()
        m1 = date.today().replace(day=1).isoformat()
        self.head.text = "Is mahine ka kharcha: [b]Rs %.0f[/b]" % db.val("SELECT COALESCE(SUM(amount),0) FROM expenses WHERE d>=?", (m1,))
        for e in db.q("SELECT * FROM expenses ORDER BY d DESC, id DESC LIMIT 60"):
            c = card(64, orientation="horizontal")
            c.add_widget(Lbl(text="[b]%s[/b]\n%s  %s" % (e["title"], e["d"], e["note"]), font_size=sp(13)))
            c.add_widget(Lbl(text="[b]Rs %.0f[/b]" % e["amount"], size_hint_x=.35, halign="right"))
            d = Btn(text="X", size_hint=(None, None), size=(dp(40), dp(40)), background_color=RED)
            d.bind(on_release=lambda x, e=e: confirm("Delete", "Kharcha delete karein?", lambda: (db.x("DELETE FROM expenses WHERE id=?", (e["id"],)), self.fill())))
            c.add_widget(d)
            g.add_widget(c)

    def add(self):
        def ok(d):
            if not d["title"] or num(d["amount"]) <= 0:
                msg("Kharcha", "Title aur amount daalo.")
                return False
            self.app.db.x("INSERT INTO expenses(d,title,amount,note) VALUES(?,?,?,?)",
                          (d["d"] or date.today().isoformat(), d["title"], num(d["amount"]), d["note"]))
            self.fill()

        form("Naya Kharcha", [("title", "Kharcha (Rent/Light/Chai...)", "text"), ("amount", "Amount Rs", "num"),
                              ("d", "Tarikh (Date)", "date"), ("note", "Note", "text")], ok,
             {"d": date.today().isoformat()})


# ---------------------------------------------------------------- Reports
class RepScreen(BoxLayout):
    def __init__(self, app, **kw):
        super().__init__(orientation="vertical", **kw)
        self.app = app
        self.per = Sp(text="This Month", values=["This Month", "Last Month", "This Year", "All Time", "Custom Date"])
        a0, b0 = period_range("This Month")
        self.f1 = DateField(value=a0, on_change=lambda v: self.custom())
        self.f2 = DateField(value=b0, on_change=lambda v: self.custom())
        self.add_widget(self.per)
        dr = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(4), padding=(dp(8), 0))
        dr.add_widget(self.f1)
        dr.add_widget(self.f2)
        self.add_widget(dr)
        self.per.bind(text=lambda *a: self.on_per())
        sv, self.g = scroll_list(6)
        self.add_widget(sv)
        self.fill()

    def fill(self):
        app, g = self.app, self.g
        g.clear_widgets()
        d1, d2 = self.f1.value or "2000-01-01", self.f2.value or "2999-12-31"
        if d1 > d2:
            d1, d2 = d2, d1
        rep = gst_report(app.db, app.firm_id, d1, d2)

        def head(t):
            g.add_widget(Lbl(text="[b]%s[/b]" % t, size_hint_y=None, height=dp(28), color=(.27, .24, .78, 1)))

        head("GSTR-1 Summary  (%s to %s)" % (d1, d2))
        b2b_tax = sum(r["taxable"] for r in rep["b2b"])
        b2b_gst = sum(r["cgst"] + r["sgst"] + r["igst"] for r in rep["b2b"])
        c = card(110)
        c.add_widget(Lbl(text="B2B invoices: [b]%d[/b]   Taxable Rs %.2f   Tax Rs %.2f\n"
                              "B2C invoices: [b]%d[/b]   Taxable Rs %.2f   Tax Rs %.2f" % (
                                  len(rep["b2b"]), b2b_tax, b2b_gst, rep["b2c"]["n"], rep["b2c"]["taxable"], rep["b2c"]["tax"]),
                         font_size=sp(13)))
        g.add_widget(c)
        head("Rate-wise Tax")
        for r in rep["rates"]:
            ig = r["igst"] or 0
            intra = (r["tax"] or 0) - ig
            g.add_widget(Lbl(text="GST %s%%:  Taxable %.2f | CGST %.2f | SGST %.2f | IGST %.2f" % (
                fmt(r["gst"]), r["taxable"], intra / 2, intra / 2, ig), size_hint_y=None, height=dp(34), font_size=sp(12)))
        head("HSN-wise Sales")
        for r in rep["hsn"]:
            g.add_widget(Lbl(text="HSN [b]%s[/b] @%s%%  Qty %s  Taxable %.2f  Tax %.2f" % (
                r["hsn"] or "-", fmt(r["gst"]), fmt(r["qty"]), r["taxable"], r["tax"]), size_hint_y=None, height=dp(34), font_size=sp(12)))
        if not rep["hsn"]:
            g.add_widget(Lbl(text="Is period me koi GST invoice nahi.", size_hint_y=None, height=dp(30)))
        head("Export / Backup")
        e = Btn(text="CSV Export (GSTR-1, HSN, Bills, Stock, Khata)")
        e.bind(on_release=lambda *a: self.export(d1, d2))
        k = Btn(text="Database Backup", background_color=(.1, .5, .6, 1))
        k.bind(on_release=lambda *a: self.backup())
        g.add_widget(e)
        g.add_widget(k)

    def on_per(self):
        if self.per.text != "Custom Date":
            if self.per.text == "All Time":
                a, b = "2000-01-01", date(date.today().year + 1, 12, 31).isoformat()
            else:
                a, b = period_range(self.per.text)
            self.f1.set(a)
            self.f2.set(b)
        self.fill()

    def custom(self):
        if self.per.text != "Custom Date":
            self.per.text = "Custom Date"
        else:
            self.fill()

    def export(self, d1, d2):
        try:
            f = export_all(self.app.db, self.app.firm_id, d1, d2, out_dir())
            msg("Export ho gaya", "%d CSV files save hui:\n%s" % (len(f), os.path.dirname(f[0])), 280)
        except Exception as e:
            msg("Error", str(e))

    def backup(self):
        try:
            self.app.db.c.commit()
            p = os.path.join(out_dir(), "vyaparbill_backup_%s.db" % datetime.now().strftime("%Y%m%d_%H%M"))
            dst = sqlite3.connect(p)
            self.app.db.c.backup(dst)
            dst.close()
            msg("Backup ho gaya", p, 260)
        except Exception as e:
            msg("Error", str(e))


# ---------------------------------------------------------------- Firms
class FirmScreen(BoxLayout):
    def __init__(self, app, **kw):
        super().__init__(orientation="vertical", **kw)
        self.app = app
        ad = Btn(text="+ Nayi Firm")
        ad.bind(on_release=lambda *a: app.edit_firm({}, cb=self.fill))
        self.add_widget(ad)
        sv, self.g = scroll_list(8)
        self.add_widget(sv)
        self.fill()

    def fill(self):
        app, g = self.app, self.g
        g.clear_widgets()
        for f in app.db.q("SELECT * FROM firms ORDER BY id"):
            cur = f["id"] == app.firm_id
            c = card(120)
            c.add_widget(Lbl(text="[b]%s[/b]  %s" % (f["name"], "[color=#1e8e4e](ACTIVE)[/color]" if cur else ""),
                             size_hint_y=None, height=dp(24)))
            c.add_widget(Lbl(text="%s | %s | %s" % ("GST: " + f["gstin"] if f["gst_on"] else "Non-GST", f["state"], f["phone"]),
                             size_hint_y=None, height=dp(22), font_size=sp(12)))
            r = BoxLayout(size_hint_y=None, height=dp(40), spacing=dp(6))
            u, e, d = Btn(text="Use", background_color=GREEN), Btn(text="Edit"), Btn(text="Delete", background_color=RED)
            u.bind(on_release=lambda x, f=f: (app.set_firm(f["id"]), self.fill()))
            e.bind(on_release=lambda x, f=f: app.edit_firm(f, cb=self.fill))
            d.bind(on_release=lambda x, f=f: self.delete(f))
            for w in (u, e, d):
                r.add_widget(w)
            c.add_widget(r)
            g.add_widget(c)

    def delete(self, f):
        db = self.app.db
        if db.val("SELECT COUNT(*) FROM firms") < 2:
            return msg("Firm", "Kam se kam ek firm rehni chahiye.")
        if db.val("SELECT COUNT(*) FROM bills WHERE firm_id=?", (f["id"],)):
            return msg("Firm", "Is firm ke bills hain, isliye delete nahi ho sakti.")

        def go():
            db.x("DELETE FROM firms WHERE id=?", (f["id"],))
            if self.app.firm_id == f["id"]:
                self.app.set_firm(db.val("SELECT MIN(id) FROM firms"))
            self.fill()

        confirm("Delete", "%s delete karein?" % f["name"], go)


# ---------------------------------------------------------------- License screen
class LicScreen(BoxLayout):
    def __init__(self, app, **kw):
        super().__init__(orientation="vertical", **kw)
        self.app = app
        sv, g = scroll_list(8)
        self.add_widget(sv)
        active, exp, left = license_status(app.db)
        if active:
            st = "[b][color=#1e8e4e]PRO ACTIVE[/color][/b]\nKey: %s\nValid till: [b]%s[/b]  (%d din baaki)" % (
                app.db.get("key"), fdate(exp.isoformat()), left)
        elif exp:
            st = "[b][color=#c0392b]PRO EXPIRE ho gaya[/color][/b]  (%s ko)\nRenew ke liye nayi key daalo." % fdate(exp.isoformat())
        else:
            st = "[b][color=#c0392b]FREE VERSION[/color][/b]"
        g.add_widget(Lbl(text=st, size_hint_y=None, height=dp(80), font_size=sp(16)))
        if not active or left <= RENEW_WINDOW_DAYS:
            self.key = TI(hint_text="VPRO-XXXX-XXXX-XXXX", write_tab=False)
            g.add_widget(self.key)
            a = Btn(text="ACTIVATE" if not active else "RENEW (+%d mahine)" % LICENSE_MONTHS, background_color=GREEN, height=dp(50))
            a.bind(on_release=lambda *x: self.activate())
            g.add_widget(a)
            g.add_widget(Lbl(text="Key nahi hai?  Price: [b]%s[/b]" % PRO_PRICE_TEXT, size_hint_y=None, height=dp(30)))
            b = Btn(text="Key Kharido (WhatsApp)", background_color=(.1, .6, .35, 1))
            b.bind(on_release=lambda *x: app.buy())
            g.add_widget(b)
        feats = ("[b]Pro me kya milta hai:[/b]\n- Unlimited bills (6 mahine)\n- GST Tax Invoice (CGST/SGST/IGST), Estimate, Challan\n"
                 "- Inventory & HSN master, stock auto-minus, low-stock alert\n- Warranty & Serial/IMEI tracker\n"
                 "- Parties / Khata udhaar ledger\n- Expenses\n- GSTR-1 + HSN reports\n- 80mm thermal receipt PDF\n"
                 "- Multi-firm\n- CSV export & Backup")
        g.add_widget(Lbl(text=feats, size_hint_y=None, height=dp(260), valign="top"))
        if app.pro and False:
            r = Btn(text="Key hatao (Free par jao)", background_color=GREY)
            r.bind(on_release=lambda *x: confirm("Key", "Pro key hata dein?", app.deactivate))
            g.add_widget(r)

    def activate(self):
        err = activate_license(self.app.db, self.key.text)
        if err:
            return msg("Key Error", err, 330)
        self.app.pro = license_status(self.app.db)[0]
        self.app.refresh_badge()
        msg("Mubarak ho!", "Pro %d mahine ke liye unlock ho gaya!\nGST bill ke liye: Menu > Manage Firms > firm Edit karo > "
                           "Registration = GST Registered + GSTIN daalo." % LICENSE_MONTHS, 330)
        self.app.show("dash")


# ---------------------------------------------------------------- App
MENU = [("dash", "Dashboard", False), ("bill", "Create Bill / POS", False), ("bills", "Bills & Invoices", False),
        ("inv", "Inventory & HSN", True), ("war", "Warranty Tracker", True), ("khata", "Parties / Khata", True),
        ("exp", "Expenses", True), ("rep", "GST & Reports", True), ("firms", "Manage Firms", True),
        ("lic", "Upgrade / Access Key", False)]
SCREENS = {"dash": DashScreen, "bill": BillScreen, "bills": BillsScreen, "inv": InvScreen, "war": WarScreen,
           "khata": KhataScreen, "exp": ExpScreen, "rep": RepScreen, "firms": FirmScreen, "lic": LicScreen}


class VyaparApp(App):
    title = APP_NAME

    def build(self):
        Window.clearcolor = (.96, .96, .98, 1)
        Window.softinput_mode = "below_target"
        self.db = DB(os.path.join(self.user_data_dir, "vyaparbill.db"))
        self.pro = license_status(self.db)[0]
        fid = int(self.db.get("firm", 0) or 0)
        self.firm_id = fid if self.db.val("SELECT 1 FROM firms WHERE id=?", (fid,)) else self.db.val("SELECT MIN(id) FROM firms")
        self.cur = "dash"
        root = BoxLayout(orientation="vertical")
        bar = Panel(bg=(.27, .24, .78, 1), rad=0, size_hint_y=None, height=dp(54), padding=dp(6), spacing=dp(6))
        mb = Btn(text="MENU", size_hint_x=None, width=dp(70), background_color=(1, 1, 1, .25))
        mb.bind(on_release=lambda *a: self.drawer())
        self.ttl = Lbl(text=APP_NAME, color=(1, 1, 1, 1), font_size=sp(17))
        self.badge = Btn(text="", size_hint_x=None, width=dp(70), height=dp(34), pos_hint={"center_y": .5})
        self.badge.bind(on_release=lambda *a: self.show("lic"))
        for w in (mb, self.ttl, self.badge):
            bar.add_widget(w)
        self.body = BoxLayout()
        root.add_widget(bar)
        root.add_widget(self.body)
        self.refresh_badge()
        Window.bind(on_keyboard=self.on_key)
        if platform == "android":
            try:
                from android.permissions import request_permissions, Permission
                request_permissions([Permission.WRITE_EXTERNAL_STORAGE, Permission.READ_EXTERNAL_STORAGE])
            except Exception:
                pass
        Clock.schedule_once(lambda dt: self.show("dash"), 0)
        return root

    # ---- state helpers
    def firm(self):
        return self.db.row("SELECT * FROM firms WHERE id=?", (self.firm_id,))

    def set_firm(self, fid):
        self.firm_id = fid
        self.db.set("firm", fid)

    def refresh_badge(self):
        self.badge.text = "PRO" if self.pro else "FREE"
        self.badge.background_color = GREEN if self.pro else (.85, .45, .1, 1)

    def show(self, name):
        self.pro = license_status(self.db)[0]
        self.refresh_badge()
        if any(m[0] == name and m[2] for m in MENU) and not self.pro:
            return self.upsell(dict((m[0], m[1]) for m in MENU)[name])
        self.cur = name
        self.ttl.text = dict((m[0], m[1]) for m in MENU)[name]
        self.body.clear_widgets()
        self.body.add_widget(SCREENS[name](self))
        gc.collect()

    def edit_bill(self, bid):
        self.cur = "bill"
        self.ttl.text = "Bill Edit"
        self.body.clear_widgets()
        self.body.add_widget(BillScreen(self, edit_bid=bid))
        gc.collect()

    def drawer(self):
        mv = ModalView(size_hint=(.8, 1), anchor_x="left", background="", background_color=(1, 1, 1, 1),
                       overlay_color=(0, 0, 0, .5))
        b = BoxLayout(orientation="vertical", padding=dp(10), spacing=dp(6))
        b.add_widget(Lbl(text="[b]Navigation[/b]\n%s" % self.firm()["name"], size_hint_y=None, height=dp(56), font_size=sp(18)))
        for key, label, locked in MENU:
            t = label + ("   [color=#c0392b][b]PRO[/b][/color]" if (locked and not self.pro) else "")
            bt = Btn(text=t, background_color=(.93, .94, 1, 1) if key != self.cur else (.82, .84, 1, 1), color=(.1, .1, .3, 1))
            bt.bind(on_release=lambda x, k=key: (mv.dismiss(), self.show(k)))
            b.add_widget(bt)
        b.add_widget(Widget())
        mv.add_widget(b)
        mv.open()

    def on_key(self, window, key, *a):
        if key == 27:
            if self.cur != "dash":
                self.show("dash")
                return True
        return False

    def upsell(self, feat=""):
        b = BoxLayout(orientation="vertical", spacing=dp(6))
        b.add_widget(Lbl(text="[b]%s[/b]\nYe PRO feature hai. Unlock karne ke liye Access Key chahiye." % feat, valign="top"))
        k, w, c = Btn(text="Access Key Daalo"), Btn(text="Key Kharido (WhatsApp)", background_color=(.1, .6, .35, 1)), \
            Btn(text="Baad me", background_color=GREY)
        for x in (k, w, c):
            b.add_widget(x)
        p = popup("PRO Feature", b, 360)
        k.bind(on_release=lambda *a: (p.dismiss(), self.show("lic")))
        w.bind(on_release=lambda *a: (p.dismiss(), self.buy()))
        c.bind(on_release=p.dismiss)

    def buy(self):
        open_url("https://wa.me/%s?text=%s" % (SELLER_WHATSAPP, quote("Namaste, mujhe VyaparBill Pro ki Access Key chahiye.")))

    def deactivate(self):
        self.db.set("key", "")
        self.db.set("key_exp", "")
        self.pro = False
        self.refresh_badge()
        self.show("dash")

    def edit_firm(self, f, cb=None, basic=False):
        fields = [("name", "Firm Name", "text")]
        if not basic:
            fields += [("gst_on", "Registration", "spin", ["Non-GST (Cash Memo)", "GST Registered"]),
                       ("gstin", "GSTIN", "text")]
        fields += [("state", "State", "spin", STATES)]
        if not basic:
            fields += [("prefix", "Invoice Prefix", "text")]
        fields += [("phone", "Phone", "text"), ("upi", "UPI ID", "text"), ("address", "Address", "text"),
                   ("terms", "Terms & Conditions", "text")]
        init = dict(f)
        if not f:
            init["state"] = "Delhi"
        if f:
            init["gst_on"] = "GST Registered" if f["gst_on"] else "Non-GST (Cash Memo)"

        def ok(d):
            if not d["name"]:
                msg("Firm", "Naam zaroori hai.")
                return False
            gst_on = 1 if d.get("gst_on", "").startswith("GST") else (f.get("gst_on", 0) if basic else 0)
            if gst_on and not d.get("gstin", f.get("gstin", "")):
                msg("Firm", "GST Registered firm ke liye GSTIN daalo.")
                return False
            v = (d["name"], gst_on, d.get("gstin", f.get("gstin", "")).upper(), d["state"],
                 d.get("prefix", f.get("prefix", "INV")) or "INV", d["phone"], d["upi"], d["address"], d["terms"])
            if f:
                self.db.x("UPDATE firms SET name=?,gst_on=?,gstin=?,state=?,prefix=?,phone=?,upi=?,address=?,terms=? WHERE id=?",
                          v + (f["id"],))
            else:
                self.db.x("INSERT INTO firms(name,gst_on,gstin,state,prefix,phone,upi,address,terms) VALUES(?,?,?,?,?,?,?,?,?)", v)
            if cb:
                cb()
            elif self.cur == "dash":
                self.show("dash")

        form("Firm Details", fields, ok, init)

    # ---- Bill view (app ke andar, hamesha dikhta hai)
    def bill_data(self, bid):
        b = self.db.row("SELECT * FROM bills WHERE id=?", (bid,))
        lines = self.db.q("SELECT * FROM bill_items WHERE bill_id=? ORDER BY id", (bid,))
        return b, lines, json.loads(b["firm_json"])

    def share_bill_text(self, bid):
        try:
            b, lines, firm = self.bill_data(bid)
            pays = self.db.q("SELECT * FROM payments WHERE bill_id=? ORDER BY id", (bid,))
            share_text(bill_text(b, lines, firm, pays))
        except Exception as e:
            msg("Share Error", str(e), 300)

    def payments_popup(self, bid, cb=None):
        """Kisht / jama: kitna mila, kitna baaki, har payment ka record."""
        db = self.db
        b0 = db.row("SELECT * FROM bills WHERE id=?", (bid,))
        if not b0 or b0["kind"] not in SALE:
            return msg("Jama", "Estimate / Challan par payment nahi hoti.", 220)
        box = BoxLayout(orientation="vertical", spacing=dp(6))
        info = Lbl(text="", size_hint_y=None, height=dp(70), valign="top")
        box.add_widget(info)
        box.add_widget(Lbl(text="[b]Payment record (jama)[/b]", size_hint_y=None, height=dp(22), font_size=sp(12)))
        sv, g = scroll_list(2)
        box.add_widget(sv)
        amt = TI(hint_text="Aaj kitne Rs mile?", input_filter="float")
        mode = Sp(text="Cash", values=["Cash", "UPI", "Card", "Bank"], size_hint_x=.35)
        note = TI(hint_text="Note (optional)")
        r1 = BoxLayout(size_hint_y=None, height=dp(42), spacing=dp(4))
        pdt = DateField(value=date.today().isoformat(), size_hint_x=.65)
        r1.add_widget(mode)
        r1.add_widget(pdt)
        full = Btn(text="Poora baaki bharo", background_color=(.1, .5, .6, 1))
        add = Btn(text="JAMA KARO", background_color=GREEN)
        close = Btn(text="Close", background_color=GREY)
        for x in (amt, r1, note, full, add, close):
            box.add_widget(x)
        p = popup("Payment / Jama", box, 3000)

        def render():
            b = db.row("SELECT * FROM bills WHERE id=?", (bid,))
            info.text = "[b]%s[/b]  %s\nTotal Rs %.2f     Mila Rs %.2f\n%s" % (
                b["no"], escape_markup(b["cname"] or "Cash Customer"), b["total"], b["paid"],
                ("[b][color=#c0392b]BAAKI Rs %.2f[/color][/b]" % b["due"]) if b["due"] > 0.005
                else "[b][color=#1e8e4e]POORA PAID[/color][/b]")
            g.clear_widgets()
            for pm in db.q("SELECT * FROM payments WHERE bill_id=? ORDER BY id", (bid,)):
                r = BoxLayout(size_hint_y=None, height=dp(34), spacing=dp(4))
                r.add_widget(Lbl(text="%s  %s  [b]Rs %.2f[/b]  %s" % (pm["d"], pm["mode"], pm["amount"],
                                                                     escape_markup(pm["note"] or "")), font_size=sp(12)))
                x = Btn(text="X", size_hint_x=None, width=dp(36), height=dp(34), background_color=RED)
                x.bind(on_release=lambda i, pid=pm["id"]: confirm(
                    "Payment hatao", "Ye payment entry hata dein?",
                    lambda: (delete_payment(db, pid), render(), cb() if cb else None)))
                r.add_widget(x)
                g.add_widget(r)
            if not g.children:
                g.add_widget(Lbl(text="Abhi koi payment nahi.", size_hint_y=None, height=dp(30), font_size=sp(12)))
            if b["due"] <= 0.005:
                full.disabled = add.disabled = True
            else:
                full.disabled = add.disabled = False

        def do_full(*a):
            b = db.row("SELECT due FROM bills WHERE id=?", (bid,))
            amt.text = fmt(b["due"])

        def do_add(*a):
            err = add_payment(db, bid, amt.text, mode.text, note.text.strip(), pdt.value)
            if err:
                return msg("Payment", err, 260)
            amt.text = ""
            note.text = ""
            render()
            if cb:
                cb()

        full.bind(on_release=do_full)
        add.bind(on_release=do_add)
        close.bind(on_release=p.dismiss)
        render()

    def view_bill(self, bid, thermal=False):
        """Asli bill jaisa preview + PDF save + Print + Jama."""
        if thermal and not self.pro:
            return self.upsell("80mm Thermal Print")
        b, lines, firm = self.bill_data(bid)
        pays = self.db.q("SELECT * FROM payments WHERE bill_id=? ORDER BY id", (bid,))
        E = escape_markup
        sale = b["kind"] in SALE
        gstmode = bool(firm.get("gst_on")) and b["kind"] in ("GST Invoice", "Estimate")
        inter = (b["igst"] or 0) > 0
        title = {"GST Invoice": "TAX INVOICE", "Cash Memo": "CASH MEMO / BILL OF SUPPLY",
                 "Estimate": "ESTIMATE / QUOTATION", "Challan": "DELIVERY CHALLAN"}[b["kind"]]
        paper = Sheet(bg=(1, 1, 1, 1), rad=0, orientation="vertical", size_hint_y=None, padding=dp(8), spacing=dp(0))
        paper.bind(minimum_height=paper.setter("height"))
        fs = sp(10) if thermal else sp(11)

        def line(text, h=18, **k):
            k.setdefault("font_size", fs)
            paper.add_widget(Cell(border=False, text=text, size_hint_y=None, height=dp(h), **k))

        def hrow(cells, h, fills=None):
            r = BoxLayout(size_hint_y=None, height=dp(h))
            for i, (t, w, al) in enumerate(cells):
                r.add_widget(Cell(text=t, size_hint_x=w, halign=al, font_size=sp(10),
                                  fill=(fills[i] if fills else None)))
            paper.add_widget(r)

        line("[b]%s[/b]" % E(firm["name"]), 30, font_size=sp(17), halign="center")
        if firm.get("address"):
            line(E(firm["address"]), 30, halign="center", font_size=sp(10))
        info = []
        if firm.get("phone"):
            info.append("Ph: " + firm["phone"])
        if firm.get("gst_on") and firm.get("gstin"):
            info.append("GSTIN: " + firm["gstin"])
        if info:
            line(E("   ".join(info)), 18, halign="center", font_size=sp(10))
        paper.add_widget(Cell(text="[b]%s[/b]" % title, size_hint_y=None, height=dp(28), halign="center",
                              font_size=sp(13), fill=(.88, .9, 1, 1)))
        left = "[b]Bill To:[/b] %s" % E(b["cname"] or "Cash Customer")
        for k, lbl in (("cphone", "Phone"), ("cgstin", "GSTIN"), ("caddr", "Address")):
            if b.get(k):
                left += "\n%s: %s" % (lbl, E(b[k]))
        right = "[b]No:[/b] %s\n[b]Date:[/b] %s" % (E(b["no"]), b["d"])
        if b.get("cstate") and gstmode:
            right += "\nPlace of Supply:\n%s" % E(b["cstate"])
        ir = BoxLayout(size_hint_y=None, height=dp(78))
        ir.add_widget(Cell(text=left, size_hint_x=.6, font_size=sp(10), valign="top"))
        ir.add_widget(Cell(text=right, size_hint_x=.4, font_size=sp(10), valign="top"))
        paper.add_widget(ir)
        G = (.92, .92, .94, 1)
        if thermal:
            cols = [("Item", .46, "left"), ("Qty", .16, "center"), ("Rate", .18, "right"), ("Amount", .20, "right")]
        else:
            cols = [("#", .06, "center"), ("Item", .32, "left"), ("Qty", .11, "center"), ("Rate", .15, "right"),
                    ("Disc%", .09, "center"), ("GST%", .09, "center"), ("Amount", .18, "right")]
        hrow([("[b]%s[/b]" % c[0], c[1], c[2]) for c in cols], 24, [G] * len(cols))
        for i, l in enumerate(lines, 1):
            ex = []
            if l.get("hsn") and not thermal:
                ex.append("HSN %s" % l["hsn"])
            if l.get("serial"):
                ex.append("S/N %s" % l["serial"])
            if l.get("warranty"):
                try:
                    till = add_months(date.fromisoformat(b["d"]), int(l["warranty"])).strftime("%d-%m-%Y")
                except Exception:
                    till = "-"
                ex.append("Warranty %d M (till %s)" % (int(l["warranty"]), till))
            name = E(l["name"]) + (("\n[size=9sp][color=#555555]%s[/color][/size]" % E(" | ".join(ex))) if ex else "")
            qty = "%s %s" % (fmt(l["qty"]), E(l.get("unit", "")))
            if thermal:
                vals = [name, qty, "%.2f" % l["rate"], "[b]%.2f[/b]" % l["amount"]]
            else:
                vals = [str(i), name, qty, "%.2f" % l["rate"], fmt(l["disc"]) if l["disc"] else "-",
                        fmt(l["gst"]) if gstmode else "-", "[b]%.2f[/b]" % l["amount"]]
            hrow([(v, c[1], c[2]) for v, c in zip(vals, cols)], 46 if ex else 30)
        rows = []
        if gstmode:
            rows.append(("Taxable Value", "%.2f" % b["taxable"]))
            if inter:
                rows.append(("IGST", "%.2f" % b["igst"]))
            else:
                rows.append(("CGST", "%.2f" % b["cgst"]))
                rows.append(("SGST", "%.2f" % b["sgst"]))
        if b["extra"]:
            rows.append(("Extra Charges", "%.2f" % b["extra"]))
        if b["roundoff"]:
            rows.append(("Round Off", "%.2f" % b["roundoff"]))
        rows.append(("[b]GRAND TOTAL[/b]", "[b]Rs %.2f[/b]" % b["total"]))
        tb = BoxLayout(size_hint_y=None, height=dp(max(58, 22 * len(rows))))
        tb.add_widget(Cell(text="[b]Amount in words:[/b]\n[i]%s[/i]" % inr_words(b["total"]), size_hint_x=.5,
                           font_size=sp(10), valign="top"))
        rb = BoxLayout(orientation="vertical", size_hint_x=.5)
        for a_, v_ in rows:
            rr = BoxLayout()
            rr.add_widget(Cell(text=a_, halign="right", size_hint_x=.55, font_size=sp(10)))
            rr.add_widget(Cell(text=v_, halign="right", size_hint_x=.45, font_size=sp(10)))
            rb.add_widget(rr)
        tb.add_widget(rb)
        paper.add_widget(tb)
        if sale:
            paper.add_widget(Widget(size_hint_y=None, height=dp(8)))
            paper.add_widget(Cell(text="[b]PAYMENT RECORD (Jama / Kisht)[/b]", size_hint_y=None, height=dp(24),
                                  halign="center", font_size=sp(11), fill=(1, .96, .8, 1)))
            hrow([("[b]Date[/b]", .28, "left"), ("[b]Mode[/b]", .2, "left"), ("[b]Note[/b]", .27, "left"),
                  ("[b]Amount[/b]", .25, "right")], 22, [G] * 4)
            for p_ in pays:
                hrow([(p_["d"], .28, "left"), (E(p_["mode"]), .2, "left"), (E(p_["note"] or ""), .27, "left"),
                      ("%.2f" % p_["amount"], .25, "right")], 22)
            if not pays:
                hrow([("Abhi koi payment nahi", 1, "left")], 22)
            hrow([("[b]Total Mila[/b]", .75, "right"), ("[b]Rs %.2f[/b]" % b["paid"], .25, "right")], 24)
            if b["due"] > 0.005:
                hrow([("[b][color=#c0392b]BAAKI (Remaining)[/color][/b]", .6, "right"),
                      ("[b][color=#c0392b]Rs %.2f[/color][/b]" % b["due"], .4, "right")], 30, [(1, .88, .88, 1)] * 2)
            else:
                hrow([("[b][color=#1e8e4e]POORA PAID[/color][/b]", 1, "center")], 28, [(.88, 1, .9, 1)])
            if b.get("refund"):
                hrow([("Change wapas diya", .75, "right"), ("%.2f" % b["refund"], .25, "right")], 22)
        paper.add_widget(Widget(size_hint_y=None, height=dp(6)))
        if firm.get("upi"):
            line("UPI: %s" % E(firm["upi"]), 18, font_size=sp(10))
        line(E(firm.get("terms") or "Thank you! Visit again."), 32, font_size=sp(9))
        line("[b]For %s[/b]\n\nAuthorised Signatory" % E(firm["name"]), 52, halign="right", font_size=sp(10))
        sv = ScrollView()
        sv.add_widget(paper)
        box = BoxLayout(orientation="vertical", spacing=dp(6))
        box.add_widget(sv)
        r1 = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(6))
        r2 = BoxLayout(size_hint_y=None, height=dp(44), spacing=dp(6))
        b_pdf = Btn(text="PDF Save")
        b_prn = Btn(text="Print", background_color=(.1, .5, .6, 1))
        b_shr = Btn(text="Share", background_color=GREEN)
        b_jma = Btn(text="Jama +", background_color=(.85, .45, .1, 1))
        b_mm = Btn(text="A4" if thermal else "80mm" + ("" if self.pro else " (PRO)"), background_color=(.4, .4, .6, 1))
        b_cls = Btn(text="Close", background_color=GREY)
        for x in (b_pdf, b_prn, b_shr):
            r1.add_widget(x)
        for x in (b_jma, b_mm, b_cls):
            r2.add_widget(x)
        box.add_widget(r1)
        box.add_widget(r2)
        p = popup(("80mm  " if thermal else "A4  ") + b["no"], box, 3000, w=.97)
        b_pdf.bind(on_release=lambda *a: self.save_pdf(bid, thermal))
        b_prn.bind(on_release=lambda *a: self.print_bill(bid, thermal))
        b_shr.bind(on_release=lambda *a: self.share_bill_text(bid))
        b_jma.bind(on_release=lambda *a: self.payments_popup(bid, lambda: (p.dismiss(), self.view_bill(bid, thermal))))
        b_mm.bind(on_release=lambda *a: (p.dismiss(), self.view_bill(bid, not thermal)))
        b_cls.bind(on_release=p.dismiss)

    def save_pdf(self, bid, thermal=False):
        if thermal and not self.pro:
            return self.upsell("80mm Thermal Print")
        try:
            path = self.pdf(bid, thermal)
        except Exception as e:
            return msg("PDF Error", str(e), 300)
        box = BoxLayout(orientation="vertical", spacing=dp(6))
        box.add_widget(Lbl(text="[b]PDF save ho gayi![/b]\n%s" % escape_markup(path), valign="top"))
        o = Btn(text="PDF Kholo")
        c = Btn(text="OK", background_color=GREY)
        box.add_widget(o)
        box.add_widget(c)
        pp = popup("PDF Save", box, 330)

        def opn(*a):
            try:
                open_file(path)
            except Exception as e:
                msg("PDF", "Viewer nahi mila. File yahan hai:\n%s\n(%s)" % (path, e), 320)

        o.bind(on_release=opn)
        c.bind(on_release=pp.dismiss)

    def print_bill(self, bid, thermal=False):
        if thermal and not self.pro:
            return self.upsell("80mm Thermal Print")
        try:
            b, lines, firm = self.bill_data(bid)
            pays = self.db.q("SELECT * FROM payments WHERE bill_id=? ORDER BY id", (bid,))
            android_print(bill_html(b, lines, firm, pays, thermal), "Bill " + b["no"])
        except Exception as e:
            msg("Print", "Seedha print nahi ho paya.\n(%s)\n\nPDF Save karke PDF viewer ke menu se Print karo." % e, 340)

    # ---- PDF
    def pdf(self, bid, thermal=False):
        b = self.db.row("SELECT * FROM bills WHERE id=?", (bid,))
        lines = self.db.q("SELECT * FROM bill_items WHERE bill_id=? ORDER BY id", (bid,))
        path = os.path.join(out_dir(), re.sub(r"[^A-Za-z0-9_-]", "_", b["no"]) + ("_80mm" if thermal else "_A4") + ".pdf")
        pays = self.db.q("SELECT * FROM payments WHERE bill_id=? ORDER BY id", (bid,))
        return make_pdf(b, lines, json.loads(b["firm_json"]), path, thermal, pays)

    def show_pdf(self, bid, thermal=False, share=False):
        if thermal and not self.pro:
            return self.upsell("80mm Thermal Print")
        try:
            p = self.pdf(bid, thermal)
        except Exception as e:
            return msg("PDF Error", str(e), 300)
        try:
            open_file(p, share=share)
        except Exception as e:
            msg("PDF save ho gayi", "File yahan hai:\n%s\n\n(Open nahi hui: %s)" % (p, e), 320)


if __name__ == "__main__":
    VyaparApp().run()
