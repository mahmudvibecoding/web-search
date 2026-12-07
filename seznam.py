# /// script
# requires-python = ">=3.10"
# dependencies = ["curl_cffi==0.17.0", "lxml==6.2.1"]
# ///
"""Seznam's first n pages of web results for a query, as JSON on stdout. Seznam is a Czech search engine with its own
index, so its results lean Czech.

    uv run seznam.py "toshkent metro"            page 1 (up to 10 results; fewer when images or videos take slots)
    uv run seznam.py -n 3 "toshkent metro"       pages 1-3, all asked at once
    uv run seznam.py --proxy socks5h://127.0.0.1:1080 "..."

Page n is search.seznam.cz/?q=…&from=10(n - 1), so pages don't depend on each other. Seznam's class names are
scrambled hashes that change with its releases; the script reads the attributes it marks results with instead: the
title link data-e-a="heading" (a direct address), the address line data-e-a="reference", and the result's own box
(the nearest div with data-n-id) for the snippet and the section links. Each result: page, position, title (HTML, with
<b>), url, displayUrl, snippet (HTML, with <b>), sitelinks (title, url) when given, favicon.
"""
import argparse
import asyncio
import json
import re
import sys
import time

from curl_cffi.requests import AsyncSession
from lxml import html

URL = "https://search.seznam.cz/"
IMPERSONATE = "chrome146"
PER_PAGE = 10
FAVICON = re.compile(r"url\('?([^')]+)'?\)")
START = time.monotonic()


def say(text):
    print(f"[{time.monotonic() - START:5.1f}s] {text}", file=sys.stderr, flush=True)


def inner(el):
    """an element's content as HTML, without its own tag nor a lone <span> around it all"""
    if len(el) == 1 and el[0].tag == "span" and not (el.text or "").strip() and not (el[0].tail or "").strip():
        el = el[0]
    return " ".join(((el.text or "") + "".join(html.tostring(c, encoding="unicode", with_tail=True)
                                                for c in el)).split())


def text(el):
    return " ".join(el.text_content().split())


def result(a, position):
    box = (a.xpath("ancestor::div[@data-n-id][1]") or [a.getparent()])[0]
    shown = box.xpath('.//a[@data-e-a="reference"]')
    blocks = [b for b in box.xpath(".//div[@data-n-id]") if not b.xpath(".//a")]  # the snippet; links are elsewhere
    title = a.xpath("./span")
    icon = FAVICON.search(" ".join(box.xpath('.//span[contains(@style, "background-image")]/@style')))
    out = {"position": position, "title": inner(title[0]) if title else text(a), "url": a.get("href", ""),
           "displayUrl": text(shown[0]) if shown else "",
           "snippet": inner(blocks[0].xpath(".//span")[0]) if blocks and blocks[0].xpath(".//span") else "",
           "favicon": ("https:" + icon.group(1)) if icon and icon.group(1).startswith("//") else (icon.group(1) if icon else "")}
    links = [{"title": text(x), "url": x.get("href", "")} for x in box.xpath(".//a[not(@data-e-a)][@href]") if text(x)]
    if links:
        out["sitelinks"] = links
    return out


def results_of(r, page):
    """(the page's results, or None and why not)"""
    if r.status_code != 200 or not r.text:
        return None, f"HTTP {r.status_code}"
    heads = html.fromstring(r.text).xpath('//a[@data-e-a="heading"]')
    if not heads:
        return None, "no results on the page"
    return [result(a, PER_PAGE * (page - 1) + i + 1) for i, a in enumerate(heads)], ""


async def search(query, pages=1, proxy=None):
    """[(page, its results)] of pages 1..pages that came, in order"""
    async with AsyncSession(impersonate=IMPERSONATE, proxy=proxy, timeout=60, max_clients=max(10, pages)) as s:
        async def page(p):
            t = time.monotonic()
            params = {"q": query, **({"from": str(PER_PAGE * (p - 1))} if p > 1 else {})}
            try:
                got, why = results_of(await s.get(URL, params=params), p)
            except Exception as e:  # noqa: BLE001 - one page's failure leaves the others
                got, why = None, f"{type(e).__name__}: {e}"
            say(f"page {p}: {len(got)} results in {time.monotonic() - t:.1f} s" if got else f"page {p}: left out ({why})")
            return p, got

        got = await asyncio.gather(*(page(p) for p in range(1, pages + 1)))
    return [(p, res) for p, res in got if res]


def main():
    ap = argparse.ArgumentParser(description="Seznam's first n pages of web results for a query, as JSON")
    ap.add_argument("query")
    ap.add_argument("-n", "--pages", type=int, default=1, help="pages to fetch, all at once (default 1)")
    ap.add_argument("--proxy", help="e.g. socks5h://127.0.0.1:1080 or http://user:pass@host:port")
    a = ap.parse_args()
    got = asyncio.run(search(a.query, max(1, a.pages), a.proxy))
    out = [{"page": p, **r} for p, res in got for r in res]
    say(f"{len(out)} web results from {len(got)} pages, {len({r['url'] for r in out})} different links")
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
