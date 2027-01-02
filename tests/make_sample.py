"""Writes two sample files for the tests of the Learn app, built with the real program. Numbers of the results are made up."""
import json, os, sys
sys.argv = ["x"]
import contextlib, io
with contextlib.redirect_stdout(io.StringIO()):
    import test_all as T
out = os.environ["OUT"]
net, b = T.make(T.ist("2027-01-08T20:00"))
b.set = T.SET
b.state["results"]["in_gdp-2027-01-07"] = {}
b.state["expected"]["us_jobs-2027-01-08"] = [{"number": 150000, "kind": "month", "name": "Mint", "url": "https://www.livemint.com/x", "when": T.iso(net.t)}]
net.pages["api.bls.gov"] = T.bls(250)
net.t = T.ist("2027-01-07T11:00"); T.put_all(net, ["Oil jumps 7% after attack on tankers"]); b.run()
net.t = T.ist("2027-01-06T10:00")
b.state["cards"].append({"id": "fii-old", "rule": "fii", "side": "a", "level": 4, "when": T.iso(net.t), "first": T.iso(net.t), "title": {"en": "Foreign investors sell a lot", "mr": "परदेशी गुंतवणूकदारांची मोठी विक्री"}, "lines": [{"en": "They sold shares worth ₹8,200 crore in one day.", "mr": "त्यांनी एका दिवसात ₹8,200 कोटींचे शेअर विकले."}, {"en": "When big investors sell, share prices usually fall.", "mr": "मोठे गुंतवणूकदार विकतात, तेव्हा भाव सहसा घसरतात."}], "heads": [], "sources": [{"name": "Mint", "url": "https://x.in/1"}, {"name": "The Hindu", "url": "https://x.in/2"}]})
net.t = T.ist("2027-01-08T14:00")
T.put_all(net, ["SEBI raises margin for all index options"], ["Economic Times"])
b.run()
net.t = T.ist("2027-01-08T19:02"); b.run()
b.state["cards"].append({"id": "share_move-2027-01-08-CUPID", "rule": "share_move", "side": "a", "level": 1, "when": T.iso(net.t), "first": T.iso(net.t), "title": {"en": "Cupid", "mr": "Cupid"}, "lines": [], "heads": [], "sources": [{"name": "NSE", "url": "https://x.in/3", "official": True}, {"name": "Mint", "url": "https://x.in/4"}],
    "share": {"symbol": "CUPID", "name": "Cupid", "nifty": False, "base": 379.3, "close": 198.15, "days": 2, "from": "2027-01-07"}, "reasons": [{"en": "A big owner may have sold many shares.", "mr": "मोठ्या मालकाने बरेच शेअर विकले असावेत.", "sites": 2}, {"en": "People fear that the price was too high.", "mr": "भाव फार जास्त होता, अशी लोकांना भीती वाटते.", "sites": 1}]})
net.t = T.ist("2027-01-08T20:00")
n = b.file()
json.dump(n, open(out + "/news-8jan.json", "w"), ensure_ascii=False, indent=1)
b2 = T.run.make(T.FakeNet(T.ist("2027-01-01T20:00")), None)
json.dump(b2.file(), open(out + "/news-1jan.json", "w"), ensure_ascii=False, indent=1)
print([c["id"] for c in n["news"]], [c["id"] for c in n["coming"]])
