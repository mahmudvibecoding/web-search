# /// script
# requires-python = ">=3.10"
# dependencies = ["curl_cffi==0.17.0", "lxml==6.2.1"]
# ///
"""Bing's first n pages of web results for a query, as JSON on stdout.

    uv run bing.py "toshkent metro"                 page 1 (about 10 results)
    uv run bing.py -n 5 "toshkent metro"            pages 1-5: page 1, then 2-5 all at once
    uv run bing.py --market ru-RU "..."             one of Bing's markets (ru-RU, en-US, tr-TR…): page 1 only
    uv run bing.py --proxy socks5h://127.0.0.1:1080 "..."

Page n is www.bing.com/search?q=…&first=10(n - 1) + 1&FORM=PERE, asked with the cookies Bing's page 1 sets (without
them, or without FORM=PERE, Bing answers page 1 again), so page 1 comes first, then pages 2..n all at once. Bing picks
the market from the address. A market of our choosing (mkt=, or setmkt's cookie) makes page 1's results match the query
better (for Uzbekistan's address, «toshkent metro» gave pages about Tashkent on page 1, metro pages from page 2 on), but
then Bing answers every later page as page 1, so --market gives page 1 only. Each result: page, position, title (HTML, with <strong>), url (the address inside Bing's redirect link), bingUrl
(that link), site, displayUrl, snippet (HTML), favicon. Ads and other blocks are left out.
"""
import argparse
import asyncio
import base64
import json
import re
import sys
import time

from curl_cffi.requests import AsyncSession
from lxml import html

URL = "https://www.bing.com/search"
IMPERSONATE = "chrome146"
PER_PAGE = 10
TARGET = re.compile(r"[?&]u=a1([^&]+)")
BING_PARAMS = re.compile(r"&(?:ntb|msockid)=[^&]*")  # Bing's own, appended to some targets
START = time.monotonic()


def say(text):
    print(f"[{time.monotonic() - START:5.1f}s] {text}", file=sys.stderr, flush=True)


def inner(el):
    """an element's content as HTML, without its own tag"""
    return ((el.text or "") + "".join(html.tostring(c, encoding="unicode", with_tail=True) for c in el)).strip()


def target(href):
    """the address inside a Bing redirect link (…/ck/a?…&u=a1<base64url>…), or the link itself"""
    m = TARGET.search(href)
    if not m:
        return href
    try:
        url = base64.urlsafe_b64decode(m.group(1) + "=" * (-len(m.group(1)) % 4)).decode()
    except ValueError:
        return href
    if url.startswith("/"):  # Bing's own page: for some YouTube results its video viewer, the only address it gives
        url = "https://www.bing.com" + url
    return BING_PARAMS.sub("", url)


def text(el):
    return " ".join(el.text_content().split()) if el is not None else ""


def first(nodes):
    return nodes[0] if nodes else None


def results_of(r, page):
    """(the page's results, or None and why not)"""
    if r.status_code != 200 or not r.text:
        return None, f"HTTP {r.status_code}"
    doc = html.fromstring(r.text)
    shown = first(doc.xpath('//*[contains(@class, "sb_pagS")]'))
    if shown is not None and text(shown).isdigit() and int(text(shown)) != page:
        return None, f"Bing answered page {text(shown)}"
    out = []
    for li in doc.xpath('//li[contains(concat(" ", normalize-space(@class), " "), " b_algo ")]'):
        a = first(li.xpath(".//h2//a"))
        if a is None:
            continue
        snippet = first(li.xpath('.//div[contains(@class, "b_caption")]//p'))
        for more in snippet.xpath('.//a[contains(@class, "b_algoReadMore")]') if snippet is not None else []:
            more.drop_tree()  # "Read more": the result's own link again
        icon = li.xpath('.//div[contains(@class, "rms_iac")]/@data-src') or li.xpath('.//div[contains(@class, "tpic")]//img/@src')
        out.append({"position": PER_PAGE * (page - 1) + len(out) + 1, "title": " ".join(inner(a).split()),
                    "url": target(a.get("href", "")), "bingUrl": a.get("href", ""),
                    "site": text(first(li.xpath('.//div[contains(@class, "tptt")]'))),
                    "displayUrl": text(first(li.xpath(".//cite"))),
                    "snippet": " ".join(inner(snippet).split()) if snippet is not None else "",
                    "favicon": icon[0] if icon else ""})
    if not out:
        captcha = "captcha" in r.text.lower() or "/challenge" in r.text
        return None, "a bot check" if captcha else "no results on the page"
    return out, ""


async def search(query, pages=1, market=None, proxy=None):
    """[(page, its results)] of pages 1..pages that came, in order"""
    lang = {"Accept-Language": f"{market},{market.split('-')[0]};q=0.9" if market else "en-US,en;q=0.9"}
    if market and pages > 1:
        say("with a market Bing answers every page as page 1: page 1 only")
        pages = 1
    async with AsyncSession(impersonate=IMPERSONATE, proxy=proxy, timeout=60, max_clients=max(10, pages)) as s:
        async def page(p, referer=None):
            t = time.monotonic()
            params = {"q": query, **({"mkt": market} if market else {})}
            if p > 1:
                params.update(first=str(PER_PAGE * (p - 1) + 1), FORM="PERE")
            try:
                r = await s.get(URL, params=params, headers=dict(lang, Referer=referer) if referer else lang)
                got, why = results_of(r, p)
            except Exception as e:  # noqa: BLE001 - one page's failure leaves the others
                r, got, why = None, None, f"{type(e).__name__}: {e}"
            say(f"page {p}: {len(got)} results in {time.monotonic() - t:.1f} s" if got else f"page {p}: left out ({why})")
            return p, got, r

        _, res, r = await page(1)  # its cookies are what later pages need
        got = [(1, res)]
        if r is not None and pages > 1:
            got += [(p, res) for p, res, _ in await asyncio.gather(*(page(p, str(r.url)) for p in range(2, pages + 1)))]
    return [(p, res) for p, res in got if res]


def main():
    ap = argparse.ArgumentParser(description="Bing's first n pages of web results for a query, as JSON")
    ap.add_argument("query")
    ap.add_argument("-n", "--pages", type=int, default=1, help="pages to fetch, all at once (default 1)")
    ap.add_argument("--market", help="Bing's market, e.g. ru-RU, en-US (default: Bing's pick from the address); page 1 only")
    ap.add_argument("--proxy", help="e.g. socks5h://127.0.0.1:1080 or http://user:pass@host:port")
    a = ap.parse_args()
    got = asyncio.run(search(a.query, max(1, a.pages), a.market, a.proxy))
    out = [{"page": p, **r} for p, res in got for r in res]
    say(f"{len(out)} web results from {len(got)} pages, {len({r['url'] for r in out})} different links")
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
