"""Makes the file news.json from the saved cards. The effect always comes from rules.json."""
import re
from datetime import timedelta
from . import events
from .util import IST, at, indian, iso, short


def moves(rule, side, rules):
    """Arrows with words for one side of a rule. Nothing written in the table = little effect."""
    T = rules["texts"]
    if side == "unclear":
        return [{"dir": "unclear", "text": T["unclear"]}]
    out = []
    for m in ("gold", "nifty"):
        e = rule[side].get(m)
        out.append({"dir": e.split("_")[0] if e else "flat", "text": T[f"{m}_{e or 'flat'}"]})
    return out


def sites(card):
    return list(dict.fromkeys(s["name"] for s in card["sources"]))


def confirmed(card, rules):
    return any(s.get("official") for s in card["sources"]) or len(sites(card)) >= rules["limits"]["sites_needed"]


def visible(card, rules):
    """Two sites or an official source. Level 3 may come at once."""
    return not card.get("hidden") and (confirmed(card, rules) or card["level"] == 3)


def price(x):
    return indian(x) if x >= 100 else short(x)


def share_lines(c, rules):
    s, T, X = c["share"], rules["share_texts"], rules["texts"]
    if "close" in s:
        p = (s["close"] / s["base"] - 1) * 100
        way, n = "down" if p < 0 else "up", s["days"]
        title = events.put(T["title_" + way], name=s["name"])
        one = events.put(T[("day_" if n == 1 else "days_") + way], p=short(round(abs(p), 1)), n=n, a=price(s["base"]), b=price(s["close"]))
    else:
        way = "down" if c["side"] == "a" else "up"
        title, one = events.put(T["title_" + way], name=s["name"]), T["today_" + way]
    lines = [one]
    for r in c.get("reasons", [])[:rules["limits"]["most_reasons"]]:
        t = {l: f"{X['reason'][l]}: {r[l]}" for l in ("en", "mr")}
        lines.append(t if r["sites"] >= 2 else {l: f"{t[l]} {X['one_source'][l]}." for l in ("en", "mr")})
    if len(lines) == 1:
        lines.append(X["no_reason"])
    return title, lines


def news_card(c, rules):
    by = {r["id"]: r for r in rules["rules"]}
    r = by[c["rule"]]
    if "share" in c:
        title, lines = share_lines(c, rules)
        m = moves(r, c["side"], rules)[1:] if c["share"].get("nifty") else [{"dir": "flat", "text": rules["texts"]["nifty_flat"]}]
    else:
        title, lines = c["title"], list(c["lines"])
        m = [] if r.get("no_effect") else moves(r, c["side"], rules) if c["side"] else [{"dir": "flat", "text": rules["texts"][x]} for x in ("gold_flat", "nifty_flat")]
    if not confirmed(c, rules):
        lines.append({l: t + "." for l, t in rules["texts"]["one_source"].items()})
    out, names = [], set()
    for s in sorted(c["sources"], key=lambda s: not s.get("official")):
        if s["name"] not in names:
            names.add(s["name"])
            out.append({"name": s["name"], "url": s["url"]})
    return {"id": c["id"], "when": c["when"], "level": c["level"], "title": title, "lines": lines, "cases": [{"label": None, "moves": m}] if m else [], "sources": out[:4]}


def coming_card(ev, day, t, rules, cfg, state):
    r = next(x for x in rules["rules"] if x["id"] == ev)
    e = r["event"]
    lines, exp = events.before_lines(ev, day, {ev: r, "texts": rules["texts"]}, cfg, state)
    src = [dict(cfg[ev]["source"])]
    if exp:
        x = events.basis(ev, day, cfg, state)[3]
        if x and x["name"] != src[0]["name"]:
            src.append({"name": x["name"], "url": x["url"]})
    label = lambda c: c.get("expected" if exp else "last") or c["last"]
    return {"id": f"{ev}-{day}", "when": iso(t), "level": e["level"], "title": r["name"], "lines": lines,
            "cases": [{"label": label(e["case_" + s]), "moves": moves(r, s, rules)} for s in ("a", "b")], "sources": src}


def choose(state, rules, now):
    """Today and the last 3 days: newest day first, in a day level 3 first, then the newest. At most 8 a day, 3 about shares."""
    L, out, left = rules["limits"], [], []
    first = (now.astimezone(IST).date() - timedelta(days=L["days_shown"])).isoformat()
    days = {}
    for c in state["cards"]:
        if c["when"][:10] >= first and visible(c, rules):
            days.setdefault(c["when"][:10], []).append(c)
    for d in sorted(days, reverse=True):
        n = shares = 0
        for c in sorted(sorted(days[d], key=lambda c: c["when"], reverse=True), key=lambda c: -c["level"]):
            one = "share" in c
            if n >= L["cards_a_day"] or one and shares >= L["share_cards_a_day"]:
                left.append(c)
                continue
            n += 1
            shares += one
            out.append(c)
    return out, left


def build(state, rules, cfg, settings, now):
    chosen, left = choose(state, rules, now)
    shown = {c["id"] for c in chosen}
    soon = [e for e in events.coming(cfg, state, now, rules["limits"]["coming_days"]) if f"{e[0]}-{e[1]}" not in shown]
    return {"v": 1, "updated": iso(now), "addresses": settings["addresses"], "labels": rules["labels"],
            "coming": [coming_card(ev, d, t, rules, cfg, state) for ev, d, t in soon], "news": [news_card(c, rules) for c in chosen]}, left


def check(n):
    """Looks at the finished file. Gives a list of mistakes; with a mistake the last good file stays."""
    bad = []

    def text(t, where):
        if not isinstance(t, dict) or set(t) != {"en", "mr"}:
            return bad.append(f"{where}: en and mr are needed")
        for l, x in t.items():
            if not isinstance(x, str) or not x.strip():
                bad.append(f"{where}: {l} is empty")
            elif re.search(r"[<>{}]|[०-९]|None|nan", x):
                bad.append(f"{where}: strange text: {x[:60]}")
        if isinstance(t["en"], str) and re.search(r"[\u0900-\u097F]", t["en"]):
            bad.append(f"{where}: Marathi in the English text")

    if n.get("v") != 1 or not re.match(r"20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d\+05:30$", n.get("updated", "")):
        bad.append("v or updated")
    if len(n.get("addresses", [])) != 2 or not all(a.startswith("https://") for a in n["addresses"]):
        bad.append("addresses")
    for k in ("page", "coming", "today", "yesterday", "none", "late", "offline", "updated", "source"):
        text(n["labels"].get(k), "label " + k)
    ids = set()
    for c in n["coming"] + n["news"]:
        w = c.get("id", "?")
        if w in ids:
            bad.append(w + ": twice")
        ids.add(w)
        if not re.match(r"20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d\+05:30$", c["when"]) or c["level"] not in (2, 3):
            bad.append(w + ": when or level")
        text(c["title"], w + " title")
        if not c["lines"] or len(c["lines"]) > 6:
            bad.append(w + ": lines")
        for i, t in enumerate(c["lines"]):
            text(t, f"{w} line {i}")
        for k in c["cases"]:
            if k["label"] is not None:
                text(k["label"], w + " label")
            if not k["moves"]:
                bad.append(w + ": no moves")
            for m in k["moves"]:
                text(m["text"], w + " move")
                if m["dir"] not in ("up", "down", "flat", "unclear"):
                    bad.append(w + ": dir")
        if not c["sources"] or not all(s["name"] and re.match(r"https?://", s["url"]) for s in c["sources"]):
            bad.append(w + ": sources")
    if [c["when"] for c in n["coming"]] != sorted(c["when"] for c in n["coming"]):
        bad.append("coming: order")
    return bad
