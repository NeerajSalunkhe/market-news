#!/usr/bin/env python3
"""Market news. Start: python3 run.py (one run, files in out/) · --test (checks the keys and the choice of headlines, publishes nothing) · --report (list of the last days)."""
import json, os, sys
from datetime import timedelta
from bot import events, feeds, util
from bot.core import Bot
from bot.store import Folder, GitHub
from bot.util import IST, Net, iso, log, why

MUST = ["RBI raises repo rate by 50 basis points in a surprise move", "Oil jumps 7% after attack on tankers", "Ceasefire signed, oil falls 6%", "Government raises import duty on gold",
        "Foreign investors sell shares worth ₹8,200 crore in one day", "Nasdaq falls 3.4%", "SEBI raises margin for all index options"]
NOT = ["5 stocks to buy today", "Broker raises target price of Tata Motors", "Sensex ends 120 points higher", "Small company wins order of ₹40 crore", "IPO subscribed 12 times",
       "Nifty may touch 30,000, says expert", "Gold rate today in Mumbai, Pune and Delhi", "Bitcoin crosses a new high"]

LESS = ["US raises tariffs on cars from Canada to 35%", "Ceasefire in Sudan ends, fighting starts again", "India cuts import duty on UK whisky under trade deal",  # yellow
        "Crude oil rises 3.5% after OPEC cuts supply", "Foreign investors sell shares worth ₹5,100 crore in one day"]  # orange or yellow


def make(net, state):
    s = {n: os.environ.get(n, "").strip() for n in util.SECRET_NAMES}
    return Bot(net, util.load("rules.json"), util.load("sources.json"), util.load("settings.json"), util.load("events.json"), state, s)


def example(text, now):
    return {"k": util.key(text), "title": text, "text": "", "url": "https://example.org/" + util.key(text), "site": "Example", "official": True, "when": iso(now), "rules": [], "expect": [], "tries": 0}


def test(net, store=None):
    """Looks at every key and lets Gemini choose from example headlines. 2 or 3 requests. Nothing is published."""
    bot, now = make(net, None), net.now()
    log("KEYS:")
    for n in util.SECRET_NAMES[:5]:
        log(" ", n, "is there" if bot.secrets[n] else "is MISSING")
    try:
        r = events.res_us_jobs(net, bot.sources, "2026-12-04", {}, bot.secrets["BLS_API_KEY"], now)
        log("BLS works, jobs in November 2026:", r and r["month"])
    except Exception as e:
        log("BLS does not work:", why(e))
    log("FEEDS:", len(feeds.read_all(net, bot.sources, bot.state, now)), "headlines; not working:", [n for n, s in bot.state["sources"].items() if s.get("error")] or "none")
    try:
        log("NSE file:", len(net.get(bot.sources["pages"]["nse_file"].format(ddmmyy="311226"), timeout=60)), "bytes")
    except Exception as e:
        log("NSE file does not work from here:", why(e))
    bot.tg.send("Test: your news program can write to you.", ids=bot.tg.owner)
    if bot.secrets["GEMINI_API_KEY"]:
        if not bot.headlines(now, look=[example(t, now) for t in NOT + MUST], example=True):
            return log("GEMINI gave no answer. Look at the lines above.")
        got = {h for c in bot.state["cards"] for h in c["heads"]}
        log(f"GEMINI: {len(bot.state['cards'])} cards, 7 are right.")
        for t in MUST:
            log("  shown  " if t in got else "  MISSING", t)
        for t in NOT:
            log("  WRONG  " if t in got else "  left out", t)
        for c in bot.state["cards"]:
            log("\n ", c["rule"], c["side"], c["level"], "|", c["title"]["en"], "|", c["title"]["mr"])
            for l in c["lines"]:
                log("   ", l["en"], "|", l["mr"])
        log("\nLEVELS of smaller news, none should be 4:")
        bot.state["cards"] = []
        bot.headlines(now, look=[example(t, now) for t in LESS], example=True)
        for c in bot.state["cards"]:
            log("  level", c["level"], c["rule"], c["side"], "|", c["heads"][0])
        real = (store.load() if store else None) or {}
        if real.get("queue"):
            log("\nREAL HEADLINES THAT ARE WAITING:", len(real["queue"]))
            bot.state["cards"] = []
            bot.headlines(now, look=real["queue"], example=True)
            for c in bot.state["cards"]:
                log("\n ", c["rule"], c["side"], c["level"], "|", c["title"]["en"], "|", c["title"]["mr"], "|", c["heads"][0])
                for l in c["lines"]:
                    log("   ", l["en"], "|", l["mr"])


def report(state):
    """Shown news, dropped news with a word of the table, and the reason."""
    print("SHOWN")
    for c in sorted(state["cards"], key=lambda c: c["when"]):
        print(f"  {c['when'][:16]}  {c['rule']:<12} {c['level']}  {'hidden ' if c.get('hidden') else ''}{(c.get('share') or {}).get('name') or c['title']['en']}   [{', '.join(dict.fromkeys(s['name'] for s in c['sources']))}]")
    print("\nDROPPED, with a word of the table")
    for x in sorted(state["dropped"], key=lambda x: (x["why"], x["when"])):
        print(f"  {x['when'][:16]}  {x['why'][:60]:<60}  {x['title'][:110]}   [{x['site']}]")
    print("\nWithout any word of the table:", state["counts"])


def main():
    settings = util.load("settings.json")
    net = Net(settings["program_name"])
    github = bool(os.environ.get("GITHUB_ACTIONS"))
    store = GitHub(net) if github else Folder(os.path.join(util.HERE, "out"))
    if "--test" in sys.argv:
        return test(net, store)
    if "--report" in sys.argv:
        return report(store.load() or {"cards": [], "dropped": [], "counts": {}})
    bot = make(net, store.load())

    def good(news):
        store.save(bot.state, news)
        if news and bot.secrets["HEALTHCHECK_URL"]:
            try:
                net.text(bot.secrets["HEALTHCHECK_URL"])
            except Exception as e:
                log("Healthchecks.io not reached:", why(e))

    good(bot.run())
    last, started = net.now(), net.now()
    if github:
        try:
            t = store.monthly(bot.state, net.now())
            if t:
                bot.tg.problem("workflow", t)
        except Exception as e:
            log("monthly check failed:", why(e), str(e)[:200])

    # An event is near: stay on, read the official source, keep the normal checks going.
    while bot.waiting(net.now()) and net.now() - started < timedelta(minutes=95):
        now = net.now()
        soon = [t for _, _, t in bot.waiting(now)]
        after = any(t <= now for t in soon)
        step = 60 if after else min(300, max(5, (min(soon) - now).total_seconds() + 5))
        log("waiting for", ", ".join(f"{e} {t.astimezone(IST).strftime('%H:%M')}" for e, _, t in bot.waiting(now)), f"- next look in {step:.0f} s")
        net.sleep(step)
        now = net.now()
        if now - last >= timedelta(minutes=15):
            last = now
            good(bot.run())
        else:
            bot.remind(now)
            if bot.results(now):
                good(bot.file())


if __name__ == "__main__":
    main()
