"""Messages to the owner only. English, short. Never to anyone else."""
import re
from .util import IST, iso, log, why


class Telegram:
    def __init__(self, net, state, token, ids):
        self.net, self.state, self.token = net, state, token
        self.ids = [x for x in re.split(r"[,\s]+", ids or "") if x]

    def send(self, text):
        log("Telegram:", text.replace("\n", " | "))
        if not self.token:
            return False
        ok = False
        for i in self.ids:
            try:
                self.net.text(f"https://api.telegram.org/bot{self.token}/sendMessage", data={"chat_id": i, "text": text[:3500], "disable_web_page_preview": True})
                ok = True
            except Exception as e:
                log("Telegram not sent:", why(e))
        return ok

    def once(self, name, text):
        """News: each one only once."""
        if name not in self.state["told"]:
            self.state["told"][name] = iso(self.net.now())
            self.send(text)

    def problem(self, name, text):
        """Problems: each one once a day."""
        self.once(f"problem-{name}-{self.net.now().astimezone(IST).date()}", "⚠ " + text)
