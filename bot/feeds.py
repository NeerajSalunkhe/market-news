"""Step 2 of a run: reads all feeds and gives back only what is new."""
import html, re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from .util import IST, at, iso, key, log, plain, why


def site_of(url, sites, fallback):
    host = urlsplit(url).netloc.lower()
    for part, name in sites.items():
        if host == part or host.endswith("." + part):
            return name
    return host.replace("www.", "") or fallback


def when_of(text, now):
    """Time of a feed line. Without a time of day it counts from the moment when we first see it."""
    text = (text or "").strip()
    try:
        t = parsedate_to_datetime(text)
        t = t if t.tzinfo else t.replace(tzinfo=IST)
    except (TypeError, ValueError, IndexError):
        t = None
        for f in ("%d %b, %Y %z", "%B %d, %Y", "%Y-%m-%dT%H:%M:%S%z"):
            try:
                t = datetime.strptime(text, f)
                break
            except ValueError:
                pass
        if t is None:
            return now
        if f != "%Y-%m-%dT%H:%M:%S%z":
            return now if t.date() == now.astimezone(IST).date() else t.replace(hour=18, tzinfo=IST)
    return min(t, now)


def rss(text, now):
    out = []
    for it in ET.fromstring(text.strip().lstrip("\ufeff").encode("utf8")).iter():
        if it.tag.split("}")[-1] not in ("item", "entry"):
            continue
        d = {}
        for c in it:
            n = c.tag.split("}")[-1]
            d.setdefault(n, (c.text or c.get("href") or "").strip())
        out.append({"title": plain(d.get("title", "")), "text": plain(html.unescape(d.get("description") or d.get("summary") or ""))[:220],
                    "url": d.get("link", ""), "when": when_of(d.get("pubDate") or d.get("updated") or d.get("published") or d.get("date"), now)})
    return out


def rbi(page, now):
    out = []
    for m in re.finditer(r'href="(/press-releases/[^"]+-\d{4,})"[^>]*>(.*?)</a>', page, re.S):
        t = plain(m[2])
        d = re.match(r"([A-Z][a-z]+ \d{1,2}, \d{4}),?\s*(.+)", t)
        if d:
            out.append({"title": d[2], "text": "", "url": "https://www.rbi.org.in" + m[1], "when": when_of(d[1], now)})
    return out


def pib(page, now):
    out = []
    for m in re.finditer(r"<a\b([^>]*PRID=(\d+)[^>]*)>(.*?)</a>", page, re.S | re.I):
        t = re.search(r"title='([^']{15,})'|title=\"([^\"]{15,})\"", m[1])
        title = html.unescape(t[1] or t[2]) if t else plain(m[3])
        if len(title) > 15 and not re.search(r"[\u0900-\u097F]", title):
            out.append({"title": re.sub(r"\s+", " ", title).strip(), "text": "", "url": "https://www.pib.gov.in/PressReleasePage.aspx?PRID=" + m[2], "when": now})
    return out


READ = {"rss": rss, "rbi": rbi, "pib": pib}


def read_all(net, sources, state, now):
    """Gives all lines of all feeds. Remembers for each source since when it fails."""
    def one(f):
        for turn in (1, 2):
            try:
                page = net.text(f["url"])
                items = READ[f["kind"]](page, now)
                if not items and not (f["kind"] == "pib" and "No Release Found" in page):  # PIB shows only today: empty after midnight is fine
                    raise ValueError("empty")
                return f, items, None
            except Exception as e:  # a broken feed must never stop the run
                err = why(e)
                if turn == 1:
                    net.sleep(2)
        return f, [], err
    out = []
    with ThreadPoolExecutor(6) as ex:
        for f, items, err in ex.map(one, sources["feeds"]):
            s = state["sources"].setdefault(f["name"], {})
            if err:
                s.setdefault("fails_since", iso(now))
                s["error"] = err
                log("source failed:", f["name"], err)
            else:
                s.pop("fails_since", None); s.pop("error", None)
                s["ok"] = iso(now)
            for i in items:
                i.update(feed=f["name"], official=bool(f.get("official")), site=f["name"] if f.get("official") else site_of(i["url"], sources["sites"], f["name"]))
                if i["title"]:
                    out.append(i)
    return out


def only_new(items, state, now):
    """What was not seen before. After a missed run this is everything since the last good run."""
    last = at(state["last_good"]) if state.get("last_good") else now - timedelta(hours=12)
    out, seen = [], state["seen"]
    for i in items:
        k1, k2 = key(i["url"].split("?utm")[0].split("#")[0]), key(i["site"] + i["title"].lower())  # the same headline on another site is a second source
        known = k1 in seen or k2 in seen
        seen[k1] = seen[k2] = now.date().isoformat()
        if not known and i["when"] >= last - timedelta(hours=12):
            i["k"] = k2
            out.append(i)
    return out
