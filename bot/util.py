"""Small helpers: time, internet, log without keys, numbers in texts."""
import gzip, hashlib, html, json, os, re, sys, time, urllib.error, urllib.request
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

IST, LA = ZoneInfo("Asia/Kolkata"), ZoneInfo("America/Los_Angeles")
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SECRET_NAMES = ["GEMINI_API_KEY", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_IDS", "HEALTHCHECK_URL", "BLS_API_KEY", "GITHUB_TOKEN", "CONTACT_EMAIL"]


def load(name):
    with open(os.path.join(HERE, name), encoding="utf8") as f:
        return json.load(f)


def hide(text):
    """No key may stand in a log of a public project."""
    for n in SECRET_NAMES:
        for v in re.split(r"[,\s]+", os.environ.get(n, "")):
            if len(v) > 5:
                text = text.replace(v, "***")
    return text


def log(*a):
    print(hide(" ".join(str(x) for x in a)), flush=True)


def iso(t):
    return t.astimezone(IST).replace(microsecond=0).isoformat()


def at(text):
    return datetime.fromisoformat(text)


def key(text):
    return hashlib.sha1(text.encode("utf8")).hexdigest()[:12]


class Net:
    """All calls to the internet. The tests use a copy that reads saved files."""
    def __init__(self, program_name):
        self.name = program_name

    def get(self, url, data=None, headers=None, timeout=25, method=None):
        h = {"User-Agent": self.name, "Accept-Encoding": "gzip"}
        h.update(headers or {})
        if isinstance(data, (dict, list)):
            data = json.dumps(data).encode("utf8")
            h["Content-Type"] = "application/json"
        r = urllib.request.Request(url, data=data, headers=h, method=method)
        with urllib.request.urlopen(r, timeout=timeout) as a:
            b = a.read(20_000_000)
            return gzip.decompress(b) if a.headers.get("Content-Encoding") == "gzip" else b

    def text(self, url, **k):
        return self.get(url, **k).decode("utf8", "replace")

    def sleep(self, seconds):
        time.sleep(seconds)

    def now(self):
        return datetime.now(timezone.utc)


def why(e):
    """Short text of an error, without an address (it can hold a key)."""
    return f"HTTP {e.code}" if isinstance(e, urllib.error.HTTPError) else type(e).__name__


def plain(page):
    """Text of an HTML page."""
    page = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.S | re.I)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page))).strip()


def indian(n):
    """250000 → 2,50,000"""
    s = str(int(round(abs(n))))
    head, tail = s[:-3], s[-3:]
    if head:
        tail = re.sub(r"(?<=\d)(?=(\d\d)+$)", ",", head) + "," + tail
    return tail


def short(n):
    """6.0 → 6, 6.17 → 6.17"""
    return f"{n:.2f}".rstrip("0").rstrip(".")


def western(text):
    return text.translate(str.maketrans("०१२३४५६७८९", "0123456789"))


def forms(text):
    """Each number of a text in all its forms: 50 basis points = 0.5, 1.5 lakh = 150000, 150K = 150000."""
    t, out = western(text).replace("\u00bd", ".5").replace("\u00bc", ".25").replace("\u00be", ".75"), []
    for m in re.finditer(r"\d[\d,]*(?:\.\d+)?|(?<![\d.])\.\d+", t):
        n = float(m[0].rstrip(",").replace(",", ""))
        rest, f = t[m.end():m.end() + 14].lower(), {n}
        for word, by in ((r"[\s-]*(basis|bps|bp\b|बेसिस)", 0.01), (r"\s*(lakh crore|लाख कोटी)", 1e5), (r"\s*(lakh|lac\b|लाख)", 1e5), (r"\s*(k\b|thousand|हजार)", 1e3),
                         (r"\s*(mn\b|million|m\b)", 1e6), (r"\s*(bn\b|billion)", 1e9), (r"\s*(crore|cr\b|कोटी)", 1e7)):
            if re.match(word, rest):
                f.add(round(n * by, 4))
        out.append(f)
    return out


def numbers(text):
    return set().union(*forms(text)) if re.search(r"\d", western(text)) else set()


def percents(text):
    return [float(x.replace(",", "")) for x in re.findall(r"(\d[\d,]*(?:\.\d+)?)\s*(?:%|per ?cent\b|pc\b)", text, re.I)]
