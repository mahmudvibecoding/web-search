# /// script
# requires-python = ">=3.10"
# dependencies = ["curl_cffi==0.17.0", "lxml==6.2.1"]
# ///
"""DuckDuckGo's first n pages of web results for a query, as JSON on stdout, from its no-JavaScript html page.

    uv run duckduckgo.py "toshkent metro"            page 1 (10 results)
    uv run duckduckgo.py -n 3 "toshkent metro"       pages 1-3 (10, 15, 15 results), one after another
    uv run duckduckgo.py --proxy socks5h://127.0.0.1:1080 "..."

DuckDuckGo's results are mostly Bing's. Page 1 is a POST of the query to html.duckduckgo.com/html/; page n + 1 is page
n's "Next" form posted back (the offset s and a token for the query, vqd), so pages go one after another. An address
that asked a few times soon gets HTTP 202, "This browser is not supported" (its bot check), on every page; then use
--proxy, and the pages after a refused one can't be asked for. (The lite page's "Next" is refused from any address;
the main site's "More results" runs DuckDuckGo's JavaScript.) Each result: page, position, title, url (the address,
taken out of DuckDuckGo's redirect link when it gives one), ddgUrl (the link as given), displayUrl, snippet (HTML,
with <b>), favicon. Ads are left out.
"""
import argparse
import json
import sys
import time
from urllib.parse import parse_qs, urlsplit

from curl_cffi import requests
from lxml import html

URL = "https://html.duckduckgo.com/html/"
IMPERSONATE = "firefox147"  # the html page answered Firefox's fingerprint best in November's tests
FIRST = {"Origin": "https://html.duckduckgo.com", "Referer": "https://html.duckduckgo.com/"}
NEXT = dict(FIRST, Referer=URL, **{"Sec-Fetch-Site": "same-origin", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-User": "?1",
                                   "Sec-Fetch-Dest": "document"})
START = time.monotonic()


def say(text):
    print(f"[{time.monotonic() - START:5.1f}s] {text}", file=sys.stderr, flush=True)


def inner(el):
    """an element's content as HTML, without its own tag"""
    return ((el.text or "") + "".join(html.tostring(c, encoding="unicode", with_tail=True) for c in el)).strip()


def absolute(href):
    return "https:" + href if href.startswith("//") else href


def target(href):
    """the address inside a DuckDuckGo redirect link (//duckduckgo.com/l/?uddg=…), or the link itself"""
    return parse_qs(urlsplit(href).query).get("uddg", [href])[0] if "/l/?" in href else href


def parse(text, offset):
    """(the page's results, numbered from offset + 1; its "Next" form's fields or None)"""
    doc = html.fromstring(text)
    out = []
    for div in doc.xpath('//div[contains(@class, "web-result")][not(contains(@class, "result--ad"))]'):
        a = div.xpath('.//a[contains(@class, "result__a")]')
        if not a:
            continue
        href = absolute(a[0].get("href", ""))
        snippet = div.xpath('.//*[contains(@class, "result__snippet")]')
        shown = div.xpath('.//a[contains(@class, "result__url")]')
        icon = div.xpath('.//img[contains(@class, "result__icon__img")]/@src')
        out.append({"position": offset + len(out) + 1, "title": " ".join(a[0].text_content().split()),
                    "url": target(href), "ddgUrl": href,
                    "displayUrl": " ".join(shown[0].text_content().split()) if shown else "",
                    "snippet": " ".join(inner(snippet[0]).split()) if snippet else "",
                    "favicon": absolute(icon[0]) if icon else ""})
    forms = doc.xpath('//form[.//input[@type="submit"][contains(@value, "Next")]]')
    form = {i.get("name"): i.get("value") or "" for i in forms[0].xpath(".//input") if i.get("name")} if forms else None
    return out, form


def search(query, pages=1, proxy=None):
    """[(page, its results)] of pages 1..pages that came, in order, up to the first refused one"""
    s = requests.Session(impersonate=IMPERSONATE, proxy=proxy, timeout=60)
    got, form, offset = [], None, 0
    for p in range(1, pages + 1):
        t = time.monotonic()
        try:
            r = s.post(URL, data={"q": query}, headers=FIRST) if p == 1 else s.post(URL, data=form, headers=NEXT)
        except Exception as e:  # noqa: BLE001 - keep the pages that came
            say(f"page {p}: left out ({type(e).__name__}: {e}); the pages after it can't be asked for")
            break
        res, nxt = parse(r.text, offset) if r.status_code == 200 and r.text else ([], None)
        if not res:
            why = "HTTP 202, DuckDuckGo's bot check" if r.status_code == 202 else f"HTTP {r.status_code}, no results"
            say(f"page {p}: left out ({why}); the pages after it can't be asked for")
            break
        say(f"page {p}: {len(res)} results in {time.monotonic() - t:.1f} s")
        got.append((p, res))
        if not nxt:
            if p < pages:
                say(f"page {p} is the last page")
            break
        form, offset = nxt, int(nxt.get("s") or offset + len(res))
    return got


def main():
    ap = argparse.ArgumentParser(description="DuckDuckGo's first n pages of web results for a query, as JSON")
    ap.add_argument("query")
    ap.add_argument("-n", "--pages", type=int, default=1, help="pages to fetch, one after another (default 1)")
    ap.add_argument("--proxy", help="e.g. socks5h://127.0.0.1:1080 or http://user:pass@host:port")
    a = ap.parse_args()
    got = search(a.query, max(1, a.pages), a.proxy)
    out = [{"page": p, **r} for p, res in got for r in res]
    say(f"{len(out)} web results from {len(got)} pages, {len({r['url'] for r in out})} different links")
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
