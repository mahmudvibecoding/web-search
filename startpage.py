# /// script
# requires-python = ">=3.10"
# dependencies = ["curl_cffi==0.17.0"]
# ///
"""Startpage's first n pages of web results for a query, as JSON on stdout.

    uv run startpage.py "toshkent metro"            page 1: the web results, every field but the favicon image
    uv run startpage.py -n 10 "toshkent metro"      pages 1-10, pages 2-10 asked all at once
    uv run startpage.py --raw "toshkent metro"      all Startpage returned for each page: every block, pagination,
                                                    favicons
    uv run startpage.py --proxy socks5h://127.0.0.1:1080 "..."

Startpage puts each search behind an Anubis proof of work: a hex SHA-256 of the page's random data plus a nonce that
starts with `difficulty` zeros, sent to pass-challenge, which sets the cookies the results page needs. Any other page
is page 1's "Next" form posted with another page number: the form carries a search token (sc), without which Startpage
answers with a new proof of work. The results are the JSON each page hands to its React app
(UIStartpage.AppSerpWeb). Ads and info boxes come empty: the browser fills them in later.

Each result gets the number of its page. A link can be on two pages (Startpage serves each page as Google ranks it
then); repeats are kept. Startpage holds pages asked at once for ~5 s, and answers "Too many requests" to about ten
pages asked quickly one after another; such pages are reported and left out. Past the last page it answers page 1 with
no results. An address that searched too much is blocked for a while: Startpage redirects its searches to its "Access
Denied" page or to http://localhost/, and the script stops and says so.
"""
import argparse
import asyncio
import hashlib
import html
import itertools
import json
import os
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from urllib.parse import urlencode, urljoin, urlsplit

from curl_cffi.requests import AsyncSession

BASE = "https://www.startpage.com"
# chrome150 (curl_cffi's default "chrome") gets a captcha page for Cyrillic queries; chrome146 gets the proof of work
IMPERSONATE = "chrome146"
CHALLENGE = re.compile(r'<script id="anubis_challenge" type="application/json">(.*?)</script>', re.S)
APP = re.compile(r"React\.createElement\(UIStartpage\.AppSerpWeb,\s*")
TITLE = re.compile(r"<title>(.*?)</title>", re.S)
NEXT = re.compile(r'<form[^>]*aria-label="go to page Next"[^>]*>(.*?)</form>', re.S)
CHUNK = 1 << 18  # nonces a process tries at a time on hard challenges
START = time.monotonic()


def say(text):
    print(f"[{time.monotonic() - START:5.1f}s] {text}", file=sys.stderr, flush=True)


class Blocked(Exception):
    """Startpage redirected a search away from itself: this address is blocked for now"""


async def fetch(s, method, url, **kw):
    """the answer, with Startpage's redirects followed here: one that leaves Startpage or goes to its blocked page
    means a block (raises Blocked)"""
    for _ in range(5):
        r = await s.request(method, url, allow_redirects=False, **kw)
        if r.status_code not in (301, 302, 303, 307, 308):
            return r
        url = urljoin(url, r.headers.get("location", ""))
        if not (urlsplit(url).hostname or "").endswith("startpage.com") or "/error-pages/" in url:
            raise Blocked(url)
        if r.status_code in (301, 302, 303):  # these turn into a plain GET of the new address
            method, kw = "GET", {}
        kw.pop("params", None)  # the new address carries its own
    return r


def tries(job):
    """(nonce, hash) of the first nonce in [a, b) whose hash starts with `want`, or None"""
    data, want, a, b = job
    for nonce in range(a, b):
        h = hashlib.sha256(f"{data}{nonce}".encode()).hexdigest()
        if h.startswith(want):
            return nonce, h
    return None


def solve(data, difficulty):
    """the lowest nonce whose SHA-256 of data + nonce starts with `difficulty` hex zeros, and that hash"""
    want = "0" * difficulty
    if difficulty <= 4:  # ~65,000 hashes: quicker than starting processes
        return tries((data, want, 0, 1 << 40))
    n = os.cpu_count() or 4
    with ProcessPoolExecutor(n) as pool:
        for r in itertools.count():  # n chunks a round, every process one; the first hit in order is the lowest
            a = r * n * CHUNK
            for got in pool.map(tries, [(data, want, a + i * CHUNK, a + (i + 1) * CHUNK) for i in range(n)]):
                if got:
                    return got


def results_of(r, page):
    """(the page's results JSON (the React app's props), or None and why not)"""
    app = APP.search(r.text)
    if not app:
        if "Too many requests" in r.text:
            return None, "Too many requests"
        title = TITLE.search(r.text)
        return None, f"HTTP {r.status_code}, title {title.group(1).strip() if title else None!r}"
    props, _ = json.JSONDecoder().raw_decode(r.text, app.end())
    if props["render"]["presenter"]["pagination"]["current"] != page:  # past the last page
        return None, "no such page"
    return props, ""


def next_form(text):
    """the fields of the page's "Next" form (query, page, the search token sc…), or None on the last page"""
    form = NEXT.search(text)
    if not form:
        return None
    attrs = (dict(re.findall(r'(\w+)="([^"]*)"', tag)) for tag in re.findall(r"<input[^>]*>", form.group(1)))
    return {a["name"]: html.unescape(a.get("value", "")) for a in attrs if "name" in a}


def web(props):
    return [x for b in props["render"]["presenter"]["regions"]["mainline"] if b["display_type"].startswith("web-")
            for x in b["results"]]


async def search(query, pages=1, proxy=None):
    """[(page, its results JSON)] of pages 1..pages that came, in order"""
    async with AsyncSession(impersonate=IMPERSONATE, proxy=proxy, timeout=60, max_clients=max(10, pages)) as s:
        url = f"{BASE}/sp/search?{urlencode({'query': query})}"
        try:
            r = await fetch(s, "GET", url)
            found = CHALLENGE.search(r.text)
            if found:
                t = time.monotonic()
                ch = json.loads(found.group(1))
                c, difficulty = ch["challenge"], ch["rules"]["difficulty"]
                nonce, h = solve(c["randomData"], difficulty)
                ms = round(1000 * (time.monotonic() - t))
                say(f"proof of work, difficulty {difficulty}: nonce {nonce:,} in {ms} ms")
                r = await fetch(s, "GET", f"{BASE}/.within.website/x/cmd/anubis/api/pass-challenge",
                                params={"id": c["id"], "response": h, "nonce": nonce, "redir": url, "elapsedTime": ms})
        except Blocked as e:
            raise SystemExit(f"Startpage is blocking searches from this address for now (it sends them to {e}); "
                             f"try again later, or use --proxy")
        first, why = results_of(r, 1)
        if first is None:
            raise SystemExit(f"no results in Startpage's answer: {why}, {r.url}")
        form = next_form(r.text)
        say(f"page 1: {len(web(first))} results" + ("" if form else "; it is the last page"))
        if not form:
            return [(1, first)]

        async def page(p):
            t = time.monotonic()
            try:
                got, why = results_of(await fetch(s, "POST", f"{BASE}/sp/search", data=dict(form, page=str(p))), p)
            except Blocked as e:
                got, why = None, f"blocked: sent to {e}"
            except Exception as e:  # noqa: BLE001 - one page's failure leaves the others
                got, why = None, f"{type(e).__name__}: {e}"
            say(f"page {p}: {len(web(got))} results in {time.monotonic() - t:.1f} s" if got else
                f"page {p}: left out ({why})")
            return p, got

        rest = await asyncio.gather(*(page(p) for p in range(2, pages + 1)))
    return [(1, first)] + [(p, got) for p, got in rest if got]


def main():
    ap = argparse.ArgumentParser(description="Startpage's first n pages of web results for a query, as JSON")
    ap.add_argument("query")
    ap.add_argument("-n", "--pages", type=int, default=1, help="pages to fetch, 1 and 2..n at once (default 1)")
    ap.add_argument("--raw", action="store_true", help="print all Startpage returned for each page, untouched")
    ap.add_argument("--proxy", help="e.g. socks5h://127.0.0.1:1080 or http://user:pass@host:port")
    a = ap.parse_args()
    got = asyncio.run(search(a.query, max(1, a.pages), a.proxy))
    if a.raw:
        out = [{"page": p, "regions": props["render"]["presenter"]["regions"],
                "pagination": props["render"]["presenter"]["pagination"]} for p, props in got]
    else:
        out = [{"page": p, **{k: v for k, v in r.items() if k != "faviconData"}} for p, props in got for r in web(props)]
        say(f"{len(out)} web results from {len(got)} pages, {len({r['clickUrl'] for r in out})} different links")
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
