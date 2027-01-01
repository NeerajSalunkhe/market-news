#!/usr/bin/env python3
"""Reads each source once and prints one line: works or not, how many items, newest item, robots.txt.
python3 tools/test_sources.py [list.json]"""
import gzip, json, re, ssl, sys, urllib.error, urllib.request, urllib.robotparser
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

UA = "market-news-reader/0.1"
LIST = {
 "RBI press": "https://rbi.org.in/pressreleases_rss.xml",
 "SEBI": "https://www.sebi.gov.in/sebirss.xml",
 "PIB": "https://www.pib.gov.in/RssMain.aspx?ModId=6&Lang=1&Regid=3",
 "Fed all": "https://www.federalreserve.gov/feeds/press_all.xml",
 "Fed money": "https://www.federalreserve.gov/feeds/press_monetary.xml",
 "ET markets": "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
 "BS markets": "https://www.business-standard.com/rss/markets-106.rss",
 "BusinessLine": "https://www.thehindubusinessline.com/feeder/default.rss",
 "Pulse": "https://pulse.zerodha.com/feed.xml",
 "ET commodities": "https://economictimes.indiatimes.com/markets/commodities/rssfeeds/1808152121.cms",
 "BL commodities": "https://www.thehindubusinessline.com/markets/commodities/feeder/default.rss",
 "BL markets": "https://www.thehindubusinessline.com/markets/feeder/default.rss",
 "ET economy": "https://economictimes.indiatimes.com/news/economy/rssfeeds/1373380680.cms",
 "Mint markets": "https://www.livemint.com/rss/markets",
 "Mint economy": "https://www.livemint.com/rss/economy",
 "CNBC world": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=100727362",
 "CNBC markets": "https://search.cnbc.com/rs/search/combinedcms/view.xml?partnerId=wrss01&id=20910258",
 "BBC world": "https://feeds.bbci.co.uk/news/world/rss.xml",
 "BBC business": "https://feeds.bbci.co.uk/news/business/rss.xml",
 "Al Jazeera": "https://www.aljazeera.com/xml/rss/all.xml",
 "BLS feed": "https://www.bls.gov/feed/bls_latest.rss",
 "BLS dates jobs": "https://www.bls.gov/schedule/news_release/empsit.htm",
 "BLS dates cpi": "https://www.bls.gov/schedule/news_release/cpi.htm",
 "BLS API jobs": "https://api.bls.gov/publicAPI/v1/timeseries/data/CES0000000001",
 "BLS API cpi": "https://api.bls.gov/publicAPI/v1/timeseries/data/CUUR0000SA0",
 "Fed dates": "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
 "MoSPI": "https://www.mospi.gov.in/",
 "MoSPI calendar": "https://www.mospi.gov.in/advance-release-calendar",
 "NSE reports page": "https://www.nseindia.com/all-reports",
 "NSE PR file (only header)": "https://nsearchives.nseindia.com/archives/equities/bhavcopy/pr/PR311226.zip",
}

def get(url, head=False, n=3_000_000):
    r = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip"}, method="HEAD" if head else "GET")
    with urllib.request.urlopen(r, timeout=25) as a:
        b = a.read(n)
        if a.headers.get("Content-Encoding") == "gzip": b = gzip.decompress(b)
        return a.status, a.headers, b

def robots(url):
    p = urlsplit(url)
    try: t = get(f"{p.scheme}://{p.netloc}/robots.txt")[2].decode("utf8", "replace")
    except urllib.error.HTTPError as e: return "none" if e.code == 404 else f"robots {e.code}"
    except Exception as e: return "robots ?"
    if "<html" in t[:500].lower(): return "none"
    r = urllib.robotparser.RobotFileParser(); r.parse(t.splitlines())
    return "allowed" if r.can_fetch(UA, url) else "NOT ALLOWED"

def one(kv):
    name, url = kv; rob = robots(url)
    try: st, hd, b = get(url, head="only header" in name)
    except urllib.error.HTTPError as e: return name, f"HTTP {e.code}", rob, "", ""
    except Exception as e: return name, type(e).__name__ + " " + str(e)[:60], rob, "", ""
    t = b.decode("utf8", "replace"); items = []
    if "<rss" in t[:3000] or "<feed" in t[:3000] or "<rdf" in t[:3000].lower():
        try:
            for it in ET.fromstring(t.strip().encode()).iter():
                if it.tag.split("}")[-1] in ("item", "entry"):
                    d = {c.tag.split("}")[-1]: (c.text or "").strip() for c in it}
                    items.append((d.get("pubDate") or d.get("updated") or d.get("published") or d.get("date") or "", d.get("title", "")))
        except ET.ParseError as e: return name, f"broken XML {e}", rob, "", ""
    first = items[0] if items else ("", re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", t))[:80])
    return name, f"{st}", rob, f"{len(items)} items / {hd.get('Content-Length') or len(b)} B", f"{first[0][:31]} | {first[1][:70]}"

if __name__ == "__main__":
    src = json.load(open(sys.argv[1])) if len(sys.argv) > 1 else LIST
    with ThreadPoolExecutor(10) as ex:
        for r in ex.map(one, src.items()): print(" ; ".join(r))
