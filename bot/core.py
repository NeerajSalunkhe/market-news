"""One run: read, sort, ask Gemini, make cards, check events, evening check."""
import re
from collections import Counter
from datetime import date, datetime, timedelta
from . import cards, events, feeds, nse, words
from .gemini import HEADLINES, REASONS, TONE, Gemini, prompt
from .telegram import Telegram
from .util import IST, at, iso, key, log, short, why

MOVED = re.compile(r"share|stock|scrip|crash|plunge|tumble|slump|surge|soar|zoom|rall|tank|fall|drop|circuit|block deal|stake|probe|sebi|result|profit|loss", re.I)


def fresh():
    return {"v": 1, "last_good": None, "seen": {}, "heads": [], "queue": [], "cards": [], "dropped": [], "sources": {}, "gemini": {}, "dates": {}, "expected": {}, "results": {}, "last": {},
            "told": {}, "actions": {}, "counts": {}, "weekly": None, "evening": None, "look": None, "levels": 4}


class Bot:
    def __init__(self, net, rules, sources, settings, cfg, state, secrets):
        self.net, self.rules, self.sources, self.set, self.cfg = net, rules, sources, settings, cfg
        self.state = {**fresh(), **(state or {})}
        if state and "levels" not in state:  # saved before 2 January 2027, when there were only the levels 3 and 2. Can go later
            for c in self.state["cards"]:
                c["level"] = 1 if "share" in c else c["level"] + 1 if c["level"] == 3 or c.get("event") else 2
        self.by = {r["id"]: r for r in rules["rules"]}
        self.secrets = secrets
        self.tg = Telegram(net, self.state, secrets.get("TELEGRAM_BOT_TOKEN"), secrets.get("TELEGRAM_CHAT_IDS"))
        self.gem = Gemini(net, settings, self.state, self.tg.problem, secrets.get("GEMINI_API_KEY"))

    # ---------- sorting headlines ----------

    def drop(self, i, reason, now, rules=()):
        self.state["dropped"].append({"when": iso(now), "title": i["title"][:200], "site": i["site"], "url": i["url"], "rules": list(rules), "why": reason})

    def nifty_names(self):
        return self.state.get("nifty50") or list(self.set["short_names"].values())

    def big_names(self):
        n = [self.set["short_names"].get(s, s) for s in self.state.get("biggest") or self.set["biggest"]]
        return n + (["L&T"] if "Larsen & Toubro" in n else [])

    def near_event(self, ev, now, before_h, after_h):
        """Key of an event of this kind close to now."""
        for e, d, t in events.all_events(self.cfg, self.state):
            if e == ev and t - timedelta(hours=before_h) <= now <= t + timedelta(hours=after_h):
                return f"{e}-{d}"
        return None

    def sort(self, items, now):
        """Step 3: takes out everything without a word of the table, tips, reports and doubles."""
        L = self.rules["limits"]
        for i in items:
            full = i["title"] + ". " + i["text"]
            if MOVED.search(i["title"]):
                self.state["heads"].append({"t": i["title"][:200], "u": i["url"], "s": i["site"], "w": iso(i["when"])})
            if i["feed"] == "RBI" and re.search(r"meeting schedule of the monetary policy committee", i["title"], re.I):
                try:
                    events.rbi_list(self.net, i, self.cfg, self.state, now, self.tg.problem)
                except Exception as e:
                    log("RBI dates not read:", why(e))
            ids = words.rules_of(i["title"], self.rules, self.big_names())
            if not ids:
                c = self.state["counts"]
                c[now.astimezone(IST).date().isoformat()] = c.get(now.astimezone(IST).date().isoformat(), 0) + 1
                continue
            reason = words.drop(i["title"], self.rules)
            expect = [r for r in ids if "event" in self.by[r] and words.expects(i["title"], self.by[r]) and events.next_for_expected(r, self.cfg, self.state, now, L["expected_days_before"])]
            if reason and not (expect and reason == "forecast or opinion"):
                self.drop(i, reason, now, ids)
                continue
            keep = []
            for r in ids:
                if self.by[r].get("official"):
                    reason = "the number comes only from the official source"
                elif r == "budget" and not self.near_event("budget", now, 0, 36):
                    reason = "not the Budget itself"
                elif not words.enough(self.by[r], full, words.has(i["title"], self.nifty_names()), L):
                    reason = "below the limit of the rule " + r
                else:
                    keep.append(r)
            if not keep and not expect:
                self.drop(i, reason, now, ids)
                continue
            q = {"k": i["k"], "title": i["title"][:220], "text": i["text"][:180], "url": i["url"], "site": i["site"], "official": i["official"], "when": iso(i["when"]), "rules": keep, "expect": expect, "tries": 0}
            if not self.join_old(q, now):
                self.state["queue"].append(q)
        old = [q for q in self.state["queue"] if at(q["when"]) < now - timedelta(hours=60)]
        for q in old:
            self.drop(q, "waited too long in the queue", now, q["rules"])
        self.state["queue"] = [q for q in self.state["queue"] if q not in old][-400:]

    def join_old(self, q, now):
        """The same headline from one more site: only the source is new, Gemini is not needed."""
        t = words.tokens(q["title"])
        for c in self.state["cards"]:
            if c["rule"] in q["rules"] and at(c["when"]) > now - timedelta(hours=48) and not c.get("event"):
                for h in c["heads"]:
                    if words.alike(t, words.tokens(h)) and not words.numbers(q["title"]) - words.numbers(" ".join(c["heads"])):
                        self.add_source(c, q)
                        return True
        return False

    @staticmethod
    def add_source(c, q):
        if q["title"] not in c["heads"]:
            c["heads"] = (c["heads"] + [q["title"]])[-12:]
        if q["url"] not in [s["url"] for s in c["sources"]]:
            c["sources"] = (c["sources"] + [{"name": q["site"], "url": q["url"], "official": q["official"]}])[:10]

    # ---------- Gemini: headlines ----------

    def groups(self, qs):
        out = []
        for q in qs:
            t = words.tokens(q["title"])
            for g in out:
                if words.alike(t, g["t"]) and not words.numbers(q["title"]) ^ words.numbers(g["q"][0]["title"]):
                    g["q"].append(q)
                    break
            else:
                out.append({"t": t, "q": [q]})
        return out

    def question(self, gs, now, note=""):
        t = ["TABLE OF RULES (id | counts only if | side a | side b):"]
        for r in self.rules["rules"]:
            if not r.get("official"):
                t.append(f"{r['id']} | {r['name']['en']}: {r['only_if']} | {r['a']['means']} | {r['b']['means']}")
        t += ["", "The 10 biggest Nifty companies: " + ", ".join(self.big_names()), "", "CARDS ALREADY SHOWN (id | title | what):"]
        old = [c for c in self.state["cards"] if at(c["when"]) > now - timedelta(days=4) and not c.get("hidden")]
        t += [f"{c['id']} | {c['title']['en']} | {c['lines'][0]['en'] if c.get('lines') else ''}" for c in old] or ["none"]
        soon = [f"{e} on {d}" for e, d, x in events.all_events(self.cfg, self.state) if now < x <= now + timedelta(days=self.rules["limits"]["expected_days_before"])]
        t += ["", "EVENTS OF THE NEXT DAYS (for expected): " + (", ".join(soon) or "none"), "", note or "NEW HEADLINES (number | time in India | sites | headline — start of the text):"]
        for n, g in enumerate(gs, 1):
            q = g["q"][0]
            names = ", ".join(dict.fromkeys(x["site"] for x in g["q"]))
            t.append(f"{n} | {at(q['when']).astimezone(IST).strftime('%d %b %H:%M')} | {names} | {q['title']}" + (f" — {q['text']}" if q["text"] and q["text"].lower() not in q["title"].lower() else ""))
        return "\n".join(t)

    def headlines(self, now, look=None, example=False):
        """Step 4 and 5: all new headlines in one request, then cards."""
        qs = look if look is not None else self.state["queue"]
        if not qs:
            return False
        important = look is None and any(words.has(q["title"], self.rules["urgent"]) for q in qs)
        if look is None and not self.gem.due(now, self.set["market_holidays"]):
            return False
        gs = self.groups(qs)[-80:]
        note = "LEFT OUT TODAY. Choose only a story that was clearly left out by mistake (number | time in India | sites | headline):" if look is not None and not example else ""
        ask = lambda more="": self.gem.ask(prompt("headlines.txt") + "\n\n" + prompt("headlines_more.txt"), self.question(gs, now, note) + more, HEADLINES, important=important)
        a = ask()
        if self.not_marathi(a):  # happens now and then, mostly with many headlines: ask once more at once
            log("English in", self.not_marathi(a), "Marathi texts, asking again")
            b = ask("\n\nIMPORTANT: title_mr, what_mr and why_mr must be Marathi sentences in Devanagari letters. Your last answer had English there.")
            a = b if isinstance(b, dict) and self.not_marathi(b) < self.not_marathi(a) else a
        if not isinstance(a, dict) or not isinstance(a.get("stories"), list):
            return False  # nothing is lost: the headlines stay in the queue
        log("Gemini chose", len(a["stories"]), "stories from", len(gs), "headlines")
        if look is None:
            self.state["gemini"]["last_headlines"] = iso(now)
        used, failed, again = set(), {}, False
        for s in a["stories"]:
            try:
                s.update({f: words.marathi(s[f]) for f in ("title_mr", "what_mr", "why_mr") if isinstance(s.get(f), str)})
                ids = [n for n in dict.fromkeys(s["ids"]) if n not in used]
                bad = self.right_side(s, [q["title"] for n in ids if isinstance(n, int) and 1 <= n <= len(gs) for q in gs[n - 1]["q"]]) or self.wrong(s, gs, ids, now)
            except Exception as e:
                ids, bad = [], "answer not readable: " + why(e)
            if bad:
                f = bad.lstrip("!").split(" ")[0]
                log("story not taken:", bad, "|", s.get("title_en") if isinstance(s, dict) else "", "|", str(s.get(f, ""))[:160] if isinstance(s, dict) else "")
                right = [n for n in ids if isinstance(n, int) and 1 <= n <= len(gs)]
                failed.update({n: bad for n in right})
                again = again or not right  # nobody knows which headline it was: ask for all of them once more
                continue
            used.update(ids)
            self.take(s, [q for n in ids for q in gs[n - 1]["q"]], now)
        for x in a.get("expected") or []:
            try:
                self.take_expected(x, gs, now)
            except Exception as e:
                log("expected number not taken:", why(e))
        if look is not None:
            return True
        keep = []
        for n, g in enumerate(gs, 1):
            for q in g["q"]:
                if n in used:
                    continue
                if q["tries"] < 1 and (not failed[n].startswith("!") if n in failed else again):
                    q["tries"] += 1
                    keep.append(q)
                elif q["rules"]:
                    self.drop(q, failed[n].lstrip("!") if n in failed else "Gemini: no clear fit with the table", now, q["rules"])
        inside = {id(q) for g in gs for q in g["q"]}
        self.state["queue"] = [q for q in self.state["queue"] if id(q) not in inside] + keep
        return True

    @staticmethod
    def not_marathi(a):
        """How many Marathi texts of the answer have no Marathi letter."""
        ss = a.get("stories") if isinstance(a, dict) else None
        return sum(not re.search(r"[\u0900-\u097F]", str(s.get(f, ""))) for s in ss if isinstance(s, dict) for f in ("title_mr", "what_mr", "why_mr")
                   if not (f == "title_mr" and s.get("rule") == "share_move")) if isinstance(ss, list) else 0

    def right_side(self, s, titles):
        """Gemini sometimes mixes up the two sides. A clear headline decides: a wrong arrow is worse than no card."""
        r = self.by.get(s["rule"])
        found = [words.side(r, t, self.rules) for t in titles] if r else []
        sure = {x for x, both in found if x and not both} or {x for x, _ in found if x}
        if len(sure) == 1:
            x, mixed = next(iter(sure)), not any(y and not both for y, both in found)
            if x != s["side"]:
                if mixed:  # words for up and down in one headline, and Gemini reads it the other way
                    return "direction not clear"
                log("side corrected:", s["rule"], s["side"], "->", x, "|", titles[0][:80])
                s["side"] = x
        elif len(sure) == 2:
            votes = [x for x, both in found if x and not both] or [x for x, _ in found if x]
            if votes.count(s["side"]) * 2 <= len(votes):
                return "headlines say both directions"
        elif s["rule"] in ("share_move", "crude", "rupee", "us_market", "market_move") and s["side"] == "unclear":
            return "direction not clear"
        return None

    def wrong(self, s, gs, ids, now):
        """Step 7 for one story. A text with "!" in front is a final no, without it Gemini is asked once more."""
        r = self.by.get(s["rule"])
        if not r:
            return "unknown rule"
        if not ids or not all(isinstance(n, int) and 1 <= n <= len(gs) for n in ids):
            return "unknown headline number"
        qs = [q for n in ids for q in gs[n - 1]["q"]]
        given = " . ".join(q["title"] + " . " + q["text"] for q in qs)
        if r.get("official"):
            return "!the number comes only from the official source"
        if s["rule"] in ("fed", "rbi", "budget"):
            k = self.near_event(s["rule"], now, 0, 24 if s["rule"] != "budget" else 36)
            if s["rule"] == "budget" and not k:
                return "!not the Budget itself"
            if k and s["rule"] != "budget" and k in self.state["results"]:
                return "!already on the card of the event"
        if not words.enough(r, given, words.has(given, self.nifty_names()), self.rules["limits"]):
            return "!below the limit of the rule " + s["rule"]
        if s["side"] not in ("a", "b", "unclear") or s["level"] not in (2, 3, 4):
            return "side or level"
        for l in ("en", "mr"):
            for f, most in (("title", 13), ("what", 26), ("why", 30)):
                x = s[f"{f}_{l}"]
                if not isinstance(x, str) or not x.strip():
                    return f"{f}_{l} is empty"
                if len(x.split()) > most:
                    return f"{f}_{l} is too long"
                if re.search(r"[<>{}]|https?:", x):
                    return f"{f}_{l} has strange signs"
                if (f != "title" or s["rule"] != "share_move") and bool(re.search(r"[\u0900-\u097F]", x)) != (l == "mr"):
                    return f"{f}_{l} has the wrong language"
                if l == "mr" and words.HINDI.search(x):
                    return f"{f}_mr has Hindi words"
                n = words.invented(x, given)
                if n:
                    return f"{f}_{l} has a number that is not in the headlines: {short(n[0])}"
        return None

    def take(self, s, qs, now):
        """A good story: a new card, or an update of an old one."""
        rule, r, cs = s["rule"], self.by[s["rule"]], self.state["cards"]
        clean = lambda x: words.tidy(words.plain_words(x.strip()))
        lines = [{"en": clean(s["what_en"]), "mr": clean(s["what_mr"])}, {"en": clean(s["why_en"]), "mr": clean(s["why_mr"])}]
        title = {"en": clean(s["title_en"]).rstrip("."), "mr": clean(s["title_mr"]).rstrip(".")}
        day = now.astimezone(IST).date().isoformat()
        ev = self.near_event(rule, now, 0, 24 if rule != "budget" else 36) if rule in ("fed", "rbi", "budget") else None
        old = next((c for c in cs if c["id"] == (ev or s["same_as"]) and not c.get("hidden")), None)
        if not old and r.get("daily"):
            old = next((c for c in cs if c["rule"] == rule and c["side"] == s["side"] and not c.get("hidden") and at(c["when"]) > now - timedelta(hours=20)
                        and c.get("gold", False) == self.about_gold(rule, qs)), None)
        if not old and rule == "share_move":
            old = next((c for c in cs if "share" in c and nse.finder(c["share"]["name"], c["share"].get("symbol", "")) and not c.get("hidden") and at(c["when"]) > now - timedelta(days=self.rules["limits"]["same_share_days"])
                        and nse.finder(c["share"]["name"], c["share"].get("symbol", "")).search(qs[0]["title"])), None)
        if old:
            news = words.numbers(" ".join(q["title"] for q in qs)) - words.numbers(" ".join(old["heads"]))
            for q in qs:
                self.add_source(old, q)
            if "share" not in old and not old.get("nse") and (old["side"] != s["side"] or s["level"] > old["level"] or news):
                old.update(title=title, lines=lines, side=s["side"], level=max(s["level"], old["level"]), when=iso(now))
            return old
        c = {"id": ev or f"{rule}-{day}-{qs[0]['k'][:4]}", "rule": rule, "side": s["side"], "level": r["event"]["level"] if ev else s["level"], "when": iso(now), "first": iso(now), "title": title, "lines": lines, "heads": [], "sources": []}
        if rule == "share_move":
            c.update(level=1, share={"name": title["en"]}, reasons=[], side=s["side"] if s["side"] != "unclear" else "a")
            c["share"]["nifty"] = words.has(title["en"], self.nifty_names())
        if rule == "market_move":
            c["gold"] = self.about_gold(rule, qs)
        for q in qs:
            self.add_source(c, q)
        cs.append(c)
        log("new card:", c["id"], "|", title["en"], "|", ", ".join(cards.sites(c)))
        return c

    @staticmethod
    def about_gold(rule, qs):
        t = " ".join(q["title"] for q in qs)
        return rule == "market_move" and bool(re.search(r"\bgold\b", t, re.I)) and not re.search(r"nifty|sensex", t, re.I)

    def take_expected(self, x, gs, now):
        k = events.next_for_expected(x["event"], self.cfg, self.state, now, self.rules["limits"]["expected_days_before"]) if x["event"] in self.cfg else None
        if not k or not 1 <= x["id"] <= len(gs):
            return
        for q in gs[x["id"] - 1]["q"]:
            if events.good_expected(x, q["title"] + ". " + q["text"], x["event"]):
                xs = self.state["expected"].setdefault(k, [])
                xs[:] = [y for y in xs if (y["name"], y["kind"]) != (q["site"], x["kind"])] + [{"number": x["number"], "kind": x["kind"], "name": q["site"], "url": q["url"], "when": q["when"]}]
                log("expected number:", k, x["kind"], x["number"], q["site"])

    # ---------- events ----------

    def remind(self, now):
        for ev, d, t in events.coming(self.cfg, self.state, now, 1):
            if timedelta(0) < t - now <= timedelta(minutes=self.set["remind_before_event_minutes"] + 1):
                c = cards.coming_card(ev, d, t, self.rules, self.cfg, self.state, self.set)
                self.tg.once(f"remind-{ev}-{d}", *cards.message(cards.mark({**c, "title": c["alert"]["title"]}, self.set), self.rules))

    def tone(self, ev, res):
        """Did the words of the central bank become stricter or softer? One request."""
        old = events.last_of(ev, self.cfg, self.state).get("page")
        try:
            t = events.plain(self.net.text(old))
            a = t.find("approved the following statement") if ev == "fed" else t.find("2. After")
            a = self.gem.ask(prompt("tone.txt"), "LAST TEXT:\n" + t[max(0, a):][:6000] + "\n\nNEW TEXT:\n" + res["text"], TONE, important=True)
            return a.get("tone") if isinstance(a, dict) else None
        except Exception as e:
            log("words of the bank not compared:", why(e))
            return None

    def results(self, now):
        """Official numbers of events whose time has come. True if something new came."""
        new = False
        for ev, d, t in events.all_events(self.cfg, self.state):
            k = f"{ev}-{d}"
            if not t <= now <= t + timedelta(hours=72) or k in self.state["results"]:
                continue
            if ev == "budget":
                if any(c["id"] == k and cards.visible(c, self.rules) for c in self.state["cards"]):
                    self.state["results"][k] = {"seen": iso(now)}
                    new = True
                continue
            res = events.result(ev, d, self.net, self.sources, self.cfg, self.state, self.secrets.get("BLS_API_KEY"), now)
            if not res:
                if now > t + timedelta(minutes=self.set["wait_after_event_minutes"]):
                    self.tg.problem("result-" + k, f"No official number yet for {self.by[ev]['name']['en']} ({d}). The program tries again in every run.")
                continue
            kind = events.basis(ev, d, self.cfg, self.state)
            tone = None
            if ev in ("fed", "rbi") and events.side_of(ev, "change", res["change"], kind[1], 0) is None:
                tone = self.tone(ev, res)
            title, lines, side = events.after(ev, d, res, {**self.by, "texts": self.rules["texts"]}, self.cfg, self.state, tone)
            src = dict(self.cfg[ev]["source"], official=True)
            if res.get("page"):
                src["url"] = res["page"]
            card = {"id": k, "rule": ev, "side": side, "level": self.by[ev]["event"]["level"], "when": iso(now), "first": iso(now), "title": title, "lines": lines, "heads": [], "sources": [src], "event": True}
            self.state["cards"] = [c for c in self.state["cards"] if c["id"] != k] + [card]
            self.state["results"][k] = {x: y for x, y in res.items() if x != "text"}
            self.state["last"][ev] = {**events.last_of(ev, self.cfg, self.state), **{x: y for x, y in res.items() if x in ("month", "year", "quarter", "rate", "page")}}
            log("event result:", k, title["en"], "|", lines[0]["en"])
            self.tell(cards.mark(cards.news_card(card, self.rules), self.set))
            new = True
        return new

    def waiting(self, now):
        """Events for which this run stays on."""
        a, b = timedelta(minutes=self.set["wait_before_event_minutes"]), timedelta(minutes=self.set["wait_after_event_minutes"])
        return [(e, d, t) for e, d, t in events.all_events(self.cfg, self.state) if e != "budget" and t - a <= now <= t + b and f"{e}-{d}" not in self.state["results"]]

    def tell(self, c):
        """One card of the file to Telegram. Once more only if it became more important. Yellow and green come without a sound."""
        k = "card-" + c["id"]
        if k not in self.state["told"] and not any(f"{k}-{n}" in self.state["told"] for n in range(c["level"], 5)):
            self.tg.once(f"{k}-{c['level']}", *cards.message(c, self.rules), quiet=c["level"] < 3)

    # ---------- shares ----------

    def links_for(self, s, now):
        """Newest articles about one share, each site once."""
        f, out = nse.finder(s["name"], s.get("symbol", "")), {}
        if f:
            for h in sorted(self.state["heads"], key=lambda h: h["w"], reverse=True):
                if f.search(h["t"]) and h["s"] not in out and not re.search(r"stocks? to|buy or sell|target", h["t"], re.I):
                    out[h["s"]] = h
        return list(out.values())[:3]

    def reasons(self, cs, now, said=None):
        """Why did these shares move? At most 3 shares in one request, with their links."""
        links, t = [], []
        for c in cs[:3]:
            s, mine = c["share"], self.links_for(c["share"], now)
            text = " / ".join((said or {}).get(s.get("symbol"), [])[:4])
            if not mine and not text:
                continue
            p = f"{(s['close'] / s['base'] - 1) * 100:+.1f}% in {s['days']} days" if "close" in s else "a big " + ("fall" if c["side"] == "a" else "rise") + " today"
            t += [f"SHARE {s.get('symbol') or s['name']}: {s['name']}, {p}"]
            for h in mine:
                links.append(h)
                t.append(f"link {len(links)}: {h['u']} ({h['t']})")
            t += [f"announcement of the company (0): {text}"] if text else []
            c["asked"] = (c.get("asked") or [])[-5:] + [iso(now)]
        if not t:
            return
        a = self.gem.ask(prompt("reasons.txt"), "\n".join(t), REASONS, links=True, share=True)
        if not isinstance(a, dict):
            return
        for x in a.get("shares") or []:
            c = next((c for c in cs if x.get("symbol") in (c["share"].get("symbol"), c["share"]["name"])), None)
            if not c:
                continue
            good = []
            for r in x.get("reasons") or []:
                en, mr = str(r.get("en", "")).strip(), str(r.get("mr", "")).strip()
                en, mr = words.plain_words(en or ""), words.plain_words(words.marathi(mr or ""))
                ok = en and mr and re.search(r"[\u0900-\u097F]", mr) and not re.search(r"[\u0900-\u097F]|[<>{}]|\d", en) and not re.search(r"[<>{}]|[\d०-९]", mr) and not words.HINDI.search(mr) and len(en.split()) < 26
                names = {links[n - 1]["s"] for n in r.get("links") or [] if isinstance(n, int) and 1 <= n <= len(links)}
                own = 0 in (r.get("links") or []) and c["share"].get("symbol") in (said or {})
                if ok and (names or own):
                    good.append({"en": en, "mr": mr, "sites": len(names) + 2 * own, "names": sorted(names) + (["NSE"] if own else [])})
            if good:
                c["reasons"] = sorted(good, key=lambda r: -r["sites"])[:self.rules["limits"]["most_reasons"]]
                for h in links:
                    if any(h["s"] in r["names"] for r in c["reasons"]):
                        self.add_source(c, {"title": h["t"], "url": h["u"], "site": h["s"], "official": False})

    def missing_reasons(self, now):
        """A share card without a reason: ask again when there is a new article about it."""
        cs = []
        for c in self.state["cards"]:
            if "share" in c and not c.get("hidden") and not c.get("reasons") and at(c["when"]) > now - timedelta(days=2):
                last = (c.get("asked") or [None])[-1]
                l = self.links_for(c["share"], now)
                if l and (not last or max(h["w"] for h in l) > last) and len([a for a in c.get("asked") or [] if at(a) > now - timedelta(hours=20)]) < 3:
                    cs.append(c)
        if cs and self.gem.allowed(share=True):
            self.reasons(cs, now)

    def work_days(self, a, b):
        """Trading days from a to b, both included."""
        n, d = 0, date.fromisoformat(a)
        while d.isoformat() <= b:
            n += d.weekday() < 5 and d.isoformat() not in self.set["market_holidays"]
            d += timedelta(days=1)
        return n

    def evening(self, now):
        """About 7:00 PM: all shares from the official NSE file."""
        t = now.astimezone(IST)
        day = t.date().isoformat()
        if t.strftime("%H:%M") < self.set["evening_check"] or t.weekday() > 4 or day in self.set["market_holidays"] or self.state["evening"] == day:
            return False
        try:
            files = nse.unpack(self.net.get(self.sources["pages"]["nse_file"].format(ddmmyy=t.strftime("%d%m%y")), timeout=60))
            d = nse.Day(files, {**self.full_names(), **self.set["short_names"]})
            if not d.check():
                raise ValueError("file not complete")
        except Exception as e:
            log("NSE file not read:", why(e))
            if t.hour >= 22:
                self.tg.problem("nse", f"The NSE file of {day} could not be read ({why(e)}). Big share moves of today were not checked.")
            return False
        self.state["evening"] = day
        self.evening_with(d, day, now)
        return True

    def full_names(self):
        """Full company names from the NSE list; the price file cuts them off."""
        try:
            return {r["SYMBOL"]: nse.nice_name(r["NAME OF COMPANY"], "", {}) for r in nse.rows(self.net.text(self.sources["pages"]["nse_names"]))}
        except Exception as e:
            log("NSE names not read:", why(e))
            return {}

    def evening_with(self, d, day, now):
        L, st = self.rules["limits"], self.state
        for s, a in d.actions.items():
            st["actions"][s] = [x for x in st["actions"].get(s, []) if x not in a] + a
        nifty = [s for s in d.shares.values() if s["nifty"]]
        st["nifty50"] = sorted({s["name"] for s in nifty})
        if all(s["cap"] for s in nifty):
            st["biggest"] = [s["symbol"] for s in sorted(nifty, key=lambda s: -s["cap"])[:10]]
        good, left = nse.big_moves(d, day, st["actions"], L)
        for s in left:
            self.drop({"title": f"{s['name']} {s['percent']:+.1f}%", "site": "NSE", "url": self.sources["pages"]["nse_file"]}, "bonus, split or similar: " + s["why"], now, ["share_move"])
            if s["why"].startswith("price jumped"):
                self.tg.problem("jump-" + s["symbol"], f"{s['symbol']} {s['percent']:+.1f}% overnight, not shown. Maybe a bonus or split that is not in the NSE file.")
        src = {"name": "NSE", "url": "https://www.nseindia.com/all-reports", "official": True}
        for c in [c for c in st["cards"] if "share" in c and "symbol" not in c["share"] and c["when"][:10] == day]:  # cards from the headlines of today
            f = nse.finder(c["share"]["name"], "")
            hit = [s for s in d.shares.values() if f and f.search(s["name"])] or [s for s in d.shares.values() if any((nse.finder(s["name"], s["symbol"]) or re.compile("$^")).search(h) for h in c["heads"])]
            best = next((s for s in good if s["symbol"] in {h["symbol"] for h in hit}), None)
            if best:
                c["share"]["symbol"] = best["symbol"]
                c["share"]["nifty"] = best["nifty"]
            elif len(hit) == 1:
                c["hidden"] = True
                self.drop({"title": c["title"]["en"], "site": "NSE", "url": src["url"]}, f"NSE file: {nse.percent(hit[0]['prev'], hit[0]['close']):+.1f}%, below the limits or a bonus or split", now, ["share_move"])
        todays = []
        for s in good:
            old = next((c for c in st["cards"] if "share" in c and not c.get("hidden") and c["share"].get("symbol") == s["symbol"] and at(c["first"]) > now - timedelta(days=L["same_share_days"] + 2)), None)
            if old and "base" in old["share"]:
                n = self.work_days(old["share"]["from"], day)
                if n <= L["same_share_days"]:
                    old["share"].update(close=s["close"], days=n)
                    old.update(when=iso(now), side="a" if s["close"] < old["share"]["base"] else "b")
                    todays.append(old)
                    continue
                old = None
            new = {"symbol": s["symbol"], "name": s["name"], "nifty": s["nifty"], "base": s["prev"], "close": s["close"], "from": day, "days": 1}
            if old:
                old["share"].update(new)
                old.update(when=iso(now), side="a" if s["percent"] < 0 else "b")
                self.add_source(old, {"title": "", "url": src["url"], "site": "NSE", "official": True})
                todays.append(old)
            elif len([c for c in todays if c["first"][:10] == day]) < L["share_cards_a_day"]:
                c = {"id": f"share_move-{day}-{s['symbol']}", "rule": "share_move", "side": "a" if s["percent"] < 0 else "b", "level": 1, "when": iso(now), "first": iso(now),
                     "title": {"en": s["name"], "mr": s["name"]}, "lines": [], "heads": [], "sources": [dict(src)], "share": new, "reasons": []}
                st["cards"].append(c)
                todays.append(c)
            else:
                self.drop({"title": f"{s['name']} {s['percent']:+.1f}%, ₹{s['crore']:.0f} crore", "site": "NSE", "url": src["url"]}, f"more than {L['share_cards_a_day']} shares today", now, ["share_move"])
        if todays:
            self.reasons(sorted(todays, key=lambda c: bool(c["reasons"])), now, d.said)
        for what, pair, need in (("nifty", d.nifty, L["nifty_percent"]), ("gold", d.gold, 2)):
            if not pair:
                continue
            p = nse.percent(*pair)
            if abs(p) >= need:
                self.market(what, p, pair, src, day, now)

    def market(self, what, p, pair, src, day, now):
        """Nifty or gold moved a lot: number from the NSE, reason from the headlines."""
        way, X, T = "down" if p < 0 else "up", self.rules["share_texts"], self.rules["texts"]
        old = next((c for c in self.state["cards"] if c["rule"] == "market_move" and not c.get("hidden") and c["first"][:10] == day and c.get("gold", False) == (what == "gold")), None)
        if what == "nifty":
            title, one = events.put(X["nifty_" + way], p=short(round(abs(p), 1))), events.put(X["nifty_line"], a=cards.price(pair[0]), b=cards.price(pair[1]))
        else:
            title, one = events.put(T["gold_" + way + "_title"], p=short(round(abs(p), 1))), T["gold_line"]
        lines = [one, old["lines"][1] if old else T["no_reason"]]
        side = "a" if p < 0 else "b"
        if old:
            old.update(title=title, lines=lines, side=side, when=iso(now), nse=True, level=4)
            self.add_source(old, {"title": "", "url": src["url"], "site": "NSE", "official": True})
        else:
            self.state["cards"].append({"id": f"market_move-{day}-{what}", "rule": "market_move", "side": side, "level": 4, "when": iso(now), "first": iso(now), "title": title, "lines": lines, "heads": [], "sources": [dict(src)], "gold": what == "gold", "nse": True})

    def second_look(self, now):
        """Once in the evening: all headlines of the day that had a word of the table but were left out."""
        t = now.astimezone(IST)
        day = t.date().isoformat()
        if t.strftime("%H:%M") < self.set["evening_check"] or self.state["look"] == day or not self.secrets.get("GEMINI_API_KEY"):
            return
        skip = ("bonus", "more than", "the number comes", "NSE file", "already", "!")
        qs = [{"k": key(x["title"]), "title": x["title"], "text": "", "url": x["url"], "site": x["site"], "official": False, "when": x["when"], "rules": x["rules"], "expect": [], "tries": 0}
              for x in self.state["dropped"] if x["when"][:10] == day and x["site"] != "NSE" and not x["why"].startswith(skip)]
        if not qs or self.headlines(now, look=qs[-160:]):
            self.state["look"] = day

    # ---------- one run ----------

    def problems(self, now):
        for n, s in self.state["sources"].items():
            if s.get("fails_since") and now - at(s["fails_since"]) >= timedelta(hours=self.set["source_problem_hours"]):
                self.tg.problem("source-" + n, f"The source {n} has not worked since {at(s['fails_since']).strftime('%d %b %H:%M')} ({s.get('error')}).")
        for n, d in self.set["keys_end"].items():
            left = (date.fromisoformat(d) - now.astimezone(IST).date()).days
            if left <= 14:
                self.tg.problem("key-" + n, f"The key {n} ends in {left} days ({d}).")

    def clean(self, now):
        st, d = self.state, lambda n: (now.astimezone(IST) - timedelta(days=n)).isoformat()
        st["seen"] = {k: v for k, v in st["seen"].items() if v >= d(6)[:10]}
        st["heads"] = [h for h in st["heads"] if h["w"] >= d(5)][-2500:]
        st["dropped"] = [x for x in st["dropped"] if x["when"] >= d(4)][-4000:]
        st["cards"] = [c for c in st["cards"] if c["when"] >= d(9)]
        st["told"] = {k: v for k, v in st["told"].items() if v >= d(20)}
        st["counts"] = {k: v for k, v in st["counts"].items() if k >= d(10)[:10]}
        st["expected"] = {k: v for k, v in st["expected"].items() if k[-10:] >= d(3)[:10]}
        st["results"] = {k: v for k, v in st["results"].items() if k[-10:] >= d(40)[:10]}
        st["actions"] = {k: y for k, v in st["actions"].items() if (y := [x for x in v if x[0] >= d(8)[:10]])}

    def run(self):
        """Everything once. Each part that fails leaves the others alone."""
        now = self.net.now()
        new = feeds.only_new(feeds.read_all(self.net, self.sources, self.state, now), self.state, now)
        log(f"{len(new)} new headlines")
        self.sort(new, now)
        for name, f in (("dates", self.dates), ("results", self.results), ("headlines", self.headlines), ("evening", self.evening), ("second look", self.second_look),
                        ("reasons", self.missing_reasons), ("reminder", self.remind), ("problems", self.problems)):
            try:
                f(self.net.now())
            except Exception as e:
                log("part failed:", name, why(e), str(e)[:200])
                self.tg.problem("part-" + name, f"A part of the program failed: {name} ({why(e)}).")
        self.clean(now)
        return self.file()

    def dates(self, now):
        """Official calendars: once a week, and every day if a date is missing or a page did not answer."""
        today, st = now.astimezone(IST).date(), self.state
        if st.get("dates_try") == today.isoformat():
            return
        old = not st["weekly"] or (today - date.fromisoformat(st["weekly"])).days >= 7
        if old or events.check_dates(self.cfg, st, now, self.tg.problem):
            st["dates_try"] = today.isoformat()
            if events.weekly_dates(self.net, self.sources, self.cfg, st, now, self.tg.problem):
                st["weekly"] = today.isoformat()

    def file(self):
        """Builds and checks news.json. Gives None if something is wrong: then the last good file stays."""
        now = self.net.now()
        n, left = cards.build(self.state, self.rules, self.cfg, self.set, now)
        bad = cards.check(n)
        if bad:
            log("FILE NOT GOOD:", "; ".join(bad[:5]))
            self.tg.problem("file", "The new file has a mistake, the last good one stays: " + "; ".join(bad[:3]))
            return None
        for c in sorted(n["news"], key=lambda c: c["when"]):  # the channel gets what stands on the page of the app
            if at(c["when"]) > now - timedelta(hours=20):
                self.tell(c)
        self.state["last_good"] = iso(now)
        return n
