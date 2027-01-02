"""Tests of the news program with saved files of December 2026. Start: python3 tests/test_all.py
Gemini is played by a small function here: what the real Gemini chooses is tested with "python3 run.py --test"."""
import io, json, os, re, sys, urllib.error
from datetime import datetime, timedelta, timezone
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import run
from bot import cards, events, feeds, gemini, nse, util, words
from bot.util import IST, iso
F = os.path.join(HERE, "files")
read = lambda n: open(os.path.join(F, n), "rb").read()
good = bad = 0
util.log = lambda *a: None
for m in (events, feeds, gemini, run):
    m.log = lambda *a: None
import bot.core, bot.telegram
bot.core.log = bot.telegram.log = lambda *a: None


def ok(what, yes, more=""):
    global good, bad
    if yes:
        good += 1
    else:
        bad += 1
        print("WRONG:", what, more)


def ist(text):
    return datetime.fromisoformat(text + "+05:30")


RULES, SOURCES, SET, CFG = (util.load(x + ".json") for x in ("rules", "sources", "settings", "events"))


class FakeNet:
    """Plays the internet: headlines for each feed, pages for addresses, Gemini and Telegram."""
    def __init__(self, t):
        self.t, self.feeds, self.pages, self.sent, self.asked, self.brain, self.broken, self.slept = t, {}, {}, [], [], None, set(), 0
        self.posts = []

    def now(self):
        return self.t.astimezone(timezone.utc)

    def sleep(self, s):
        self.slept += s
        self.t += timedelta(seconds=s)

    def text(self, url, data=None, headers=None, **k):
        if "api.telegram.org" in url:
            self.sent.append((data["chat_id"], data["text"]))
            self.posts.append(data)
            return "{}"
        if "generativelanguage" in url:
            self.asked.append(data)
            a = self.brain(data) if self.brain else {"stories": [], "expected": []}
            if isinstance(a, Exception):
                raise a
            return json.dumps({"candidates": [{"content": {"parts": [{"text": json.dumps(a, ensure_ascii=False)}]}}]})
        for f in SOURCES["feeds"]:
            if f["url"] == url:
                if f["name"] in self.broken:
                    raise urllib.error.HTTPError(url, 503, "x", {}, None)
                return self.feed(f)
        b = self.get(url, data)
        return b if isinstance(b, str) else b.decode("utf8", "replace")

    def get(self, url, data=None, **k):
        for p, b in self.pages.items():
            if p in url:
                b = b(data) if callable(b) else b
                if isinstance(b, Exception):
                    raise b
                return b
        raise urllib.error.HTTPError(url, 404, "x", {}, None)

    def feed(self, f):
        hs = self.feeds.get(f["name"], [])
        if f["kind"] == "rbi":
            return "".join(f'<a href="/press-releases/{util.key(t)}-{i + 10000}"><span class="sr-only">{w.strftime("%B %d, %Y")}</span>, <span>{t}</span></a>' for i, (t, w) in enumerate(hs + [("Old notice of the bank", ist("2026-12-01T10:00"))]))
        if f["kind"] == "pib":
            return "".join(f"<a title='{t}' href='/PressReleasePage.aspx?PRID={int(util.key(t), 16) % 10 ** 7}&reg=3'>x</a>" for t, w in hs + [("Old press release of a ministry", None)])
        x = "".join(f"<item><title>{t.replace('&', '&amp;')}</title><link>https://{site(f)}/{util.key(f['name'] + t)}</link><pubDate>{w.strftime('%a, %d %b %Y %H:%M:%S %z')}</pubDate></item>" for t, w in hs + [("Old line of this feed", ist("2026-12-20T10:00"))])
        return f"<?xml version='1.0'?><rss><channel>{x}</channel></rss>"


def site(f):
    return f["url"].split("/")[2]


TEXT = {  # what a careful reader would answer for a headline
    "RBI raises repo": ("rbi", "a", 4, "RBI raises the interest rate", "RBI ने व्याजदर वाढवला", "RBI raised its interest rate by 0.5% without warning.", "RBI ने अचानक व्याजदर 0.5% ने वाढवला.", "Loans cost more, so people and companies spend less.", "कर्ज महाग होते, म्हणून लोक आणि कंपन्या कमी खर्च करतात."),
    "Oil jumps": ("crude", "a", 4, "Oil price rises 7%", "तेलाचा भाव 7% वाढला", "Crude oil rose 7% after an attack on ships.", "जहाजांवर हल्ला झाल्यावर कच्चे तेल 7% महागले.", "India buys most of its oil abroad, so costs rise here.", "भारत बहुतेक तेल बाहेरून घेतो, म्हणून इथला खर्च वाढतो."),
    "Ceasefire signed": ("war", "b", 4, "War stops, oil gets cheaper", "युद्ध थांबले, तेल स्वस्त झाले", "A ceasefire was signed and oil fell 6%.", "युद्ध थांबवण्याचा करार झाला आणि तेल 6% घसरले.", "Less fear in the world is good for shares.", "जगातली भीती कमी झाली, की शेअर बाजाराला बरे वाटते."),
    "import duty on gold": ("gold_duty", "a", 4, "Tax on gold imports goes up", "सोन्यावरचा आयात कर वाढला", "The government raised the tax on gold from abroad.", "बाहेरून येणाऱ्या सोन्यावरचा कर सरकारने वाढवला.", "Gold from abroad costs more, so the price here rises.", "बाहेरचे सोने महाग पडते, म्हणून इथला भाव वाढतो."),
    "Foreign investors sell": ("fii", "a", 4, "Foreign investors sell a lot", "परदेशी गुंतवणूकदारांची मोठी विक्री", "They sold shares worth ₹8,200 crore in one day.", "त्यांनी एका दिवसात ₹8,200 कोटींचे शेअर विकले.", "When big investors sell, share prices usually fall.", "मोठे गुंतवणूकदार विकतात, तेव्हा भाव सहसा घसरतात."),
    "Nasdaq falls": ("us_market", "a", 4, "US share market falls 3.4%", "अमेरिकेचा बाजार 3.4% घसरला", "Nasdaq, an index of US shares, fell 3.4%.", "नॅसडॅक हा अमेरिकी शेअरचा निर्देशांक 3.4% घसरला.", "Indian shares often follow the US market next morning.", "दुसऱ्या दिवशी आपला बाजार अनेकदा तसाच चालतो."),
    "SEBI raises margin": ("rules", "a", 4, "New SEBI rule for options", "ऑप्शनसाठी SEBI चा नवा नियम", "SEBI wants more money as deposit for index options.", "ऑप्शनच्या व्यवहारासाठी SEBI ने जास्त रक्कम ठेवायला सांगितली.", "Trading gets costlier, so some people may trade less.", "व्यवहार महाग होतो, म्हणून काही लोक कमी व्यवहार करतील."),
    "Cupid shares": ("share_move", "a", 2, "Cupid", "Cupid", "The share of this company fell a lot.", "या कंपनीचा शेअर खूप पडला.", "This is one single company.", "ही फक्त एका कंपनीची गोष्ट आहे."),
}


def numbered(q):
    """The numbered headlines of a question to Gemini."""
    t = q["contents"][0]["parts"][0]["text"]
    return [(int(m[1]), m[2]) for m in re.finditer(r"^(\d+) \| [^|]+ \| [^|]+ \| (.+)$", t[max(t.find("NEW HEADLINES"), t.find("LEFT OUT")):], re.M)]


def reader(q):
    """A careful Gemini."""
    sys_text = q["systemInstruction"]["parts"][0]["text"]
    if "central bank" in sys_text:
        return {"tone": "same"}
    if "A share in India" in sys_text:
        t = q["contents"][0]["parts"][0]["text"]
        return {"shares": [{"symbol": m, "reasons": [{"links": [1, 2], "en": "A big owner may have sold many shares.", "mr": "मोठ्या मालकाने बरेच शेअर विकले असावेत."}, {"links": [1], "en": "People fear that the price was too high.", "mr": "भाव फार जास्त होता, अशी लोकांना भीती वाटते."}]} for m in re.findall(r"^SHARE (\S+):", t, re.M)]}
    out = {}
    for n, h in numbered(q):
        for k, v in TEXT.items():
            if k.lower() in h.lower():
                out.setdefault(k, dict(zip(("rule", "side", "level", "title_en", "title_mr", "what_en", "what_mr", "why_en", "why_mr"), v), ids=[], same_as=""))["ids"].append(n)
    return {"stories": list(out.values())[:8], "expected": []}


def make(t, state=None, key="AIza-test-key-123"):
    net = FakeNet(t)
    net.brain = reader
    os.environ.update(GEMINI_API_KEY=key, TELEGRAM_BOT_TOKEN="99:telegram-test", TELEGRAM_CHAT_IDS="111, 222", BLS_API_KEY="bls-test")
    st = state or {"weekly": t.date().isoformat(), "evening": t.date().isoformat(), "look": t.date().isoformat()}
    b = run.make(net, st)
    b.set = {k: v for k, v in b.set.items() if k != "marks"}  # has its own tests
    return net, b


def put_all(net, hs, names=("Economic Times", "Mint markets"), minutes=5):
    for n in names:
        net.feeds.setdefault(n, []).extend((h, net.t - timedelta(minutes=minutes)) for h in hs)


# ---------- 1. headlines that must be shown, and those that must not ----------
net, b = make(ist("2026-12-16T11:00"))
put_all(net, run.MUST + run.NOT)
n = b.run()
ok("file is good", n is not None)
ids = [c["id"].rsplit("-", 4)[0] for c in n["news"]]
ok("7 cards, one for each", sorted(ids) == sorted(["rbi", "crude", "war", "gold_duty", "fii", "us_market", "rules"]), ids)
asked = [h for _, h in numbered(net.asked[0])]
for h in run.NOT:
    ok("left out before Gemini: " + h, not any(h in a for a in asked))
ok("one request for all", len(net.asked) == 1)
ok("2 sites on each card", all(len(c["sources"]) == 2 for c in n["news"]))
fx = {c["id"].rsplit("-", 4)[0]: [(m["dir"], m["text"]["en"]) for m in c["cases"][0]["moves"]] for c in n["news"]}
ok("effects from the table", fx["crude"] == [("up", "Gold may rise a little"), ("down", "Nifty may fall")] and fx["war"] == [("down", "Gold may fall"), ("up", "Nifty may rise")] and fx["rbi"] == [("flat", "Little effect on gold"), ("down", "Nifty may fall")] and fx["gold_duty"] == [("up", "Gold may rise"), ("flat", "Little effect on Nifty")], fx)
ok("level 4 goes to Telegram, not to the owner", len(net.sent) == 7 and {x[0] for x in net.sent} == {"222"}, len(net.sent))
net.t += timedelta(minutes=15)
n2 = b.run()
ok("next run: nothing new, no request, no message", len(net.asked) == 1 and len(net.sent) == 7 and [c["id"] for c in n2["news"]] == [c["id"] for c in n["news"]])
for c in n["news"]:
    for l in c["lines"] + [c["title"]]:
        ok("no sentence copied from a headline", not any(l["en"].lower().strip(".") == h.lower() for h in run.MUST))

# ---------- 2. three headlines, one story ----------
net, b = make(ist("2026-12-16T11:00"))
net.feeds = {"Economic Times": [("Oil jumps 7% after attack on tankers", net.t)], "BusinessLine": [("Oil jumps over 7% as tankers are attacked in Gulf", net.t)], "Al Jazeera": [("Oil jumps 7% on tanker attack", net.t)]}
n = b.run()
ok("3 headlines = 1 card with 3 sources", len(n["news"]) == 1 and len(n["news"][0]["sources"]) == 3, len(n["news"]))
net.t += timedelta(minutes=20)
net.feeds["Mint markets"] = [("Oil jumps 7% after attack on tankers in the Gulf", net.t)]
n = b.run()
ok("one more site: no new card, no request", len(n["news"]) == 1 and len(n["news"][0]["sources"]) == 4 and len(net.asked) == 1, (len(n["news"]), len(net.asked)))

# ---------- 3. one site only ----------
net, b = make(ist("2026-12-16T11:00"))
put_all(net, ["Oil jumps 7% after attack on tankers"], ["Economic Times"])
n = b.run()
ok("level 4 from one site: at once, not confirmed", len(n["news"]) == 1 and n["news"][0]["lines"][-1]["en"] == "Only one website reports this so far.")
net.brain = lambda q: {"stories": [dict(s, level=2) for s in reader(q)["stories"]], "expected": []}
net2, b2 = make(ist("2026-12-16T11:00"))
net2.brain = net.brain
put_all(net2, ["Oil jumps 7% after attack on tankers"], ["Economic Times"])
n = b2.run()
ok("level 2 from one site waits", n["news"] == [])
net2.t += timedelta(minutes=15)
put_all(net2, ["Oil jumps 7% after attack on tankers"], ["Mint markets"])
n = b2.run()
ok("second site: now it is shown", len(n["news"]) == 1 and len(n["news"][0]["lines"]) == 2)

# ---------- 4. wrong answers of Gemini ----------
def story(**x):
    s = reader({"systemInstruction": {"parts": [{"text": ""}]}, "contents": [{"parts": [{"text": "NEW HEADLINES\n1 | 16 Dec 11:00 | A, B | Oil jumps 7% after attack on tankers"}]}]})["stories"][0]
    return {**s, **x}
H = "Oil jumps 7% after attack on tankers"
for what, x in {"number not in the headline": {"what_en": "Crude oil rose 9% after an attack."}, "number in Marathi": {"what_mr": "कच्चे तेल 12% महागले."}, "unknown rule": {"rule": "silver"}, "unknown headline": {"ids": [7]}, "Marathi missing": {"why_mr": ""},
                "English in the Marathi field": {"title_mr": "Oil price rises"}, "Hindi": {"what_mr": "तेल महंगा है और भाव बढ़ गया."}, "HTML": {"title_en": "<b>Oil</b> rises"}, "official number from a headline": {"rule": "us_jobs"}}.items():
    net, b = make(ist("2026-12-16T11:00"))
    put_all(net, [H])
    net.brain = lambda q: {"stories": [story(**x)], "expected": []}
    n = b.run()
    ok("not shown: " + what, n is not None and n["news"] == [])
    first = len(b.state["queue"])
    net.brain = reader
    net.t += timedelta(minutes=16)
    n = b.run()
    ok("asked once more, then right: " + what, len(n["news"]) == (0 if what.startswith("official") else 1), (what, first))

net, b = make(ist("2026-12-16T11:00"))
put_all(net, ["Oil rises 2% on supply worry", "Nasdaq falls 1.1%", "Foreign investors sell shares worth ₹2,100 crore", "Rupee falls 12 paise to 93.40 against dollar", "Nifty falls 0.9% on weak global cues"])
n = b.run()
ok("below the limits: nothing, no request", n["news"] == [] and not net.asked, [x["why"] for x in b.state["dropped"]])
ok("dropped list knows the reason", all("below the limit" in x["why"] for x in b.state["dropped"]) and len(b.state["dropped"]) == 10, len(b.state["dropped"]))
ok("effect is never taken from Gemini", "moves" not in json.dumps(gemini.HEADLINES))

# ---------- 5. problems ----------
net, b = make(ist("2026-12-16T11:00"))
put_all(net, [H], ["Economic Times", "BusinessLine"])
net.broken = {"Mint markets", "PIB"}
n = b.run()
ok("broken feeds: the others work", len(n["news"]) == 1 and set(k for k, v in b.state["sources"].items() if v.get("error")) == {"Mint markets", "PIB"})
ok("no message before 3 hours", not any("has not worked" in t for _, t in net.sent))
for i in range(14):
    net.t += timedelta(minutes=15)
    b.run()
ok("after 3 hours one message for each source, only to the owner", [i for i, t in net.sent if "has not worked" in t] == ["111", "111"], [t for _, t in net.sent if "has not" in t])

net, b = make(ist("2026-12-16T11:00"))
put_all(net, [H])
net.brain = lambda q: urllib.error.HTTPError("x", 503, "busy", {}, io.BytesIO(b"busy"))
n = b.run()
ok("Gemini error: 3 tries, no card, nothing lost", len(net.asked) == 3 and n["news"] == [] and len(b.state["queue"]) == 2, (len(net.asked), len(b.state["queue"])))
net.brain = reader
net.t += timedelta(minutes=15)
n = b.run()
ok("next run: the card comes", len(n["news"]) == 1 and b.state["queue"] == [])

net, b = make(ist("2026-12-16T11:00"))
put_all(net, [H])
net.brain = lambda q: urllib.error.HTTPError("x", 404, "no model", {}, io.BytesIO(b"not found")) if len(net.asked) == 1 else reader(q)
n = b.run()
ok("model is gone: the next one is used", len(n["news"]) == 1 and b.state["gemini"]["model"] == 1)
slow = net.slept
net, b = make(ist("2026-12-16T11:00"))
put_all(net, [H])
net.brain = lambda q: urllib.error.HTTPError("x", 400, "bad", {}, io.BytesIO(b"Unknown name responseFormat")) if "responseFormat" in q["generationConfig"] else reader(q)
ok("older form of the question works too", len(b.run()["news"]) == 1)
net, b = make(ist("2026-12-16T11:00"))
put_all(net, [H])
net.brain = lambda q: urllib.error.HTTPError("x", 400, "bad", {}, io.BytesIO(b"Invalid JSON payload")) if q["generationConfig"] else reader(q)
ok("third form: without any form field", len(b.run()["news"]) == 1 and "exactly this form" in net.asked[-1]["systemInstruction"]["parts"][0]["text"])
net, b = make(ist("2026-12-16T11:00"))
put_all(net, [H])
net.brain = lambda q: urllib.error.HTTPError("x", 400, "bad", {}, io.BytesIO(b"API key not valid"))
b.run()
ok("wrong key: one try, a message, nothing lost", len(net.asked) == 1 and any("does not accept the key" in t for _, t in net.sent) and len(b.state["queue"]) == 2)
ok("5 seconds between two requests", slow >= 5)

LAday = lambda t: t.astimezone(util.LA).date().isoformat()
net, b = make(ist("2026-12-16T15:00"))
b.state["gemini"].update(day=LAday(net.t), used=80, share=0)
put_all(net, ["Nasdaq falls 3.4%"])
n = b.run()
ok("80 used: normal headlines wait, nothing lost", not net.asked and len(b.state["queue"]) == 2)
put_all(net, [H])
net.t += timedelta(minutes=15)
n = b.run()
ok("80 used: an urgent headline goes", len(net.asked) == 1 and len(n["news"]) == 2)
b.state["gemini"]["used"] = 100
put_all(net, ["Ceasefire signed, oil falls 6%"], minutes=0)
net.t += timedelta(minutes=15)
n = b.run()
ok("100 used: stop, message, nothing lost", len(net.asked) == 1 and len(b.state["queue"]) == 2 and any("stopped at 100" in t for _, t in net.sent))
net.t = ist("2026-12-17T13:35")  # after midnight in Los Angeles
n = b.run()
ok("new Google day: the queue goes on", len(net.asked) == 2 and b.state["gemini"]["used"] == 1 and any(c["id"].startswith("war") for c in n["news"]))

net, b = make(ist("2026-12-16T11:00"))
b.run()
put_all(net, [H], minutes=0)
net.t += timedelta(hours=9)
n = b.run()
ok("runs are missing for 9 hours: the news still comes", len(n["news"]) == 1)
net, b = make(ist("2026-12-16T11:00"), key="")
put_all(net, [H])
ok("no Gemini key: good file, headlines wait", b.run()["news"] == [] and len(b.state["queue"]) == 2 and not net.asked)

# ---------- 6. how often Gemini is asked ----------
net, b = make(ist("2026-12-16T00:00"))
day = {}
for i in range(96):
    net.feeds = {"Economic Times": [(f"Oil jumps {5 + i % 4}.{i}% after attack number {i}", net.t)]}
    net.brain = lambda q: {"stories": [], "expected": []}
    before = len(net.asked)
    b.run()
    day[net.t.strftime("%H:%M")] = len(net.asked) - before
    net.t += timedelta(minutes=15)
ok("requests on a busy work day: about 75 or less", 40 <= len(net.asked) <= 80, len(net.asked))
ok("market hours: every 15 minutes", all(day[f"{h}:{m}"] for h in range(10, 15) for m in ("00", "15", "30", "45")))
ok("night: every 2 hours", sum(v for k, v in day.items() if k < "07:00") == 4, {k: v for k, v in day.items() if k < "07:00" and v})
g = gemini.Gemini(net, SET, {"gemini": {"last_headlines": iso(ist("2026-12-19T09:00"))}}, None, "x")
ok("Saturday: every 3 hours", not g.due(ist("2026-12-19T11:30"), []) and g.due(ist("2026-12-19T12:00"), []))

# ---------- 7. events ----------
ok("winter time", iso(events.moment("us_jobs", "2027-01-08", CFG)) == "2027-01-08T19:00:00+05:30" and iso(events.moment("fed", "2027-01-27", CFG)) == "2027-01-28T00:30:00+05:30")
ok("summer time", iso(events.moment("us_cpi", "2027-04-13", CFG)) == "2027-04-13T18:00:00+05:30" and iso(events.moment("fed", "2027-06-09", CFG)) == "2027-06-09T23:30:00+05:30")
ok("first summer date", iso(events.moment("us_jobs", "2027-03-05", CFG))[11:16] == "19:00" and iso(events.moment("fed", "2027-03-17", CFG))[11:16] == "23:30")


def bls(month, year=2027, last=159209, before_last=159215):
    """Answer of the US office with one new month."""
    def f(data):
        d = json.loads(read("blsjobs2.json"))
        if "CUUR0000SA0" in data["seriesid"]:
            x = json.loads(read("cpi.json"))["Results"]["series"][0]
            a = {"seriesID": "CUSR0000SA0", "data": [dict(x["data"][0], period="M12", year="2026", value=str(month[0]))] + x["data"]}
            u = {"seriesID": "CUUR0000SA0", "data": [{"year": "2026", "period": "M12", "value": str(month[1])}, {"year": "2026", "period": "M11", "value": "336"}, {"year": "2025", "period": "M12", "value": "325.000"}, {"year": "2025", "period": "M10", "value": "-"}]}
            return json.dumps({"status": "REQUEST_SUCCEEDED", "Results": {"series": [u, a]}})
        d["Results"]["series"][0]["data"].insert(0, {"year": "2026", "period": "M12", "value": str(last + month)})
        return json.dumps(d)
    return f


def jobs(new, expected=None, t="2027-01-08T19:02"):
    net, b = make(ist("2027-01-08T18:31"))
    b.state["results"]["in_gdp-2027-01-07"] = {}
    if expected is not None:
        b.state["expected"]["us_jobs-2027-01-08"] = [{"number": expected, "kind": "month", "name": "Mint", "url": "https://www.livemint.com/x", "when": iso(net.t)}]
    old = b.run()
    net.t = ist(t)
    n0 = b.run()
    net.pages["api.bls.gov"] = bls(new)
    net.t += timedelta(minutes=1)
    return net, b, old, n0, b.run()


net, b, old, n0, n = jobs(250, 150000)
c = old["coming"][0]
ok("before: the card with both cases", c["id"] == "us_jobs-2027-01-08" and c["when"] == "2027-01-08T19:00:00+05:30" and [k["label"]["en"] for k in c["cases"]] == ["More jobs than expected", "Fewer jobs than expected"], c)
ok("before: effects", [[m["text"]["en"] for m in k["moves"]] for k in c["cases"]] == [["Gold may fall", "Nifty may fall a little"], ["Gold may rise", "Nifty may rise a little"]])
ok("before: number of the experts", c["lines"][1]["en"] == "Experts expect: 1,50,000 new jobs." and c["lines"][1]["mr"] == "तज्ज्ञांचा अंदाज: 1,50,000 नवीन नोकऱ्या.", c["lines"])
ok("reminder 30 minutes before, with both cases", any(t.startswith("Today 7:00 PM: US jobs report\n") and "\nMore jobs than expected:\n↓ Gold may fall\n↓ Nifty may fall a little\n" in t for _, t in net.sent), net.sent)
ok("the time has come, no number yet: the card stays", n0["coming"][0]["id"] == c["id"] and n0["news"] == [])
c = n["news"][0]
ok("surprise up", c["id"] == "us_jobs-2027-01-08" and c["title"]["en"] == "Many new jobs in the US" and c["lines"][0]["en"] == "2,50,000 new jobs came in the US. 1,50,000 were expected.", c)
ok("surprise up: one clear effect", [m["dir"] for m in c["cases"][0]["moves"]] == ["down", "down"] and c["cases"][0]["label"] is None and len(c["cases"]) == 1)
ok("the card is no longer under coming", all(x["id"] != c["id"] for x in n["coming"]))
ok("result goes to Telegram once", len([t for _, t in net.sent if t.startswith("Many new jobs")]) == 1)
ok("last number is remembered", b.state["last"]["us_jobs"]["month"] == 250000)
c = jobs(40, 150000)[4]["news"][0]
ok("surprise down", c["title"]["en"] == "Few new jobs in the US" and [m["dir"] for m in c["cases"][0]["moves"]] == ["up", "up"])
c = jobs(165, 150000)[4]["news"][0]
ok("as expected", c["title"]["en"] == "US jobs report: as expected" and c["lines"][1]["mr"] == "अंदाजाप्रमाणे. फार परिणाम नाही." and [m["dir"] for m in c["cases"][0]["moves"]] == ["flat", "flat"], c)
c = jobs(40)
ok("without experts: last time", "last time" in json.dumps(c[2]["coming"][0]["cases"]) and c[2]["coming"][0]["lines"][1]["en"] == "Last time: 6,000 jobs lost.", c[2]["coming"][0]["lines"])
ok("without experts: compared with last time", c[4]["news"][0]["lines"][0]["en"] == "40,000 new jobs came in the US. Last time 6,000 were lost." and c[4]["news"][0]["title"]["en"] == "US jobs: a little better", c[4]["news"][0])
c = jobs(-70, 50000)[4]["news"][0]
ok("jobs were lost", c["lines"][0]["en"] == "70,000 jobs were lost in the US. 50,000 were expected.", c["lines"])


def prices(month, year, expected=None, kind="year"):
    net, b = make(ist("2027-01-13T18:45"))
    b.state["results"].update({"us_jobs-2027-01-08": {}, "in_cpi-2027-01-12": {}})
    if expected is not None:
        b.state["expected"]["us_cpi-2027-01-13"] = [{"number": expected, "kind": kind, "name": "Mint", "url": "https://www.livemint.com/x", "when": iso(net.t)}]
    old = b.run()
    net.t = ist("2027-01-13T19:01")
    net.pages["api.bls.gov"] = bls((month, year))
    return old, b.run()


old, n = prices(338.2, 335.4, 3.0)
ok("US prices: higher than expected", n["news"][0]["lines"][0]["en"] == "Prices in the US are 3.2% higher than a year ago. 3% was expected." and [m["text"]["en"] for m in n["news"][0]["cases"][0]["moves"]] == ["Gold may fall", "Nifty may fall"], n["news"][0])
old, n = prices(338.2, 335.4, 0.3, "month")
ok("monthly is compared with monthly", n["news"][0]["lines"][0]["en"] == "Prices in the US rose 0.3% in one month. 0.3% was expected." and n["news"][0]["title"]["en"] == "US inflation: as expected", n["news"][0])
old, n = prices(338.2, 335.4)
ok("US prices without experts: last time", n["news"][0]["lines"][0]["en"] == "Prices in the US are 3.2% higher than a year ago. Last time it was 3.7%." and n["news"][0]["title"]["en"] == "Inflation in the US is lower" and old["coming"][0]["lines"][1]["en"] == "Last time: 3.7%.", n["news"][0])

# Fed and RBI
fed_page = util.plain(read("fomc12.html").decode("utf8", "replace"))
ok("Fed: rate read", events.read_fed(util.plain(fed_page)) == 4.25)
ok("Fed: other forms", events.read_fed("decided to maintain the target range for the federal funds rate at 3-1/2 to 3-3/4 percent.") == 3.75 and events.read_fed("decided to lower the target range for the federal funds rate by 1/4 percentage point to 4 to 4-1/4 percent, in") == 4.25)
ok("Fed: page of December found", (events.res_fed(type("N", (), {"text": lambda s, u, **k: read("fedrss.xml").decode("utf-8-sig") if "feeds" in u else fed_page})(), SOURCES, "2026-12-09", {}, "", ist("2027-01-01T12:00")) or {}).get("rate") == 4.25)


def change(page, *pairs):
    """Writes other words into a saved page; the old words must be there."""
    for a, b in pairs:
        assert a in page, a
        page = page.replace(a, b)
    return page


def bank(ev, t, page, expected=None, tone="same"):
    net, b = make(t - timedelta(minutes=20))
    for e, d, x in events.all_events(CFG, b.state):
        if x < t - timedelta(hours=1):
            b.state["results"][f"{e}-{d}"] = {}
    k = [f"{e}-{d}" for e, d, x in events.all_events(CFG, b.state) if e == ev and abs(x - t) < timedelta(hours=1)][0]
    if expected is not None:
        b.state["expected"][k] = [{"number": expected, "kind": "change", "name": "Mint", "url": "https://www.livemint.com/x", "when": iso(net.t)}]
    old = b.run()
    net.t = t
    net.brain = lambda q: {"tone": tone} if "central bank" in q["systemInstruction"]["parts"][0]["text"] else reader(q)
    if ev == "fed":
        net.pages["press_monetary.xml"] = f"<rss><channel><item><title>Federal Reserve issues FOMC statement</title><link>https://www.federalreserve.gov/newsevents/pressreleases/monetary{k[-10:].replace('-', '')}a.htm</link><pubDate>{t.strftime('%a, %d %b %Y %H:%M:%S %z')}</pubDate></item></channel></rss>"
        net.pages["pressreleases/monetary2027"] = page
        net.pages["pressreleases/monetary2026"] = fed_page
    else:
        net.pages["press-releases/monetary-policy-statement"] = lambda d: page
        net.feeds["RBI"] = []
        real = net.text
        net.text = lambda u, **x: f'<a href="/press-releases/monetary-policy-statement-9-70001"><span>{t.strftime("%B %d, %Y")}</span>, <span>Monetary Policy Statement, Resolution of the Monetary Policy Committee</span></a>' if u.split("?")[0].endswith("rbi.org.in/press-releases") else real(u, **x)
    return net, b, [c for c in old["coming"] if c["id"] == k][0], next((c for c in b.run()["news"] if c["id"] == k), None)


F27 = ist("2027-01-28T00:31")
net, b, old, c = bank("fed", F27, change(fed_page, ("raise the target range for the federal funds rate by 1/4 percentage point to 4 to 4-1/4 percent", "maintain the target range for the federal funds rate at 4 to 4-1/4 percent")))
ok("Fed before: rate now", old["lines"][1]["en"] == "The rate now is 4 to 4.25%." and old["when"] == "2027-01-28T00:30:00+05:30", old["lines"])
ok("Fed: no change", c["lines"][0]["en"] == "The US interest rate stays at 4 to 4.25%." and c["title"]["en"] == "US interest rate (Fed): little change", c)
net, b, old, c = bank("fed", F27, change(fed_page, ("by 1/4 percentage point to 4 to 4-1/4 percent", "by 1/4 percentage point to 4-1/4 to 4-1/2 percent")), 0)
ok("Fed: surprise, up", c["title"]["en"] == "US central bank gets stricter" and c["lines"][0]["en"] == "The US interest rate went up from 4 to 4.25% to 4.25 to 4.5%. No change was expected.", c["lines"])
net, b, old, c = bank("fed", F27, change(fed_page, ("by 1/4 percentage point to 4 to 4-1/4 percent", "by 1/4 percentage point to 4-1/4 to 4-1/2 percent")), 0.25)
ok("Fed: up, but all expected it", "as expected" in c["title"]["en"] and c["cases"][0]["moves"][0]["dir"] == "flat", c)
net, b, old, c = bank("fed", F27, change(fed_page, ("raise the target range for the federal funds rate by 1/4 percentage point to 4 to 4-1/4 percent", "maintain the target range for the federal funds rate at 4 to 4-1/4 percent")), 0, "softer")
ok("Fed: same rate, softer words", c["title"]["en"] == "US central bank gets softer" and "more softly" in c["lines"][0]["en"] and c["cases"][0]["moves"][0]["dir"] == "up", c)
ok("words of the bank: one request", len([q for q in net.asked if "central bank" in q["systemInstruction"]["parts"][0]["text"]]) == 1)

rbi_page = util.plain(read("rbimpc.html").decode("utf8", "replace"))
ok("RBI: rate read", events.read_rbi(util.plain(rbi_page)) == 6.0)
ok("RBI: unchanged read", events.read_rbi("the MPC voted unanimously to keep the policy repo rate under the liquidity adjustment facility (LAF) unchanged at 6.25 per cent. Consequently, the standing deposit facility (SDF) rate remains at 6.00 per cent") == 6.25)
R5 = ist("2027-02-05T10:03")
net, b, old, c = bank("rbi", R5, change(rbi_page, ("by 50 bps to 6.00 per cent", "by 25 bps to 6.25 per cent"), ("by 50 basis points to 6.00 per cent", "by 25 basis points to 6.25 per cent")))
ok("RBI: up", c["lines"][0]["en"] == "The RBI interest rate went up from 6% to 6.25%." and [m["text"]["en"] for m in c["cases"][0]["moves"]] == ["Little effect on gold", "Nifty may fall"], c)
ok("RBI: source is the press release", c["sources"][0]["name"] == "RBI" and "press-releases/monetary" in c["sources"][0]["url"])

# India: prices and growth
ok("India prices read", events.read_in_cpi(util.plain(read("pibcpi.html").decode("utf8", "replace")), (2026, 11)) == 6.17)
ok("growth of a quarter read", events.read_gdp(util.plain(read("pibgdp.html").decode("utf8", "replace")), "quarter") == 7.9)
g = util.plain(read("pibgdpa.html").decode("utf8", "replace"))
ok("growth of a year read", events.read_gdp(g, "year") == 7.7 and events.read_gdp(g, "quarter") == 7.8, (events.read_gdp(g, "year"), events.read_gdp(g, "quarter")))
ok("first estimate of a year read", events.read_gdp("Ministry of Statistics FIRST ADVANCE ESTIMATES Real GDP has been estimated to grow by 7.4% in FY 2026-27 against the growth rate of 7.7% during FY 2025-26", "year") == 7.4)
net, b = make(ist("2027-01-07T15:55"))
b.run()
net.t = ist("2027-01-07T16:02")
T1 = "FIRST ADVANCE ESTIMATES OF ANNUAL GROSS DOMESTIC PRODUCT FOR 2026-27"
net.feeds["PIB"] = [(T1, None)]
net.pages["PressReleasePage.aspx?PRID="] = f"<p>Ministry of Statistics {T1} Real GDP has been estimated to grow by 7.4% in FY 2026-27 against the growth rate of 7.7% during FY 2025-26 Posted On: 07 JAN 2027 4:00PM by PIB Delhi</p>"
n = b.run()
c = n["news"][0]
ok("growth estimate on 7 January", c["id"] == "in_gdp-2027-01-07" and c["lines"][0]["en"] == "The government thinks India will grow 7.4% this year. Last time it was 7.7%." and c["cases"][0]["moves"][1]["text"]["en"] == "Nifty may fall a little", c)
net, b = make(ist("2027-01-12T16:02"))
b.state["results"].update({"us_jobs-2027-01-08": {}})
T2 = "PRESS RELEASE OF CONSUMER PRICE INDEX ON BASE 2024=100 FOR DECEMBER, 2026"
net.feeds["PIB"] = [(T2, None)]
net.pages["PressReleasePage.aspx?PRID="] = read("pibcpi.html").decode("utf8", "replace").replace("NOVEMBER, 2026", "DECEMBER, 2026").replace("November, 2026", "December, 2026").replace("14 DEC 2026", "12 JAN 2027").replace("6.17%", "5.9%")
n = b.run()
ok("India prices on 12 January", n["news"] and n["news"][0]["lines"][0]["en"] == "Prices in India are 5.9% higher than a year ago. Last time it was 6.17%." and n["news"][0]["title"]["en"] == "Inflation in India is lower", n["news"][:1])

# Budget
net, b = make(ist("2027-02-01T10:00"))
for e, d, x in events.all_events(CFG, b.state):
    if x < net.t:
        b.state["results"][f"{e}-{d}"] = {}
TEXT["Union Budget"] = ("budget", "a", 3, "Budget: good for companies", "बजेट: कंपन्यांसाठी चांगले", "The government wants to spend more on roads.", "सरकार रस्त्यांवर जास्त खर्च करणार आहे.", "Companies get more work and may earn more.", "कंपन्यांना जास्त काम मिळते आणि नफा वाढू शकतो.")
put_all(net, ["Union Budget 2027 likely to raise road spending"])
n = b.run()
ok("before the Budget: guesses are not news", n["news"] == [] and [c["id"] for c in n["coming"]][0] == "budget-2027-02-01" and "last" not in json.dumps(n["coming"][0]["cases"]).lower())
put_all(net, ["Union Budget 2027 raises road spending"], minutes=-110)
net.t = ist("2027-02-01T12:00")
n = b.run()
ok("the Budget itself: card with the id of the event", [c["id"] for c in n["news"]] == ["budget-2027-02-01"] and all(c["id"] != "budget-2027-02-01" for c in n["coming"]), [c["id"] for c in n["news"]])
del TEXT["Union Budget"]

# expected numbers from headlines
net, b = make(ist("2027-01-06T11:00"))
put_all(net, ["US nonfarm payrolls expected to rise by 1,50,000 in December: poll", "US job growth seen at 90,000 in December, say economists"], ["Mint markets"])
put_all(net, ["US nonfarm payrolls likely up 150K in December"], ["Economic Times"])
net.brain = lambda q: {"stories": [], "expected": [{"event": "us_jobs", "number": 150000 if "150" in h or "1,50" in h else 90000, "kind": "month", "id": i} for i, h in numbered(q)] + [{"event": "us_cpi", "number": 9.9, "kind": "year", "id": 1}]}
n = b.run()
c = [c for c in n["coming"] if c["id"] == "us_jobs-2027-01-08"][0]
ok("expected number: the one that most sites name", c["lines"][1]["en"] == "Experts expect: 1,50,000 new jobs." and len(c["sources"]) == 2, c["lines"])
ok("expected number that is not in the headline is refused", "us_cpi-2027-01-13" not in b.state["expected"])
ok("expected interest rate", events.good_expected({"number": -.25, "kind": "change"}, "Fed likely to cut rates by 25 basis points", "fed") and not events.good_expected({"number": .25, "kind": "change"}, "Fed likely to cut rates by 25 basis points", "fed") and events.good_expected({"number": 0, "kind": "change"}, "RBI expected to hold repo rate", "rbi"))

# ---------- 8. dates ----------
d = events.read_fed_dates(read("fomc.html").decode("utf8", "replace"))
ok("Fed dates = dates of the order", [x for x in d if x[:4] == "2027"] == CFG["fed"]["dates"], d)
ok("US dates of December 2026", events.read_nyfed_month(read("nyfed.html").decode("utf8", "replace"), 2026, 12) == {"us_jobs": "2026-12-04", "us_cpi": "2026-12-10"})
ok("BLS page form", events.read_bls_dates("<td>December 2026</td><td>Jan. 08, 2027</td><td>08:30 AM</td> <td>January 2027</td><td>Feb. 05, 2027</td><td>08:30 AM</td>") == ["2027-01-08", "2027-02-05"])
ok("RBI list form", events.read_rbi_dates("Meeting Schedule of the Monetary Policy Committee for 2027-28: April 5, 6 and 7, 2027; June 2 to 4, 2027; August 3, 4, and 5, 2027; February 2-4, 2028") == ["2027-04-07", "2027-06-04", "2027-08-05", "2028-02-04"], events.read_rbi_dates("April 5, 6 and 7, 2027; June 2 to 4, 2027; August 3, 4, and 5, 2027; February 2-4, 2028"))
try:
    from pypdf import PdfReader
    d = events.read_mospi_dates("\n".join(p.extract_text() for p in PdfReader(os.path.join(F, "arc.pdf")).pages))
    ok("MoSPI dates = dates of the order", [x for x in d["in_cpi"] if x > "2027"] == CFG["in_cpi"]["dates"] and [x for x in d["in_gdp"] if x > "2027"] == CFG["in_gdp"]["dates"], d)
except ImportError:
    print("(pypdf is not here: the MoSPI PDF was not tested)")
net, b = make(ist("2027-01-04T09:00"))
events.merge_dates("us_jobs", ["2027-01-15"], CFG, b.state, net.now(), b.tg.problem)
ok("a changed date: official one and a message", "2027-01-15" in b.state["dates"]["us_jobs"] and "2027-01-08" not in b.state["dates"]["us_jobs"] and len(b.state["dates"]["us_jobs"]) == 12 and "Date changed" in net.sent[0][1])
ok("a missing date is noticed", "rbi" in events.check_dates(CFG, {**b.state, "dates": {}}, ist("2027-04-02T09:00"), b.tg.problem) and any("rbi is missing" in t for _, t in net.sent))

# ---------- 9. shares: Cupid on 30 and 31 December 2026 ----------
net, b = make(ist("2026-12-30T10:30"), {"weekly": "2026-12-30", "look": "2026-12-30"})
put_all(net, ["Cupid shares crash 20% in a day. What is behind the fall?"])
n = b.run()
c = n["news"][0]
ok("Cupid in the day: from the headlines, without their %", c["title"]["en"] == "Cupid: big fall" and "%" not in json.dumps(c["lines"]), c)
net.pages["EQUITY_L.csv"] = read("EQUITY_L.csv")
net.pages["PR301226.zip"], net.pages["PR311226.zip"] = read("PR301226.zip"), read("PR311226.zip")
net.t = ist("2026-12-30T18:45"); b.run()
ok("not before 7:00 PM", b.state["evening"] is None)
net.t = ist("2026-12-30T19:00")
n = b.run()
cu = [c for c in n["news"] if "Cupid" in c["title"]["en"]]
ok("Cupid, 30 Dec: number from the NSE, one card", len(cu) == 1 and cu[0]["lines"][0]["en"] == "The share fell 23% in one day: from ₹379 to ₹292.", cu)
ok("Cupid: likely reasons, most sources first", cu and cu[0]["lines"][1]["en"] == "Likely reason: A big owner may have sold many shares." and cu[0]["lines"][2]["en"].endswith("Only one website reports this so far."), cu and cu[0]["lines"])
ok("Cupid: no effect on the Nifty", cu and [m["text"]["en"] for m in cu[0]["cases"][0]["moves"]] == ["Little effect on Nifty"])
ok("at most 3 share cards", len(n["news"]) == 3, [c["title"]["en"] for c in n["news"]])
ok("links are read with the tool for links", any("tools" in q for q in net.asked))
net.t = ist("2026-12-31T19:05")
n = b.run()
cu = [c for c in n["news"] if "Cupid" in c["title"]["en"]]
ok("Cupid, 31 Dec: old card with the total move", len(cu) == 1 and cu[0]["lines"][0]["en"] == "The share fell 47.8% in 2 days: from ₹379 to ₹198.", cu)
ok("Nifty +0.9% on 31 Dec: no card", not any(c["id"].startswith("market") for c in n["news"]))

day = nse.Day(nse.unpack(read("PR311226.zip")), SET["short_names"])
ok("NSE file complete", day.check() and len(day.nifty) == 2)
ok("names", day.shares["M&M"]["name"] == "Mahindra & Mahindra" and day.shares["CUPID"]["name"] == "Cupid", day.shares["CUPID"]["name"])
s = {**day.shares["CUPID"], "symbol": "TEST", "name": "Test", "prev": 1000.0, "open": 505.0, "close": 500.0, "crore": 900.0, "mark": ""}
day.shares = {"TEST": dict(s), "MARK": {**s, "symbol": "MARK", "open": 900.0, "mark": "XB"}, "REAL": {**s, "symbol": "REAL", "open": 980.0, "close": 850.0}, "SMALL": {**s, "symbol": "SMALL", "open": 980.0, "close": 850.0, "crore": 12.0}, "BIG": {**s, "symbol": "BIG", "open": 980.0, "close": 940.0, "nifty": True}}
good_, left = nse.big_moves(day, "2026-12-31", {"TEST": [["2026-12-31", "BONUS 1:1"]]}, RULES["limits"])
ok("bonus 1:1 is not a fall", {x["symbol"] for x in left} == {"TEST", "MARK"} and [x["symbol"] for x in good_] == ["BIG", "REAL"], ([x["symbol"] for x in good_], [x["symbol"] for x in left]))
good_, left = nse.big_moves(day, "2026-12-31", {}, RULES["limits"])
ok("bonus without a line in the NSE file is noticed too", "TEST" in {x["symbol"] for x in left})
ok("split and demerger are known words", all(nse.ACTION.search(x) for x in ("FVSPLT FRM RS 5 TO RE 1", "BONUS 1:1", "DEMERGER", "SCHEME OF ARRANGEMENT", "RIGHTS 22:63@PRMRS3.60/-")) and not nse.ACTION.search("DIV - RS 5 PER SH"))

net, b = make(ist("2026-12-31T19:05"), {"weekly": "2026-12-31", "look": "2026-12-31", "evening": "2026-12-31"})
d = nse.Day(nse.unpack(read("PR311226.zip")), SET["short_names"])
d.nifty, d.gold = (25000.0, 24500.0), (100.0, 102.5)
d.shares = {k: v for k, v in d.shares.items() if k != "CUPID"}
b.evening_with(d, "2026-12-31", net.now())
n = b.file()
m = {c["id"]: c for c in n["news"] if c["id"].startswith("market")}
ok("Nifty -2%: card without a forecast", m["market_move-2026-12-31-nifty"]["title"]["en"] == "The Nifty fell 2% today" and m["market_move-2026-12-31-nifty"]["cases"] == [], m)
ok("gold +2.5%: card", m["market_move-2026-12-31-gold"]["title"]["mr"] == "सोने आज 2.5% वाढले")

# second look in the evening
net, b = make(ist("2026-12-16T12:00"), {"weekly": "2026-12-16", "evening": "2026-12-16"})
TEXT["orders"] = ("war", "a", 3, "Attack on ships", "जहाजांवर हल्ला", "Ships were attacked near the Gulf.", "आखाताजवळ जहाजांवर हल्ला झाला.", "Oil may get costlier, so the market gets nervous.", "तेल महाग होऊ शकते, म्हणून बाजार घाबरतो.")
put_all(net, ["Navy gets orders after attack on ships"])
ok("dropped by a word", b.run()["news"] == [])
net.t = ist("2026-12-16T19:30")
n = b.run()
ok("second look in the evening finds it", len(n["news"]) == 1 and b.state["look"] == "2026-12-16", len(n["news"]))
c0 = len(net.asked); net.t += timedelta(minutes=30); b.run()
ok("second look only once", len(net.asked) == c0)
del TEXT["orders"]

# ---------- 10. the file ----------
net, b = make(ist("2026-12-16T11:00"))
for i in range(12):
    b.state["cards"].append({"id": f"x{i}", "rule": "crude", "side": "a", "level": 4 if i == 2 else 2, "when": iso(net.t - timedelta(minutes=i)), "first": iso(net.t), "title": {"en": f"T {i}", "mr": "तेल"}, "lines": [{"en": "a", "mr": "अ"}], "heads": [], "sources": [{"name": "RBI", "url": "https://x.in", "official": True}]})
b.state["cards"].append({**b.state["cards"][0], "id": "old", "when": iso(net.t - timedelta(days=4))})
b.state["cards"].append({**b.state["cards"][0], "id": "yesterday", "when": iso(net.t - timedelta(days=1))})
n = b.file()
ok("8 cards a day, level 4 first, then newest", [c["id"] for c in n["news"]] == ["x2", "x0", "x1", "x3", "x4", "x5", "x6", "x7", "yesterday"], [c["id"] for c in n["news"]])
b.state["cards"][0]["title"] = {"en": "x", "mr": ""}
ok("a mistake in the file: not published, message", b.file() is None and any("new file has a mistake" in t for _, t in net.sent))
n = cards.build({**bot.core.fresh()}, RULES, CFG, {**SET, "marks": {}}, ist("2027-01-01T20:00"))[0]
ok("first file: 14 days of coming events, nearest first", [c["id"] for c in n["coming"]] == ["in_gdp-2027-01-07", "us_jobs-2027-01-08", "in_cpi-2027-01-12", "us_cpi-2027-01-13"] and not cards.check(n), cards.check(n))
json.dump(n, open(os.path.join(os.path.dirname(HERE), "tests", "files", "first.json"), "w"), ensure_ascii=False, indent=1)
ORDER = open(os.path.join(os.path.dirname(HERE), "ORDER.md"), encoding="utf8").read() if os.path.exists(os.path.join(os.path.dirname(HERE), "ORDER.md")) else ""
if ORDER:
    sample = json.loads(re.search(r"## 7\..*?```json\n(.*?)```", ORDER, re.S)[1])
    ok("same form as the sample in the order", sample["labels"] == n["labels"] and set(sample) == set(n) - {"quiet"} and set(sample["coming"][0]) == set(n["coming"][0]) - {"alert"} and sample["coming"][0]["title"] == n["coming"][3]["title"] and sample["coming"][0]["lines"][0] == n["coming"][3]["lines"][0])
    ok("instruction to Gemini is the one of the order", re.search(r"\*\*Instruction for the headlines\*\*\s+```\n(.*?)```", ORDER, re.S)[1].strip().replace("- level: 3 or 2", "- level: 4, 3 or 2") == gemini.prompt("headlines.txt"))  # four levels: later wish of the user

# ---------- 11. keys ----------
from bot.util import hide
ok("a key never stands in a log", hide("error at https://x?key=AIza-test-key-123 bot99:telegram-test") == "error at https://x?key=*** bot***")
ok("full company names", all(nse.nice_name(r["NAME OF COMPANY"], "", {}) for r in nse.rows(read("EQUITY_L.csv").decode())) and nse.nice_name("Patanjali Foods Limited", "", {}) == "Patanjali Foods")
ok("the state holds no key", not re.search(r"AIza-test|telegram-test|bls-test|\"111\"", json.dumps(b.state)))

# the test mode of the workflow
lines = []
net = FakeNet(ist("2026-12-31T11:00"))
net.brain = reader
net.pages["api.bls.gov"], net.pages["PR311226.zip"] = read("blsjobs2.json"), read("PR311226.zip")
run.log = lambda *a: lines.append(" ".join(map(str, a)))
run.test(net)
run.log = lambda *a: None
t = "\n".join(lines)
ok("test mode: 7 shown, 8 left out, every key named, no key printed", t.count("  shown  ") == 7 and t.count("  left out") == 8 and "MISSING" not in t.replace("HEALTHCHECK_URL is MISSING", "") and "AIza" not in t and "November 2026: -6000" in t, t[:900])

ok("test mode asks the normal question, not the one of the evening", "NEW HEADLINES" in net.asked[-1]["contents"][0]["parts"][0]["text"] and "LEFT OUT" not in net.asked[-1]["contents"][0]["parts"][0]["text"])

for x, y in (("आरबीआयने अचानक कर्जाचा व्याजदर 50 बेसिस पॉइंट्सने वाढवला.", "RBI ने अचानक कर्जाचा व्याजदर 0.5% वाढवला."), ("RBI raised repo rate by 50 basis points.", "RBI raised repo rate by 0.5%."), ("सेबीचे नवीन नियम", "SEBI चे नवीन नियम"),
             ("तेल 7 टक्क्यांनी वाढले.", "तेल 7% वाढले."), ("fell 3.4 percent in a day", "fell 3.4% in a day"), ("व्याजदर 25 बेसिस पॉईंटने कमी", "व्याजदर 0.25% कमी"), ("percentage and सेबीज", "percentage and सेबीज"), ("म्हणून Nifty खाली येतो", "म्हणून निफ्टी खाली येतो"), ("the Nifty falls", "the Nifty falls"), ("आरबीआयने (RBI) व्याजदर वाढवला", "RBI ने व्याजदर वाढवला"), ("निफ्टी (Nifty) खाली आणि नॅस्डॅक (Nasdaq) पण", "निफ्टी खाली आणि नॅस्डॅक (Nasdaq) पण")):
    ok("plain words: " + y, words.plain_words(x) == y, words.plain_words(x))

ok("0.5% for 50 basis points is not invented, 0.7% is", not words.invented("RBI ने व्याजदर 0.5% वाढवला", "RBI raises repo rate by 50 basis points") and words.invented("RBI ने व्याजदर 0.7% वाढवला", "RBI raises repo rate by 50 basis points"))

ok("Hindi words are found, Marathi ones are not", words.HINDI.search("तेल सस्ते झाले") and not words.HINDI.search("तेल स्वस्त झाले. हे सोन्यासाठी चांगले असते, भाव वाढू शकतो."))
ok("the thinking level is sent", net.asked[-1]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "high"})

ok("single Hindi words become Marathi", words.marathi("तेल सस्ते झाले और भाव ज्यादा नहीं.") == "तेल स्वस्त झाले आणि भाव जास्त नाही." and words.marathi("सस्तेपणा") == "सस्तेपणा")

# English in the Marathi fields: one more question at once
net, b = make(ist("2026-12-16T11:00"))
put_all(net, [H])
def lazy(q, n=[0]):
    n[0] += 1
    a = reader(q)
    if n[0] == 1:
        for x in a["stories"]:
            x["what_mr"] = x["what_en"]
    return a
net.brain = lazy
ok("English instead of Marathi: asked again at once, card is there", len(b.run()["news"]) == 1 and len(net.asked) == 2 and "IMPORTANT: title_mr" in net.asked[-1]["contents"][0]["parts"][0]["text"])
for page, n in (("<div>No Release Found</div>", 0), ("<html>something else</html>", 1)):
    st = {"sources": {}}
    class One:
        text, sleep = staticmethod(lambda u, **k: page), staticmethod(lambda s: None)
    feeds.read_all(One, {"feeds": [{"name": "PIB", "url": "x", "kind": "pib", "official": True}]}, st, ist("2027-01-02T00:05"))
    ok("PIB after midnight: " + ("empty is fine" if not n else "a strange page is a problem"), ("fails_since" in st["sources"]["PIB"]) == bool(n), st)

# the direction comes from the headline, not only from Gemini
R = util.load("rules.json"); by = {r["id"]: r for r in R["rules"]}
for rid, t, want in (("share_move", "Adroit Industries shares surge over 12%, snap 2-day losing streak; how far is the stock from its IPO price?", ("b", False)), ("share_move", "49,800% rally in 3 years! This small-cap power stock hits 20% upper circuit today", ("b", False)),
                     ("share_move", "Cupid shares crash 20% to lower circuit", ("a", False)), ("share_move", "Pharma stock rebounds 18% after 10% crash", ("b", True)), ("crude", "Oil jumps 7% after attack on tankers", ("a", False)), ("crude", "Ceasefire signed, oil falls 6%", ("b", False)),
                     ("crude", "Rupee falls as oil surges 5%", ("a", False)), ("rupee", "Rupee falls 90 paise as oil surges 5%", ("a", True)), ("us_market", "Nasdaq falls 3.4%", ("a", False)), ("us_market", "Wall Street soars 3% on trade deal", ("b", False)), ("rbi", "RBI raises repo rate by 50 basis points in a surprise move", ("a", False)),
                     ("fed", "Fed cuts rates by 25 bps", ("b", False)), ("gold_duty", "Government raises import duty on gold", ("a", False)), ("fii", "Foreign investors sell shares worth ₹8,200 crore in one day", ("a", False)), ("market_move", "Sensex, Nifty crash 3% in biggest fall of the year", ("a", False)), ("war", "Ceasefire signed", (None, False))):
    ok("side of: " + t[:50], words.side(by[rid], t, R) == want, words.side(by[rid], t, R))
net, b = make(ist("2026-12-16T11:00"))
put_all(net, [H])
def turned(q):
    a = reader(q)
    for x in a["stories"]:
        x["side"] = "b"
    return a
net.brain = turned
b.run()
ok("Gemini gives the wrong side: corrected from the headline", [c["side"] for c in b.state["cards"]] == ["a"], [c["side"] for c in b.state["cards"]])

class OldKey:
    asked = []
    def text(self, url, data=None, **k):
        self.asked.append("registrationkey" in data)
        return json.dumps({"status": "REQUEST_NOT_PROCESSED"} if "registrationkey" in data else {"status": "REQUEST_SUCCEEDED", "Results": {"series": [{"seriesID": "X", "data": [{"year": "2026", "period": "M11", "value": "3.7"}]}]}})
ok("BLS key has run out: read without it", events.series(OldKey(), util.load("sources.json"), ["X"], "old") == {"X": {(2026, 11): 3.7}} and OldKey.asked == [True, False])

# notifications of the app: texts and times stand in the file
from bot import cards
SET = util.load("settings.json")
for t, want in (("2027-01-08T19:00", "2027-01-08T18:30"), ("2027-01-28T00:30", "2027-01-27T21:30"), ("2027-06-09T23:30", "2027-06-09T21:30"), ("2027-02-05T10:00", "2027-02-05T09:30"), ("2027-02-05T07:15", "2027-02-04T21:30")):
    ok("reminder in the app for " + t, cards.remind_at(ist(t), SET).strftime("%Y-%m-%dT%H:%M") == want, cards.remind_at(ist(t), SET))
ok("time in spoken words", [cards.spoken(ist("2027-01-08T" + x), "mr") for x in ("19:00", "00:30", "16:00", "10:00")] == ["संध्याकाळी 7 वाजता", "रात्री 12:30 वाजता", "दुपारी 4 वाजता", "सकाळी 10 वाजता"])
net, b = make(ist("2027-01-08T11:00"))
put_all(net, [H])
n = b.run()
jobs, oil = next(c for c in n["coming"] if c["id"] == "us_jobs-2027-01-08"), n["news"][0]
ok("reminder text", jobs["alert"]["title"]["mr"] == "आज संध्याकाळी 7 वाजता: अमेरिकेतील नोकऱ्यांचा अहवाल" and "मागच्या वेळी: 6,000 नोकऱ्या कमी." in jobs["alert"]["text"]["mr"] and "निफ्टी थोडा घसरू शकतो." in jobs["alert"]["text"]["mr"], jobs.get("alert"))
ok("big news rings", oil["level"] == 4 and oil["alert"]["text"]["en"].endswith("Gold may rise a little, Nifty may fall."), oil)
net, b = make(ist("2027-01-08T11:00"))
put_all(net, [H], names=("Economic Times",))
ok("big news from one site is shown, but does not ring", (lambda c: c["level"] == 4 and "alert" not in c)(b.run()["news"][0]))
net, b = make(ist("2026-12-16T11:00"))
net.brain = lambda q: {"stories": [dict(s, level=2) for s in reader(q)["stories"]], "expected": []}
put_all(net, [H])
ok("smaller news does not ring", "alert" not in b.run()["news"][0])
# four levels, one format for the app and Telegram
def news(level, sites=("Economic Times", "Mint markets"), state=None, t="2027-01-06T11:00"):
    net, b = make(ist(t), state)
    b.set = SET
    net.brain = lambda q: {"stories": [dict(s, level=level) for s in reader(q)["stories"]], "expected": []}
    put_all(net, [H], names=sites)
    return net, b, b.run()
for level, en, mr, rings in ((4, "🔴 (IMP) ", "🔴 (महत्त्वाचे) ", True), (3, "🟠 ", "🟠 ", True), (2, "🟡 ", "🟡 ", False)):
    net, b, n = news(level)
    c = n["news"][0]
    ok(f"level {level}: the same start in the app and on Telegram", c["title"] == {"en": en + "Oil price rises 7%", "mr": mr + "तेलाचा भाव 7% वाढला"} and len(net.sent) == 1 and net.sent[0][1].startswith(en + "Oil price rises 7%\n\n"), (c["title"], net.sent))
    ok(f"level {level}: sound only for what can move the market", net.posts[0]["disable_notification"] == (not rings) and ("alert" in c) == rings, net.posts)
    ok(f"level {level}: title in bold", net.posts[0]["text"].encode("utf-16-le")[:net.posts[0]["entities"][0]["length"] * 2].decode("utf-16-le") == c["title"]["en"], net.posts)
    if rings:
        ok(f"level {level}: notification with the colour only", c["alert"]["title"]["mr"] == mr.split()[0] + " तेलाचा भाव 7% वाढला", c["alert"])
    ok(f"level {level}: the file is good", not cards.check(n), cards.check(n))
    b.run()
    ok(f"level {level}: sent once", len(net.sent) == 1)
net, b, n = news(4)
ok("Telegram has the order of a card in the app", net.sent[0][1].split("\n") == ["🔴 (IMP) Oil price rises 7%", ""] + [l["en"] for l in n["news"][0]["lines"]] + ["", "↑ Gold may rise a little", "↓ Nifty may fall", "", "Source: Economic Times, Mint"], net.sent)
net, b, n = news(3, ("Economic Times",))
ok("orange from one site waits for the second", n["news"] == [] and net.sent == [])
net, b, n = news(2)
b.state["cards"][0]["level"] = 3
b.run()
b.run()
ok("yellow became orange: once more, with sound", [(p["text"][0], p["disable_notification"]) for p in net.posts] == [("🟡", True), ("🟠", False)], net.posts)
for ev, t, head in (("us_jobs", "2027-01-08T18:31", "🔴 (IMP) Today 7:00 PM: US jobs report\n"), ("in_gdp", "2027-01-07T15:31", "🟠 Today 4:00 PM: Growth of India (GDP)\n")):
    net, b = make(ist(t))
    b.set = SET
    b.remind(net.now())
    ok("reminder: " + ev, len(net.sent) == 1 and net.sent[0][1].startswith(head) and not net.posts[0]["disable_notification"], net.sent)
    c = next(c for c in b.file()["coming"] if c["id"].startswith(ev))
    ok("the same in the app: " + ev, c["title"]["en"] == head.split("Today")[0] + head.split(": ")[1].strip() and c["alert"]["title"]["en"].startswith(head[0] + " Today") and "IMP" not in c["alert"]["title"]["en"], c)
one = {"id": "s1", "rule": "share_move", "side": "a", "level": 1, "when": iso(ist("2027-01-06T10:00")), "first": iso(ist("2027-01-06T10:00")), "title": {"en": "Cupid", "mr": "Cupid"}, "lines": [], "heads": [], "sources": [{"name": "NSE", "url": "https://x.in", "official": True}], "share": {"name": "Cupid"}, "reasons": []}
net, b = make(ist("2027-01-06T11:00"))
b.set = SET
b.state["cards"] = [one]
n = b.run()
ok("one company: green, without a sound", n["news"][0]["title"]["mr"].startswith("🟢 Cupid") and net.sent[0][1].startswith("🟢 Cupid") and net.posts[0]["disable_notification"] and "alert" not in n["news"][0], net.sent)
net, b = make(ist("2027-01-06T11:00"))
b2 = run.make(net, {"told": {"card-a": iso(ist("2027-01-06T10:00"))}, "weekly": "2027-01-06", "evening": "2027-01-06", "look": "2027-01-06", "cards": [dict(one, level=2), {k: v for k, v in {**one, "id": "a", "rule": "crude", "level": 3, "lines": [{"en": "a", "mr": "अ"}]}.items() if k != "share"}, {k: v for k, v in {**one, "id": "c", "rule": "trade", "level": 2, "lines": [{"en": "a", "mr": "अ"}]}.items() if k != "share"}]})
ok("old saved cards get the new levels", [c["level"] for c in b2.state["cards"]] == [1, 4, 2] and b2.state["levels"] == 4, b2.state["cards"])
b2.run()
ok("what was sent before is not sent again", sorted(t.split("\n")[0][:1] for _, t in net.sent) == ["🟡", "🟢"], net.sent)
again = run.make(net, json.loads(json.dumps(b2.state)))
ok("the change of the old levels happens once", [c["level"] for c in again.state["cards"]] == [1, 4, 2])
ok("an empty title stays empty", cards.mark({"level": 4, "title": {"en": "x", "mr": ""}}, SET)["title"] == {"en": "🔴 (IMP) x", "mr": ""})
ok("the quiet hours stand in the file", b.file()["quiet"] == ["22:00", "07:00"])

# who gets what on Telegram
from bot.telegram import Telegram
class Post:
    def __init__(self, bad=()):
        self.out, self.bad = [], bad
    def now(self):
        return ist("2027-01-08T19:05")
    def text(self, url, data=None):
        if data["chat_id"] in self.bad:
            raise RuntimeError("403 for " + url)
        self.out.append((data["chat_id"], data["text"]))
def post(ids, bad=()):
    p = Post(bad)
    t = Telegram(p, {"told": {}}, "99:telegram-test", ids)
    t.once("card-1", "News")
    t.problem("x", "Broken")
    return p.out
ok("channel: news only there, problems only for the owner", post("111,@news_x") == [("@news_x", "News"), ("111", "⚠ Broken")], post("111,@news_x"))
ok("no channel yet: the owner gets both", post("111") == [("111", "News"), ("111", "⚠ Broken")])
ok("the same if the channel stands first, or has a number", post("@news_x, 111") == [("@news_x", "News"), ("111", "⚠ Broken")] and post("-100777 111") == [("-100777", "News"), ("111", "⚠ Broken")])
ok("a friend gets no problems", [i for i, t in post("111,222") if t.startswith("⚠")] == ["111"])
ok("only a channel: it gets no problems", post("@news_x") == [("@news_x", "News")])
x = post("111,@news_x,222", bad=("@news_x",))
ok("channel does not work: the others get the news, the owner a hint", [i for i, _ in x] == ["111", "222", "111"] and "chat 2 of TELEGRAM_CHAT_IDS" in x[0][1] and "administrator" in x[0][1] and not any("telegram-test" in t or "news_x" in t for _, t in x), x)
ok("owner blocked the bot: the channel still gets the news, no endless messages", post("111,@news_x", bad=("111",)) == [("@news_x", "News")])

x = post("111,@news_x", bad=("@news_x",))
ok("only the channel, and it does not work: hint and the news go to the owner", [i for i, _ in x] == ["111"] * 3 and "administrator" in x[0][1] and x[1][1] == "News", x)
ok("nobody can be reached: no endless messages", post("111,@news_x", bad=("111", "@news_x")) == [])

# ---------- 12. saving on GitHub, played with a local project ----------
import shutil, subprocess, tempfile
from bot import store
tmp = tempfile.mkdtemp()
sh = lambda *a, cwd=tmp: subprocess.run(a, cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()
sh("git", "init", "--bare", "-b", "main", "origin.git")
sh("git", "clone", "-q", tmp + "/origin.git", "work")
W = tmp + "/work"
os.makedirs(W + "/.github")
open(W + "/readme", "w").write("x")
for a in (("add", "."), ("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "first"), ("push", "-q", "origin", "HEAD:main")):
    sh("git", *a, cwd=W)
store.HERE, store.log = W, lambda *a: None
os.environ.update(GITHUB_REPOSITORY="x/market-news", GITHUB_TOKEN="ghs_test-token-1")
g = store.GitHub(None)
calls = []
g.api = lambda m, p, data=None: calls.append((m, p)) or '{"state": "active"}'
ok("first start: no state", g.load() is None)
g.save({"a": "पहिले"}, {"v": 1, "x": "बातमी"})
g.save({"a": "दुसरे"}, {"v": 1, "x": "बातमी 2"})
ok("branch data: always one commit with 3 files", sh("git", "rev-list", "--count", "data", cwd=tmp + "/origin.git") == "1" and sh("git", "ls-tree", "--name-only", "data", cwd=tmp + "/origin.git").split() == [".nojekyll", "news.json", "state.json"])
g2 = store.GitHub(None); g2.api = g.api
ok("the next run reads the saved state", g2.load() == {"a": "दुसरे"})
g2.save({"a": 3}, None)
ok("file with a mistake: the last good news stays", json.loads(sh("git", "show", "data:news.json", cwd=tmp + "/origin.git"))["x"] == "बातमी 2" and json.loads(sh("git", "show", "data:state.json", cwd=tmp + "/origin.git")) == {"a": 3})
try:
    g2.save({"a": "ghs_test-token-1"}, None); ok("a key in a file stops the save", False)
except RuntimeError as e:
    ok("a key in a file stops the save", "ghs_" not in str(e))
st = {}
g2.monthly(st, ist("2027-01-05T10:00")); g2.monthly(st, ist("2027-01-20T10:00"))
ok("one small commit a month", sh("git", "rev-list", "--count", "main", cwd=tmp + "/origin.git") == "2" and st["monthly"] == "2027-01")
ok("Pages is started", ("POST", "pages/builds") in calls)
sh("git", "remote", "set-url", "origin", tmp + "/nothing.git", cwd=W)
try:
    store.GitHub(None).load(); ok("GitHub does not answer: the run stops, nothing is overwritten", False)
except RuntimeError:
    ok("GitHub does not answer: the run stops, nothing is overwritten", True)
shutil.rmtree(tmp)

# ---------- 13. the long run around an event ----------
saves = []


class Box:
    def __init__(self, *a): pass
    def load(self): return {"weekly": "2027-01-08", "evening": "2027-01-08", "look": "2027-01-08", "results": {"in_gdp-2027-01-07": {}}}
    def save(self, state, news): saves.append((net.t, [c["id"] for c in news["news"]]))


def long_run(start, number_at):
    global net
    saves.clear()
    net = FakeNet(ist(start))
    net.brain = reader
    net.pages["hc-ping"] = b"ok"
    net.pages["api.bls.gov"] = lambda d: bls(250)(d) if number_at and net.t >= ist(number_at) else read("blsjobs2.json")
    run.Net, run.Folder = lambda n: net, Box
    os.environ.pop("GITHUB_ACTIONS", None)
    os.environ["HEALTHCHECK_URL"] = "https://hc-ping.com/test"
    sys.argv = ["run.py"]
    run.main()
    return net.t


end = long_run("2027-01-08T18:25", "2027-01-08T19:01")
hit = next(t for t, c in saves if "us_jobs-2027-01-08" in c)
ok("result is out at most 2 minutes after it exists", hit - ist("2027-01-08T19:01") <= timedelta(minutes=2), hit)
ok("then the run ends", end - hit < timedelta(minutes=1))
ok("normal checks go on while it waits", len(saves) >= 3, [t.strftime("%H:%M") for t, _ in saves])
end = long_run("2027-01-08T18:25", None)
ok("no number: waits at most 45 minutes", ist("2027-01-08T19:44") <= end <= ist("2027-01-08T19:48"), end)
end = long_run("2027-01-08T15:00", None)
ok("no event near: one short run", end == ist("2027-01-08T15:00") and len(saves) == 1, (end, len(saves)))

print(f"{good} good, {bad} wrong")
if __name__ == "__main__":
    sys.exit(bad > 0)
