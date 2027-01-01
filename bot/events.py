"""News with a fixed date: dates, expected numbers, official results and their cards."""
import html, io, json, re
from collections import Counter
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo
from . import feeds
from .util import IST, at, indian, iso, log, plain, short, why, numbers

MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
MON = {m[:3]: i + 1 for i, m in enumerate(MONTHS)}


# ---------- dates ----------

def dates_of(ev, cfg, state):
    return sorted(set(state["dates"].get(ev) or cfg[ev]["dates"]))


def moment(ev, day, cfg):
    """Time of an event in India. Its own time zone takes care of summer time."""
    h, m = map(int, cfg[ev]["time"].split(":"))
    return datetime.combine(date.fromisoformat(day), datetime.min.time().replace(hour=h, minute=m), ZoneInfo(cfg[ev]["tz"])).astimezone(IST)


def all_events(cfg, state):
    out = [(ev, d, moment(ev, d, cfg)) for ev in cfg if ev != "about" for d in dates_of(ev, cfg, state)]
    return sorted(out, key=lambda x: x[2])


def coming(cfg, state, now, days):
    """Events of the next days, and passed ones that still wait for their number (at most 24 hours)."""
    return [e for e in all_events(cfg, state) if f"{e[0]}-{e[1]}" not in state["results"] and now - timedelta(hours=24) < e[2] <= now + timedelta(days=days)]


def read_fed_dates(page):
    out = {}
    for m in re.finditer(r"(20\d\d) FOMC Meetings(.*?)(?=20\d\d FOMC Meetings|$)", page, re.S):
        days = []
        for mo, d in re.findall(r"fomc-meeting__month[^>]*>\s*<strong>([^<]+)</strong>.*?fomc-meeting__date[^>]*>([^<]+)<", m[2], re.S):
            if re.search(r"unscheduled|notation", d, re.I):
                continue
            last = re.findall(r"\d+", d)[-1]
            days.append(date(int(m[1]), MON[mo.split("/")[-1].strip().lower()[:3]], int(last)).isoformat())
        out[m[1]] = days
    return sorted(d for y in out.values() for d in y)


def read_bls_dates(page):
    t = plain(page)
    return sorted({date(int(y), MON[m[:3].lower()], int(d)).isoformat() for m, d, y in re.findall(r"([A-Z][a-z]{2})[a-z]*\.? (\d{1,2}), (20\d\d)\s+0?8:30", t)})


def read_nyfed_month(page, year, month):
    """New York Fed calendar: which day has the jobs report and the price report."""
    t = plain(page)
    m = re.search(r"PREVIOUS MONTH " + MONTHS[month - 1].title() + rf" {year} NEXT MONTH(.*?)Key:", t, re.S)
    out = {}
    if m:
        part = re.split(r"(?<![\d:(])\b(\d\d)\b(?![:)\d])", m[1])
        for d, what in zip(part[1::2], part[2::2]):
            for ev, name in (("us_jobs", "Employment Situation"), ("us_cpi", "Consumer Price Index")):
                if name in what:
                    out[ev] = date(year, month, int(d)).isoformat()
    return out


def read_rbi_dates(text):
    """"April 5, 6 and 8, 2027" or "April 5 to 7, 2027" → last day. Works with or without the year behind each date."""
    out, years = [], re.findall(r"20\d\d", text)
    for m in re.finditer(r"(" + "|".join(x.title() for x in MONTHS) + r") (\d{1,2}(?:(?:\s*(?:,|and|to|-|–|&)\s*)+\d{1,2}(?!\d))+)(?:,? *(20\d\d))?", text):
        y = int(m[3]) if m[3] else None
        if y is None:
            f = re.search(r"(20\d\d)-(\d\d)", text)
            if not f:
                continue
            y = int(f[1]) + (1 if MON[m[1][:3].lower()] < 4 else 0)
        out.append(date(y, MON[m[1][:3].lower()], int(re.findall(r"\d+", m[2])[-1])).isoformat())
    return sorted(set(out))


def read_mospi_dates(text):
    """Release calendar of MoSPI: lines like "7thJan First Advance Estimates of GDP"."""
    out = {"in_cpi": [], "in_gdp": []}
    y = re.search(r"CALENDAR \((20\d\d)-", text)
    if not y:
        return out
    t = re.sub(r"\s+", " ", re.sub(r"https?://\S+(\s+\S*[=&%]\S*)*", " ", text))
    parts = re.split(r"(\d{1,2})\s*(?:st|nd|rd|th)\s*([A-Z][a-z]{2})[a-z]*\b", t)
    for d, mo, what in zip(parts[1::3], parts[2::3], parts[3::3]):
        n = MON.get(mo.lower())
        if not n or re.match(r"[^A-Za-z]*(20\d\d)?\s*(Released|,)", what) and "Index" not in what[:60]:
            continue
        what = re.split(r"Released on", what)[0]
        day = date(int(y[1]) + (n < 4), n, int(d)).isoformat()
        if "Consumer Price Index" in what:
            out["in_cpi"].append(day)
        if re.search(r"Estimates of\s+(GDP|Gross Domestic Product)", what):
            out["in_gdp"].append(day)
    return {k: sorted(set(v)) for k, v in out.items()}


def merge_dates(ev, official, cfg, state, now, tell):
    """Puts official dates in place of ours. Only future dates change."""
    today = now.astimezone(IST).date().isoformat()
    ours, new = dates_of(ev, cfg, state), list(dates_of(ev, cfg, state))
    for d in official:
        if d < today or d in new:
            continue
        near = [o for o in new if o >= today and o not in official and abs((date.fromisoformat(o) - date.fromisoformat(d)).days) <= 20]
        if near:
            new.remove(near[0])
            tell(f"date-{ev}-{d}", f"Date changed: {ev} is on {d}, not on {near[0]}. The official date is now used.")
        new.append(d)
    if sorted(new) != ours:
        state["dates"][ev] = sorted(new)


def weekly_dates(net, sources, cfg, state, now, tell):
    """Reads the official calendars again. A page that does not answer changes nothing."""
    p, bad = sources["pages"], []

    def step(name, f):
        try:
            f()
        except Exception as e:
            bad.append(name)
            log("dates not read:", name, why(e))

    def fed():
        d = read_fed_dates(net.text(p["fed_dates"]))
        year = str(now.year)
        if len([x for x in d if x[:4] == year]) != cfg["fed"]["per_year"]:
            tell("count-fed", f"Fed: the official page shows {len([x for x in d if x[:4] == year])} meetings for {year}, {cfg['fed']['per_year']} are normal. Please check.")
        merge_dates("fed", d, cfg, state, now, tell)

    def us():
        try:
            for ev, u in (("us_jobs", "bls_jobs_dates"), ("us_cpi", "bls_cpi_dates")):
                d = read_bls_dates(net.text(p[u]))
                if not d:
                    raise ValueError("empty")
                merge_dates(ev, d, cfg, state, now, tell)
        except Exception as e:
            log("BLS pages not open to programs, using the New York Fed calendar:", why(e))
            for i in range(3):
                y, m = now.year + (now.month - 1 + i) // 12, (now.month - 1 + i) % 12 + 1
                found = read_nyfed_month(net.text(p["us_dates"].format(mon=MONTHS[m - 1][:3], yy=str(y)[2:])), y, m)
                for ev, d in found.items():
                    merge_dates(ev, [d], cfg, state, now, tell)

    def mospi():
        from pypdf import PdfReader
        a = json.loads(net.text(p["mospi_calendar"]))
        u = re.search(r'uploads/[^"\\]+\.pdf', json.dumps(a).replace("\\/", "/"))[0]
        b = net.get(p["mospi_site"] + u.replace(" ", "%20"), timeout=60)
        d = read_mospi_dates("\n".join(x.extract_text() for x in PdfReader(io.BytesIO(b)).pages))
        if not d["in_cpi"]:
            raise ValueError("no dates found")
        today = now.astimezone(IST).date()
        for ev, days in d.items():
            # a planned Saturday or Sunday date moves to the next working day
            fixed = []
            for x in days:
                x = date.fromisoformat(x)
                while x.weekday() > 4:
                    x += timedelta(days=1)
                fixed.append(x.isoformat())
            merge_dates(ev, [x for x in fixed if x >= today.isoformat()], cfg, state, now, tell)

    step("Fed", fed); step("US", us); step("MoSPI", mospi)
    if bad:
        tell("dates-" + "-".join(bad), "Could not read the official dates of: " + ", ".join(bad) + ". The old dates stay.")
    check_dates(cfg, state, now, tell)
    return not bad


def check_dates(cfg, state, now, tell):
    """Is a next date missing? Is the number of dates in this year right?"""
    today, year, missing = now.astimezone(IST).date().isoformat(), str(now.astimezone(IST).year), []
    for ev, c in cfg.items():
        if ev == "about" or today <= c.get("next_list", ""):
            continue
        d = dates_of(ev, cfg, state)
        if not [x for x in d if x >= today]:
            missing.append(ev)
            tell("missing-" + ev, f"The next date of {ev} is missing. The program searches for it every day. Official page: {c['source']['url']}")
        n = len([x for x in d if x[:4] == year])
        if n and "next_list" not in c and n != c["per_year"]:
            tell("count-" + ev, f"{ev}: {n} dates in {year}, {c['per_year']} are normal. Please check.")
    return missing


def rbi_list(net, item, cfg, state, now, tell):
    """The RBI has published its meeting dates."""
    d = read_rbi_dates(plain(net.text(item["url"])))
    if d:
        merge_dates("rbi", d, cfg, state, now, tell)
        tell("rbi-list", "New RBI meeting dates: " + ", ".join(d))


# ---------- expected number ----------

def next_for_expected(ev, cfg, state, now, days):
    """The event that a headline with "expected" can belong to."""
    for e, d, t in all_events(cfg, state):
        if e == ev and now < t <= now + timedelta(days=days):
            return f"{e}-{d}"
    return None


def good_expected(x, text, ev):
    """The number must stand in the headline itself. Interest rates: the change in points."""
    n = x["number"]
    if ev in ("fed", "rbi"):
        if x["kind"] != "change" or abs(n) > 1:
            return False
        low = text.lower()
        if n == 0:
            return bool(re.search(r"unchanged|hold|pause|status quo|no change|steady|keep", low))
        word = r"hike|raise|increase|up" if n > 0 else r"cut|reduc|lower|trim|slash"
        return bool(re.search(word, low)) and abs(n) in numbers(text)
    if ev == "us_jobs":
        return x["kind"] == "month" and abs(n) < 2e6 and abs(n) in numbers(text)
    return x["kind"] in ("month", "year", "quarter") and abs(n) < 30 and abs(n) in numbers(text)


def expected_of(key, kind, state):
    """Number that most sites name; if equal, the newest."""
    xs = [x for x in state["expected"].get(key, []) if x["kind"] == kind]
    if not xs:
        return None
    c = Counter(x["number"] for x in xs)
    best = max(xs, key=lambda x: (c[x["number"]], x["when"]))
    return best


def kinds_of(ev, day, cfg):
    return {"us_jobs": ["month"], "us_cpi": ["year", "month"], "in_cpi": ["year"], "fed": ["change"], "rbi": ["change"],
            "in_gdp": [cfg["in_gdp"].get("kinds", {}).get(day, "quarter")], "budget": []}[ev]


def last_of(ev, cfg, state):
    return {**cfg[ev]["last"], **state["last"].get(ev, {})}


def basis(ev, day, cfg, state):
    """What the new number is compared with: (kind, number, expected?, source)."""
    for k in kinds_of(ev, day, cfg):
        x = expected_of(f"{ev}-{day}", k, state)
        if x:
            return k, x["number"], True, x
    last = last_of(ev, cfg, state)
    for k in kinds_of(ev, day, cfg):
        if k == "change":
            return k, 0.0, False, None
        if k in last:
            return k, last[k], False, None
    return None, None, False, None


# ---------- official results ----------

def series(net, sources, ids, secret):
    """Numbers of the US statistics office. With a key 500 questions a day, without 25."""
    p = sources["pages"]
    body = {"seriesid": ids}
    if secret:
        body["registrationkey"] = secret
    a = json.loads(net.text(p["bls_api"] if secret else p["bls_api_no_key"], data=body))
    if a.get("status") != "REQUEST_SUCCEEDED":
        if secret:  # the key has run out: without a key it still works, only less often
            log("BLS does not accept the key, reading without it")
            return series(net, sources, ids, "")
        raise ValueError("BLS says no")
    out = {}
    for s in a["Results"]["series"]:
        out[s["seriesID"]] = {(int(x["year"]), int(x["period"][1:])): float(x["value"]) for x in s["data"] if re.match(r"M(0\d|1[0-2])$", x["period"]) and re.match(r"[\d.]+$", x["value"])}
    return out


def before(ym, n=1):
    y, m = ym
    m -= n
    while m < 1:
        m += 12; y -= 1
    return y, m


def res_us_jobs(net, sources, day, old, secret, now):
    d = date.fromisoformat(day)
    want = before((d.year, d.month))
    s = series(net, sources, ["CES0000000001"], secret)["CES0000000001"]
    if want not in s or before(want) not in s:
        return None
    return {"month": round((s[want] - s[before(want)]) * 1000)}


def res_us_cpi(net, sources, day, old, secret, now):
    d = date.fromisoformat(day)
    want, out = before((d.year, d.month)), {}
    s = series(net, sources, ["CUUR0000SA0", "CUSR0000SA0"], secret)
    u, a = s.get("CUUR0000SA0", {}), s.get("CUSR0000SA0", {})
    if want in u and before(want, 12) in u:
        out["year"] = round((u[want] / u[before(want, 12)] - 1) * 100 + 1e-9, 1)
    if want in a and before(want) in a:
        out["month"] = round((a[want] / a[before(want)] - 1) * 100 + 1e-9, 1)
    return out or None


def mixed(s):
    """"4-1/4" → 4.25, "3.75" → 3.75"""
    m = re.match(r"(\d+)(?:-(\d)/(\d))?(\.\d+)?$", s.strip())
    return float(m[1] + (m[4] or "")) + (int(m[2]) / int(m[3]) if m[2] else 0)


def read_fed(text):
    """Upper end of the target range."""
    m = re.search(r"target range for the federal funds rate[^.]*?\b(?:at|to)\s+(\d+(?:-\d/\d|\.\d+)?)\s*(?:to|-|–)\s*(\d+(?:-\d/\d|\.\d+)?)\s*percent", text)
    return mixed(m[2]) if m and 0 < mixed(m[2]) - mixed(m[1]) <= 0.5 else None


def res_fed(net, sources, day, old, secret, now):
    for i in feeds.rss(net.text(sources["pages"]["fed_feed"]), now):
        if "FOMC statement" in i["title"] and day.replace("-", "") in i["url"]:
            t = plain(net.text(i["url"]))
            r = read_fed(t)
            a = t.find("approved the following statement")
            return {"rate": r, "page": i["url"], "text": t[a if a > 0 else t.find("For release"):][:3500]} if r else None
    return None


def read_rbi(text):
    m = re.search(r"voted[^.]{0,160}?repo rate[^.]{0,140}?(?:to|at)\s+(\d{1,2}(?:\.\d+)?)\s*(?:per ?cent|%)", text, re.I) or \
        re.search(r"policy repo rate[^.]{0,160}?(?:to|at)\s+(\d{1,2}(?:\.\d+)?)\s*(?:per ?cent|%)", text, re.I)
    return float(m[1]) if m else None


def res_rbi(net, sources, day, old, secret, now):
    """Decision of the RBI: first the press release, then the rate table on the front page."""
    d = date.fromisoformat(day)
    for page in (1, 2, 3):
        u = sources["pages"]["rbi_list"] + (f"?page={page}" if page > 1 else "")
        for i in feeds.rbi(net.text(u), now):
            if re.search(r"resolution.*monetary policy committee|monetary policy statement", i["title"], re.I) and i["when"].astimezone(IST).date() == d:
                t = plain(net.text(i["url"]))
                r, a = read_rbi(t), t.find("2. After")
                if r:
                    return {"rate": r, "page": i["url"], "text": t[max(0, a):][:6000]}
    return None


def pib_pages(net, sources, day, must, now):
    """Press releases of this day whose title has all words."""
    d = date.fromisoformat(day)
    for i in feeds.pib(net.text(sources["pages"]["pib_list"]), now):
        if all(re.search(w, i["title"], re.I) for w in must):
            t = plain(net.text(i["url"]))
            if re.search(rf"Posted On:\s*0?{d.day} {MONTHS[d.month - 1][:3]}\w* {d.year}", t, re.I):
                yield i, t


def read_in_cpi(text, ym):
    name = MONTHS[ym[1] - 1]
    m = re.search(rf"inflation[^.%]{{0,160}}{name},? {ym[0]}[^.%]{{0,80}}?\bis\s+\(?([-–+]?\d+\.\d+)\)?\s*%", text, re.I)
    return float(m[1].replace("–", "-")) if m else None


def res_in_cpi(net, sources, day, old, secret, now):
    d = date.fromisoformat(day)
    want = before((d.year, d.month))
    for i, t in pib_pages(net, sources, day, ["consumer price index", MONTHS[want[1] - 1]], now):
        y = read_in_cpi(t, want)
        if y is not None:
            return {"year": y, "page": i["url"]}
    p = sources["pages"]
    a = json.loads(net.text(p["mospi_list"], data={"lang": "en", "page": 1, "limit": 50, "year": d.year, "month": d.month}) or "{}")
    for x in a.get("data") or []:
        if re.search(r"\bCPI\b|Consumer Price", x["title"]) and MONTHS[want[1] - 1] in x["title"].lower() and x.get("doc_url") and x.get("day") == d.day:
            from pypdf import PdfReader
            b = net.get(p["mospi_site"] + x["doc_url"].replace(" ", "%20"), timeout=60)
            y = read_in_cpi(re.sub(r"\s+", " ", " ".join(q.extract_text() for q in PdfReader(io.BytesIO(b)).pages[:3])), want)
            if y is not None:
                return {"year": y, "page": p["mospi_site"] + x["doc_url"]}
    return None


def read_gdp(text, kind):
    t = text[max(0, text.find("Ministry of Statistics")):][:6000]
    q = r"Q[1-4][^.%]{0,40}"
    if kind == "quarter":
        m = re.search(r"In " + q + r"FY 20\d\d-\d\d,? Real GDP[^%]{0,60}?(\d+\.\d+)\s*%", t) or re.search(r"Real GDP[^%]{0,60}?(\d+\.\d+)\s*% in (?:the )?" + q + "FY", t)
    else:
        m = re.search(r"Real GDP[^%]{0,60}?(\d+\.\d+)\s*% (?:in|during|for) (?:the )?(?:FY|Financial Year|year) ?\(?20\d\d-\d\d", t) or \
            re.search(r"(?:Financial Year|FY) ?\(?20\d\d-\d\d\)? shows Real GDP[^%]{0,40}?(\d+\.\d+)\s*%", t) or re.search(r"growth rate in Real GDP during 20\d\d-\d\d is estimated at (\d+\.\d+)\s*%", t)
    return float(m[1]) if m else None


def res_in_gdp(net, sources, day, old, secret, now, kind="quarter"):
    for i, t in pib_pages(net, sources, day, [r"GDP|gross domestic product"], now):
        out = {k: read_gdp(t, k) for k in ("quarter", "year")}
        if out.get(kind) is not None:
            return {**{k: v for k, v in out.items() if v is not None}, "page": i["url"]}
    return None


def result(ev, day, net, sources, cfg, state, secret, now):
    """Official number of an event, or None if it is not there yet."""
    f = {"us_jobs": res_us_jobs, "us_cpi": res_us_cpi, "fed": res_fed, "rbi": res_rbi, "in_cpi": res_in_cpi, "in_gdp": res_in_gdp}.get(ev)
    if not f:
        return None
    extra = {"kind": kinds_of(ev, day, cfg)[0]} if ev == "in_gdp" else {}
    try:
        r = f(net, sources, day, last_of(ev, cfg, state), secret, now, **extra)
    except Exception as e:
        log("result not read:", ev, why(e))
        state["event_error"] = f"{ev}: {why(e)}"
        return None
    if r and ev in ("fed", "rbi"):
        r["change"] = round(r["rate"] - last_of(ev, cfg, state)["rate"], 4)
    return r


def side_of(ev, kind, real, base, limit):
    """a = higher, b = lower, None = no surprise."""
    d = round(real - base, 6)
    if d == 0 or abs(d) < limit - 1e-6:
        return None
    return "a" if d > 0 else "b"


# ---------- texts of a card ----------

def put(t, **v):
    return {l: t[l].format(**v) for l in ("en", "mr")}


def both(*ts):
    return {l: " ".join(t[l] for t in ts if t) for l in ("en", "mr")}


def rate(ev, r):
    """The US rate is a range of a quarter point."""
    return {"en": f"{short(r - .25)} to {short(r)}", "mr": f"{short(r - .25)} ते {short(r)}"} if ev == "fed" else {"en": short(r), "mr": short(r)}


def put_rate(ev, t, **v):
    return {l: t[l].format(**{k: rate(ev, x)[l] for k, x in v.items()}) for l in ("en", "mr")}


def before_lines(ev, day, rules, cfg, state):
    """Lines of a card before the event."""
    e, T = rules[ev]["event"], rules["texts"]
    lines = [e["about"]]
    kind, n, exp, _ = basis(ev, day, cfg, state)
    if kind is None:
        return lines, False
    frame = T["experts"] if exp else T["last_was"]
    if ev == "us_jobs":
        lines.append(put_in(frame, put(T["jobs_up" if n >= 0 else "jobs_down"], x=indian(n))))
    elif kind == "change":
        last = last_of(ev, cfg, state)["rate"]
        lines.append(put_rate(ev, e["said"]["last"], x=last))
        if exp:
            lines.append(put_in(frame, T["no_change"]) if n == 0 else put_in(frame, {l: rate(ev, last + n)[l] + "%" for l in ("en", "mr")}))
    else:
        lines.append(put(frame, x=short(n) + "%"))
    return lines, exp


def put_in(frame, inner):
    return {l: frame[l].format(x=inner[l]) for l in ("en", "mr")}


def after(ev, day, res, rules, cfg, state, tone=None):
    """Title, lines and side of a card after the event."""
    e, T, name = rules[ev]["event"], rules["texts"], rules[ev]["name"]
    s, limit = e["said"], e["surprise"]
    kind, base, exp, _ = basis(ev, day, cfg, state)
    if kind not in res:  # the expected kind is not there: take another one that we can compare
        last = last_of(ev, cfg, state)
        kind = next((k for k in kinds_of(ev, day, cfg) if k in res and k in last), None) or next(k for k in kinds_of(ev, day, cfg) if k in res)
        base, exp = last.get(kind), False
    real = res[kind]
    side = side_of(ev, kind, real, base, limit) if base is not None else None
    old = last_of(ev, cfg, state).get("rate")
    if ev == "us_jobs":
        one = put(s["up" if real >= 0 else "down"], x=indian(real))
        two = put(s[("expected_" if exp else "last_") + ("up" if base >= 0 else "down")], x=indian(base)) if base is not None else None
    elif kind == "change":
        one = put_rate(ev, s["same"], x=res["rate"]) if real == 0 else put_rate(ev, s["up" if real > 0 else "down"], x=res["rate"], b=old)
        two = None if not exp else s["expected_same"] if base == 0 else put_rate(ev, s["expected"], x=old + base)
        if side is None and tone in ("stricter", "softer"):
            side = "a" if tone == "stricter" else "b"
            two = both(two, s[tone]) if two else s[tone]
    else:
        k = kind if real >= 0 or kind + "_down" not in s else kind + "_down"
        one = put(s[k], x=short(abs(real) if k.endswith("_down") else real))
        two = put(s["expected" if exp else "last"], x=short(base)) if base is not None else None
    if side:
        title = e["title_" + side]
        if ev == "us_jobs" and side == "a" and real < e["many"]:
            title = e["title_a_small"]
        lines = [both(one, two), e["why_" + side]]
    else:
        title = put_in(T["title_expected" if exp else "title_last"], name)
        lines = [both(one, two), T["as_expected" if exp else "as_last"]]
    return title, lines, side
