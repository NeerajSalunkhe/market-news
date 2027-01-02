"""The only place that talks to Gemini: limits, waiting, errors, checks of the answer."""
import json, os, re, urllib.error
from datetime import timedelta
from .util import HERE, IST, LA, at, iso, log, why

URL = "https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent"
S = {"type": "string"}
STORY = ["ids", "same_as", "rule", "side", "level", "title_en", "title_mr", "what_en", "what_mr", "why_en", "why_mr"]
HEADLINES = {"type": "object", "required": ["stories", "expected"], "properties": {
    "stories": {"type": "array", "maxItems": 8, "items": {"type": "object", "required": STORY, "properties": {
        "ids": {"type": "array", "items": {"type": "integer"}}, "same_as": S, "rule": S, "side": {"type": "string", "enum": ["a", "b", "unclear"]}, "level": {"type": "integer", "enum": [4, 3, 2]},
        "title_en": S, "title_mr": S, "what_en": S, "what_mr": S, "why_en": S, "why_mr": S}}},
    "expected": {"type": "array", "items": {"type": "object", "required": ["event", "number", "kind", "id"], "properties": {
        "event": S, "number": {"type": "number"}, "kind": {"type": "string", "enum": ["month", "year", "quarter", "change"]}, "id": {"type": "integer"}}}}}}
REASONS = {"type": "object", "required": ["shares"], "properties": {"shares": {"type": "array", "items": {"type": "object", "required": ["symbol", "reasons"], "properties": {
    "symbol": S, "reasons": {"type": "array", "maxItems": 3, "items": {"type": "object", "required": ["links", "en", "mr"], "properties": {"links": {"type": "array", "items": {"type": "integer"}}, "en": S, "mr": S}}}}}}}}
TONE = {"type": "object", "required": ["tone"], "properties": {"tone": {"type": "string", "enum": ["stricter", "softer", "same"]}}}


def prompt(name):
    with open(os.path.join(HERE, "prompts", name), encoding="utf8") as f:
        return f.read().strip()


class Gemini:
    def __init__(self, net, settings, state, tell, secret):
        self.net, self.set, self.state, self.tell, self.secret = net, settings["gemini"], state["gemini"], tell, secret

    def count(self):
        """Google's day starts at midnight in Los Angeles."""
        day = self.net.now().astimezone(LA).date().isoformat()
        if self.state.get("day") != day:
            self.state.update(day=day, used=0, share=0)
        return self.state["used"]

    def allowed(self, important=False, share=False):
        used, most = self.count(), self.set["most_a_day"]
        if share and self.state["share"] >= self.set["share_requests_a_day"]:
            return False
        if used >= most:
            self.tell("gemini-stop", f"Gemini stopped at {most} requests today. New headlines wait until the next day of Google.")
            return False
        return bool(self.secret) and (important or used < most - self.set["keep_for_events"])

    def due(self, now, holidays):
        """Is it time for the headlines? The table stands in settings.json."""
        t = now.astimezone(IST)
        free = t.weekday() > 4 or t.date().isoformat() in holidays
        clock, wait = t.strftime("%H:%M"), 180
        for r in self.set["every_minutes"]:
            inside = r["from"] <= clock < r["to"] if r["from"] < r["to"] else clock >= r["from"] or clock < r["to"]
            if (r["days"] == "free") == free and inside:
                wait = r["minutes"]
                break
        last = self.state.get("last_headlines")
        return not last or now - at(last) >= timedelta(minutes=wait - 3)

    def ask(self, system, text, schema, links=False, important=False, share=False):
        """One question. Gives the answer as data, or None. Two more tries after an error."""
        form = self.state.setdefault("form", 0)
        for turn in range(3):
            if not self.allowed(important, share and turn == 0):
                return None
            last = self.state.get("last")
            if last:
                gap = self.set["seconds_between"] - (self.net.now() - at(last)).total_seconds()
                if gap > 0:
                    self.net.sleep(gap)
            models = self.set["models"]
            model = models[min(self.state.get("model", 0), len(models) - 1)]
            plain = form == 2  # last way: the form of the answer stands in the text
            conf = {} if plain else {"responseFormat": {"text": {"mimeType": "APPLICATION_JSON", "schema": schema}}} if form == 0 else {"responseMimeType": "application/json", "responseJsonSchema": schema}
            if self.set.get("thinking") and not plain:  # the small model makes spelling mistakes in Marathi without it
                conf["thinkingConfig"] = {"thinkingLevel": self.set["thinking"]}
            body = {"systemInstruction": {"parts": [{"text": system + ("\n\nAnswer only with JSON in exactly this form, without any other text:\n" + json.dumps(schema) if plain else "")}]}, "contents": [{"role": "user", "parts": [{"text": text}]}], "generationConfig": conf}
            if links:
                body["tools"] = [{"urlContext": {}}]
            self.state["used"] += 1
            if share and turn == 0:
                self.state["share"] += 1
            self.state["last"] = self.net.now().isoformat()
            try:
                a = json.loads(self.net.text(URL.format(m=model), data=body, headers={"x-goog-api-key": self.secret}, timeout=150))
                c = a["candidates"][0]
                t = "".join(p.get("text", "") for p in c["content"]["parts"] if not p.get("thought"))
                return json.loads(re.sub(r"^```(json)?|```$", "", t.strip()).strip())
            except urllib.error.HTTPError as e:
                try:
                    said = e.read().decode("utf8", "replace")[:400]
                except Exception:
                    said = ""
                log("Gemini error", e.code, re.sub(r"\s+", " ", said)[:200])
                if e.code == 404 and self.state.get("model", 0) < len(models) - 1:
                    self.state["model"] = self.state.get("model", 0) + 1
                    self.tell("gemini-model", f"The Gemini model {model} no longer exists. Now using {models[self.state['model']]}.")
                    continue
                if e.code == 400 and form < 2 and not re.search(r"API.?key", said, re.I):
                    form += 1  # field names of the question have changed: try the next form
                    if not links:
                        self.state["form"] = form
                    continue
                if e.code in (400, 401, 403):
                    self.tell("gemini-key", f"Gemini does not accept the key or the question (error {e.code}).")
                    return None
            except Exception as e:
                log("Gemini error", why(e))
            if turn < 2:
                self.net.sleep(15 * (turn + 1))
        return None
