"""Step 3 of a run: normal code that sorts headlines. No Gemini here."""
import re
from functools import lru_cache
from .util import forms, numbers, percents, western

STOP = set("a an the of in on at to for as by with from and or is are was were be its it his her their this that after amid over into out up down off new says say said report reports india indian news today".split())


@lru_cache(None)
def pattern(word):
    if word == "%":
        return re.compile("%")
    end = r"\w*" if word.endswith("*") else r"(?!\w)"
    return re.compile(r"(?<!\w)" + re.escape(word.rstrip("*")) + end, re.I)


def has(text, words):
    return any(pattern(w).search(text) for w in words)


def first(text, words):
    """Where the first of the words stands, or None."""
    return min((m.start() for m in (pattern(w).search(text) for w in words) if m), default=None)


def side(rule, title, rules):
    """The side of a story, read from the words of its headline: (side or None, are there words for both sides?)."""
    c = rule.get("side_words")
    if not c:
        return None, False
    lists = {x: rules[c[x]] if isinstance(c[x], str) else c[x] for x in "ab"}
    text = re.sub(r"[‘’]", "'", title)
    if "about" in c:  # "Oil jumps 7%": the first word of movement behind the thing
        at = first(text, c["about"])
        if at is None:
            return None, False
        text = text[at:]
    a, b = first(text, lists["a"]), first(text, lists["b"])
    if a is None and b is None:
        return None, False
    return ("a" if b is None or a is not None and a < b else "b"), a is not None and b is not None


def rules_of(text, rules, biggest=()):
    """Which rows of the table a headline may belong to."""
    out = []
    for r in rules["rules"]:
        words = list(biggest) if r["words"] == ["@biggest"] else r["words"]
        if has(text, words) and ("with" not in r or has(text, r["with"])):
            out.append(r["id"])
    return out


def drop(text, rules):
    """Name of the reason if a headline is never shown, or None."""
    for d in rules["drop"]:
        if re.search(d["re"], text, re.I):
            return d["name"]
    return None


def expects(text, rule):
    """A headline that may say which number experts expect for an event."""
    return has(text, rule["words"]) and has(text, ["expect*", "forecast*", "poll", "estimate*", "economists", "likely", "see", "sees", "seen", "consensus", "may"])


def tokens(text):
    return frozenset(re.sub(r"(es|s)$", "", w) for w in re.findall(r"[a-z0-9.]+", text.lower()) if w not in STOP)


def alike(a, b):
    if not a or not b:
        return False
    both = len(a & b)
    return both / len(a | b) >= 0.6 or (min(len(a), len(b)) >= 4 and both / min(len(a), len(b)) >= 0.85)


def enough(rule, text, nifty_share=False, limits=None):
    """Checks the limit of a rule (4%, ₹5,000 crore …) against the numbers in the headlines."""
    m = rule.get("min")
    if not m:
        return True
    low = text.lower()
    if any(w in low for w in m.get("or", [])):
        return True
    if rule["id"] == "share_move":
        need = limits["nifty_share_percent"] if nifty_share else limits["share_percent"]
        return any(p >= need for p in percents(text)) or "lower circuit" in low or "upper circuit" in low
    if rule["id"] == "market_move":
        need = 2 if re.search(r"\bgold\b", low) and not re.search(r"nifty|sensex", low) else m["value"]
        return any(need <= p < 40 for p in percents(text))
    if m["unit"] == "percent":
        return any(p >= m["value"] for p in percents(text))
    if m["unit"] == "crore":
        for x, lakh in re.findall(r"(\d[\d,]*(?:\.\d+)?)\s*(lakh\s*)?(?:crore|cr\b)", low):
            if float(x.replace(",", "")) * (1e5 if lakh else 1) >= m["value"]:
                return True
        return False
    if m["unit"] == "rupee":
        if any(p >= m["value"] for p in percents(text)):
            return True
        rate = [float(x) for x in re.findall(r"\b(\d{2,3}\.\d+)\b", low) if float(x) > 60]
        for p in re.findall(r"(\d+)\s*paise", low):
            if rate and int(p) / rate[0] >= m["value"]:
                return True
            if not rate and int(p) >= 45:
                return True
        return False
    return True


def invented(text, allowed):
    """Numbers in a text of Gemini that do not stand in the headlines."""
    allowed += " " + plain_words(allowed)  # 50 basis points may also be written as 0.5%
    clean = re.sub(r"(?i)nifty 50|s&p 500|निफ्टी 50", " ", text)
    known = numbers(allowed)
    return [min(f) for f in forms(clean) if not (f & known) and not f & {2026.0, 2027.0, 2028.0}]


HINDI = re.compile(r"(^|\s)(है|हैं|में|और|नहीं|क्या|लेकिन|गया|गई|करने|यह|वह|से|को|सस्ता|सस्ते|सस्ती|महंगा|महंगे|महंगी|ज्यादा|अधिकतर|बढ़ा|बढ़ी|गिरा|गिरावट|कीमत|कीमतें|होगा|होगी|सकता|सकते|सकती)(?=[\s.,?!]|$)")


SWAP = {"सस्ता": "स्वस्त", "सस्ते": "स्वस्त", "सस्ती": "स्वस्त", "महंगा": "महाग", "महंगे": "महाग", "महंगी": "महाग", "ज्यादा": "जास्त", "ज़्यादा": "जास्त", "कीमत": "किंमत", "कीमतें": "किमती", "और": "आणि", "लेकिन": "पण", "नहीं": "नाही"}


def marathi(x):
    """Single Hindi words that Gemini sometimes uses, in Marathi. Real news is not lost because of one word."""
    return re.sub(r"(?<![\u0900-\u097F])(" + "|".join(SWAP) + r")(?![\u0900-\u097F])", lambda m: SWAP[m[1]], x)


ENDING = r"(ने|नी|चा|ची|चे|च्या|ला|कडे|कडून|साठी|मध्ये)?(?![\u0900-\u097F])"
POINTS = r"(?:basis points?|bps|बेसिस\s+प[ॉा]ई?इ?ं?ट[\u0900-\u097F]*)"


def plain_words(x):
    """RBI, SEBI and % are written the same way on every card. 50 basis points = 0.5%."""
    for mr, en in (("आरबीआय", "RBI"), ("सेबी", "SEBI"), ("एनएसई", "NSE"), ("जीडीपी", "GDP")):
        x = re.sub(mr + ENDING, lambda m: en + (" " + m[1] if m[1] else ""), x)
    if re.search(r"[\u0900-\u097F]", x):
        x = re.sub(r"\bNifty\b(?! [A-Z])", "निफ्टी", x)
        x = re.sub(r"\bSensex\b", "सेन्सेक्स", x)
    x = re.sub(r"(RBI|SEBI|NSE|GDP|निफ्टी|सेन्सेक्स)((?:\s(?:ने|नी|चा|ची|चे|च्या|ला))?)\s*\(\1\)", r"\1\2", x)  # "RBI (RBI)"
    x = re.sub(r"(\d+(?:\.\d+)?)[\s-]*" + POINTS, lambda m: f"{float(m[1]) / 100:g}%", x, flags=re.I)
    return re.sub(r"(\d)\s*(?:per\s?cent|percent|टक्क्यांनी|टक्क्यांवर|टक्क्यांची|टक्क्यांचा|टक्क्यांचे|टक्क्यांनीच|टक्के)(?![\u0900-\u097Fa-z])", r"\1%", x, flags=re.I)


def tidy(text):
    """Only the digits 1, 2, 3, also in Marathi."""
    return re.sub(r"\s+", " ", western(text))
