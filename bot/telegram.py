"""Messages, English and short. News goes to the channel (and other people) in TELEGRAM_CHAT_IDS, problems only to the owner."""
import re
from .util import IST, iso, log, why


class Telegram:
    def __init__(self, net, state, token, ids):
        self.net, self.state, self.token = net, state, token
        self.ids = [x for x in re.split(r"[,\s]+", ids or "") if x]
        self.owner = [x for x in self.ids if x.isdigit()][:1]  # the first person. Channels (@name, -100...) never get problems
        self.readers = [x for x in self.ids if x not in self.owner] or self.owner  # no channel yet: the owner gets the news

    def send(self, text, bold=0, ids=None, quiet=False):
        """bold: so many signs at the start. quiet: arrives without a sound."""
        log("Telegram:", text.replace("\n", " | "))
        if not self.token:
            return False
        ok = False
        for i in self.readers if ids is None else ids:
            try:
                self.net.text(f"https://api.telegram.org/bot{self.token}/sendMessage", data={"chat_id": i, "text": text[:3500], "disable_web_page_preview": True, "disable_notification": quiet, "entities": [{"type": "bold", "offset": 0, "length": bold}] if bold else []})
                ok = True
            except Exception as e:
                log("Telegram not sent:", why(e))
                if i not in self.owner:
                    self.problem(f"chat-{self.ids.index(i) + 1}", f"Telegram could not write to chat {self.ids.index(i) + 1} of TELEGRAM_CHAT_IDS ({why(e)}). A channel needs the bot as administrator; a person may have blocked the bot.")
        if not ok and ids is None and self.readers != self.owner:
            return self.send(text, bold, self.owner, quiet)  # the channel does not work: the news is not lost
        return ok

    def once(self, name, text, bold=0, ids=None, quiet=False):
        """News: each one only once."""
        if name not in self.state["told"]:
            self.state["told"][name] = iso(self.net.now())
            self.send(text, bold, ids, quiet)

    def problem(self, name, text):
        """Problems: each one once a day, only to the owner."""
        self.once(f"problem-{name}-{self.net.now().astimezone(IST).date()}", "⚠ " + text, ids=self.owner)
