# /// script
# requires-python = ">=3.10"
# dependencies = ["curl_cffi==0.17.0"]
# ///
"""Yahoo Japan's first n pages of web results for a query, as JSON on stdout. Yahoo Japan's results are Google's.

    uv run yahoo_japan.py "toshkent metro"            page 1: the web results, every field but the favicon image
    uv run yahoo_japan.py -n 5 "toshkent metro"       pages 1-5, all asked at once
    uv run yahoo_japan.py --raw "toshkent metro"      each page's results and pager as Yahoo Japan gives them
    uv run yahoo_japan.py --proxy socks5h://127.0.0.1:1080 "..."

The results are the JSON each page carries for its React app (__NEXT_DATA__ → pageData: algos, pager). Page n starts
at result b = 10(n - 1) + 1, so pages don't depend on each other. A page shows up to 10 results; some slots go to
blocks that aren't web results, so a page often has 8 or 9. Each result gets the number of its page; repeats are kept.
"""
import argparse
import asyncio
import json
import re
import sys
import time

from curl_cffi.requests import AsyncSession

URL = "https://search.yahoo.co.jp/search"
IMPERSONATE = "chrome146"
PER_PAGE = 10
DATA = re.compile(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', re.S)
TITLE = re.compile(r"<title>(.*?)</title>", re.S)
START = time.monotonic()


def say(text):
    print(f"[{time.monotonic() - START:5.1f}s] {text}", file=sys.stderr, flush=True)


def page_data(r):
    """(the page's pageData, or None and why not)"""
    found = DATA.search(r.text)
    if r.status_code != 200 or not found:
        title = TITLE.search(r.text)
        return None, f"HTTP {r.status_code}, title {title.group(1).strip() if title else None!r}"
    data = json.loads(found.group(1))["props"]["pageProps"]["initialProps"]["pageData"]
    if not data.get("algos"):
        return None, "no results on the page"
    return data, ""


async def search(query, pages=1, proxy=None):
    """[(page, its pageData)] of pages 1..pages that came, in order"""
    async with AsyncSession(impersonate=IMPERSONATE, proxy=proxy, timeout=60, max_clients=max(10, pages)) as s:
        async def page(p):
            t = time.monotonic()
            try:
                got, why = page_data(await s.get(URL, params={"p": query, "ei": "UTF-8", "x": "nl",
                                                               "b": str(PER_PAGE * (p - 1) + 1)}))
            except Exception as e:  # noqa: BLE001 - one page's failure leaves the others
                got, why = None, f"{type(e).__name__}: {e}"
            if got and got["pager"].get("currentPos", p) != p:  # past the last page
                got, why = None, f"no such page (Yahoo Japan answered with page {got['pager'].get('currentPos')})"
            say(f"page {p}: {len(got['algos'])} results in {time.monotonic() - t:.1f} s" if got else
                f"page {p}: left out ({why})")
            return p, got

        got = await asyncio.gather(*(page(p) for p in range(1, pages + 1)))
    return [(p, data) for p, data in got if data]


def main():
    ap = argparse.ArgumentParser(description="Yahoo Japan's (Google's) first n pages of web results, as JSON")
    ap.add_argument("query")
    ap.add_argument("-n", "--pages", type=int, default=1, help="pages to fetch, all at once (default 1)")
    ap.add_argument("--raw", action="store_true", help="print each page's results and pager, untouched")
    ap.add_argument("--proxy", help="e.g. socks5h://127.0.0.1:1080 or http://user:pass@host:port")
    a = ap.parse_args()
    got = asyncio.run(search(a.query, max(1, a.pages), a.proxy))
    if a.raw:
        out = [{"page": p, "algos": data["algos"], "pager": data["pager"]} for p, data in got]
    else:
        out = [{"page": p, **{k: v for k, v in r.items() if k != "faviconImageData"}}
               for p, data in got for r in data["algos"]]
        say(f"{len(out)} web results from {len(got)} pages, {len({r.get('url') for r in out})} different links")
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
