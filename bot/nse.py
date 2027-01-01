"""Evening check with the official NSE file: big moves of single shares, of the Nifty and of gold."""
import csv, io, re, zipfile
from datetime import date, datetime, timedelta

ACTION = re.compile(r"BONUS|SPL?I?T|FV ?SPLT|DEMER|SCHEME|ARRANG|RIGHTS|CONSOL|SPIN|REDUC", re.I)
COMMON = {"the", "india", "indian", "bharat", "global", "national", "new", "tata", "adani", "reliance", "hdfc", "icici", "bajaj", "sbi", "jsw", "aditya", "birla", "mahindra", "godrej", "united", "general", "power",
          "sun", "state", "bank", "gujarat", "punjab", "south", "central", "union", "star", "oil", "steel", "gold", "first", "max", "premier", "shree", "shri", "sri", "jain", "future", "sky", "city", "royal", "asian"}


def rows(text):
    return [{k.strip(): (v or "").strip() for k, v in r.items() if k} for r in csv.DictReader(io.StringIO(text))]


def num(s):
    try:
        return float(s.replace(",", ""))
    except ValueError:
        return 0.0


def unpack(b):
    """Finds the files by their first letters, because NSE may change the date in the names."""
    z, out = zipfile.ZipFile(io.BytesIO(b)), {}
    for n in z.namelist():
        base = n.split("/")[-1].lower()
        for p in ("pd", "bc", "an", "mcap"):
            if re.match(p + r"\d", base):
                out[p] = z.read(n).decode("latin1")
    return out


def nice_name(security, symbol, names):
    """"CUPID LIMITED" → "Cupid". Names from the list of companies are already written well."""
    if symbol in names:
        return names[symbol]
    s = re.sub(r"\b(LIMITED|LTD|LIMITE|LIMIT|LIMI|LIM|LI|LT|L)\.?$", "", security.strip(), flags=re.I)
    s = re.sub(r"[\s.(&,-]+$", "", re.sub(r"\s+", " ", s)).strip()
    if s.isupper():
        s = " ".join(w if re.fullmatch(r"[A-Z]{1,4}", w) and not re.search(r"[AEIOUY]", w) else w.capitalize() for w in s.split())
    return s or symbol


def finder(name, symbol):
    """Pattern that finds a company in a headline."""
    w = [x for x in re.findall(r"[A-Za-z0-9&']+", name)]
    n = 1 if w and len(w[0]) > 3 and w[0].lower() not in COMMON else 2
    parts = [re.escape(" ".join(w[:n]))] if w and (n <= len(w) or len(w[0]) > 3) else []
    if len(symbol) > 4 and symbol.lower() not in COMMON:
        parts.append(re.escape(symbol))
    return re.compile(r"(?<!\w)(" + "|".join(parts) + r")(?!\w)", re.I) if parts else None


class Day:
    """One trading day from the NSE file."""
    def __init__(self, files, names):
        self.shares, self.nifty, self.gold, self.day = {}, None, None, None
        listed = {r["Symbol"]: num(r.get("Market Cap(Rs.)", "")) for r in rows(files["mcap"])} if "mcap" in files else {}
        for r in rows(files["pd"]):
            prev, close = num(r["PREV_CL_PR"]), num(r["CLOSE_PRICE"])
            if r["MKT"] == "Y":
                if r["SECURITY"].lower() == "nifty 50" and not self.nifty and prev:
                    self.nifty = (prev, close)
            elif r["SYMBOL"] == "GOLDBEES" and prev:
                self.gold = (prev, close)
            elif r["SERIES"] in ("EQ", "BE", "BZ") and prev and close and (not listed or r["SYMBOL"] in listed):  # funds are not in the list of companies
                self.shares[r["SYMBOL"]] = {"symbol": r["SYMBOL"], "name": nice_name(r["SECURITY"], r["SYMBOL"], names), "prev": prev, "open": num(r["OPEN_PRICE"]), "close": close,
                                            "crore": num(r["NET_TRDVAL"]) / 1e7, "nifty": r["IND_SEC"] == "Y", "mark": r["CORP_IND"], "cap": listed.get(r["SYMBOL"], 0)}
        self.actions = {}
        for r in rows(files.get("bc", "")):
            if r.get("SYMBOL") and ACTION.search(r.get("PURPOSE", "")):
                self.actions.setdefault(r["SYMBOL"], []).append([r["EX_DT"], r["PURPOSE"]])
        self.said = {}
        for l in files.get("an", "").splitlines():
            m = re.match(r"(.+?) ([A-Z0-9&-]+) : (.+)$", l)
            if m and not re.search(r"trading window|certificate under|regulation 74|newspaper|loss of (share )?cert|analysts/institutional|investor meet", m[3], re.I):
                self.said.setdefault(m[2], []).append(re.sub(r"\s+", " ", m[3])[:500])

    def check(self):
        """A file with half of the lines must not be used."""
        return len(self.shares) > 1500 and sum(s["nifty"] for s in self.shares.values()) == 50 and self.nifty


def percent(a, b):
    return round((b / a - 1) * 100, 2)


def corporate(s, day, known):
    """Bonus, split, demerger … on this day: the price falls, but nobody lost money. Gives the reason or None."""
    for ex, purpose in known.get(s["symbol"], []):
        if ex == day:
            return purpose
    if s["mark"] and not re.fullmatch(r"XD|XI", s["mark"]):
        return "mark " + s["mark"]
    if s["open"] and abs(s["open"] / s["prev"] - 1) > 0.35:
        return "price jumped overnight by more than 35%, no reason in the NSE file"
    return None


def big_moves(d, day, known, limits):
    """Shares over the limits, most important first. Second list: left out because of a bonus or split."""
    good, left = [], []
    for s in d.shares.values():
        p = percent(s["prev"], s["close"])
        if abs(p) >= limits["nifty_share_percent" if s["nifty"] else "share_percent"] and s["crore"] >= limits["share_traded_crore"]:
            c = corporate(s, day, known)
            (left if c else good).append({**s, "percent": p, **({"why": c} if c else {})})
    good.sort(key=lambda s: (not s["nifty"], -s["crore"]))
    return good, left
