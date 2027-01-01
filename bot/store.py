"""Where state.json and news.json live: in the folder out/, and on GitHub in the branch "data" (always only one commit)."""
import json, os, subprocess
from .util import HERE, hide, log, why


class Folder:
    """For tests on my own computer."""
    def __init__(self, path):
        self.path = path
        os.makedirs(path, exist_ok=True)

    def load(self):
        f = os.path.join(self.path, "state.json")
        return json.load(open(f, encoding="utf8")) if os.path.exists(f) else None

    def save(self, state, news):
        for name, x in (("state.json", state), ("news.json", news)):
            if x is not None:
                with open(os.path.join(self.path, name), "w", encoding="utf8") as f:
                    json.dump(x, f, ensure_ascii=False, indent=1 if name == "news.json" else None)


class GitHub:
    def __init__(self, net):
        self.net, self.repo, self.old = net, os.environ["GITHUB_REPOSITORY"], {}

    def git(self, *a, stdin=None):
        r = subprocess.run(["git", "-C", HERE, *a], input=stdin, capture_output=True, text=True, encoding="utf8")
        if r.returncode:
            raise RuntimeError(hide(f"git {a[0]}: {r.stderr.strip()[:300]}"))
        return r.stdout

    def load(self):
        """No branch yet = first start. Any other error stops the run, so that no saved news is overwritten."""
        if not self.git("ls-remote", "--heads", "origin", "data").strip():
            log("first start: the branch data is new")
            return None
        self.git("fetch", "--depth", "1", "--no-tags", "origin", "+refs/heads/data:refs/remotes/origin/data")
        self.old["news.json"] = self.git("show", "origin/data:news.json")
        return json.loads(self.git("show", "origin/data:state.json"))

    def save(self, state, news):
        files = {"state.json": json.dumps(state, ensure_ascii=False, separators=(",", ":")), "news.json": json.dumps(news, ensure_ascii=False, indent=1) if news else self.old.get("news.json"), ".nojekyll": ""}
        tree = ""
        for name, text in sorted(files.items()):
            if text is not None:
                if hide(text) != text:
                    raise RuntimeError("a key stands in the file " + name)
                tree += f"100644 blob {self.git('hash-object', '-w', '--stdin', stdin=text).strip()}\t{name}\n"
        commit = self.git("-c", "user.name=market-news", "-c", "user.email=actions@users.noreply.github.com", "commit-tree", self.git("mktree", stdin=tree).strip(), "-m", "newest news").strip()
        self.git("push", "--force", "--quiet", "origin", f"{commit}:refs/heads/data")
        self.old["news.json"] = files["news.json"]
        try:  # a push from a workflow does not start Pages by itself
            self.api("POST", "pages/builds")
        except Exception as e:
            log("Pages not started:", why(e), "(the second address still works)")

    def api(self, method, path, data=None):
        return self.net.text(f"https://api.github.com/repos/{self.repo}/{path}", data=data if data is not None else (b"" if method == "POST" else None), method=method,
                             headers={"Authorization": "Bearer " + os.environ["GITHUB_TOKEN"], "Accept": "application/vnd.github+json"})

    def monthly(self, state, now):
        """GitHub stops the timers of a quiet project after 60 days: one small commit a month, and a look at the workflow."""
        m = now.strftime("%Y-%m")
        if state.get("monthly") == m:
            return None
        text = f"The program was alive in {m}.\n"
        with open(os.path.join(HERE, ".github", "alive.txt"), "w") as f:
            f.write(text)
        self.git("add", ".github/alive.txt")
        if self.git("status", "--porcelain", ".github/alive.txt").strip():
            self.git("-c", "user.name=market-news", "-c", "user.email=actions@users.noreply.github.com", "commit", "-m", "alive in " + m, "--", ".github/alive.txt")
            self.git("push", "--quiet", "origin", "HEAD:main")
        state["monthly"] = m
        s = json.loads(self.api("GET", "actions/workflows/news.yml"))["state"]
        return None if s == "active" else f"The workflow on GitHub is {s}. Please turn it on: Actions → news → Enable."
