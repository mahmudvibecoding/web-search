# /// script
# requires-python = ">=3.10"
# dependencies = ["curl_cffi==0.17.0", "lxml==6.2.1"]
# ///
"""Mail.ru's first n pages of web results for a query, as JSON on stdout. Mail.ru's results are Yandex's.

    uv run mailru.py "toshkent metro"            page 1 (10 results)
    uv run mailru.py -n 3 "toshkent metro"       pages 1-3, all asked at once
    uv run mailru.py --proxy socks5h://127.0.0.1:1080 "..."

Mail.ru's search page (mail.ru/search, where go.mail.ru/search sends it) holds no results of its own: it shows the
results of yandex.ru/search/ asked with Mail.ru's partner parameters (clid=2708947, promo=mail.ru,
search_source=mailru_desktop), the address its page links. That address answers with Yandex's results page; page n is
p = n - 1, so pages don't depend on each other. Yandex's own search (yandex.ru/search without them, ya.ru, yandex.com)
answers scripts with a captcha; after a handful of pages from one address this one does too, and such pages are
reported and left out. Each result: page, position, title (HTML, with <b>), url, displayUrl, snippet (HTML, with <b>),
sitelinks (title, url) and missing (the query's words Yandex didn't find on the page) when Yandex gives them. Ads and
other blocks (images, video, related searches) are left out.
"""
import argparse
import asyncio
import json
import sys
import time

from curl_cffi.requests import AsyncSession
from lxml import html

URL = "https://yandex.ru/search/"
MAILRU = {"clid": "2708947", "encoded_text": "", "msid": "1", "mstatid": "112000000", "suggest_reqid": "",
          "promo": "mail.ru", "search_source": "mailru_desktop"}
IMPERSONATE = "chrome146"
PER_PAGE = 10
ITEM = '//li[contains(concat(" ", normalize-space(@class), " "), " serp-item ")][not(@data-fast-name)]'
START = time.monotonic()


def say(text):
    print(f"[{time.monotonic() - START:5.1f}s] {text}", file=sys.stderr, flush=True)


def inner(el):
    """an element's content as HTML, without its own tag"""
    return ((el.text or "") + "".join(html.tostring(c, encoding="unicode", with_tail=True) for c in el)).strip()


def text(el):
    return " ".join(el.text_content().split())


def result(li, position):
    a = li.xpath('.//a[contains(@class, "OrganicTitle-Link")]')
    if not a or li.xpath('.//*[contains(@class, "OrganicAdvLabel")]'):  # no title link, or an ad
        return None
    title = li.xpath('.//*[contains(@class, "OrganicTitleContentSpan")]')
    path = li.xpath('.//*[contains(@class, "Organic-Path")]')
    snippet = li.xpath('.//*[contains(@class, "OrganicTextContent")]')
    out = {"position": position, "title": " ".join(inner(title[0]).split()) if title else text(a[0]),
           "url": a[0].get("href", ""), "displayUrl": " › ".join(text(path[0]).split("›")) if path else "",
           "snippet": " ".join(inner(snippet[0]).split()) if snippet else ""}
    links = [{"title": text(x), "url": x.get("href", "")} for x in li.xpath('.//*[contains(@class, "Sitelinks-Item")]//a')
             if text(x)]
    missing = [text(w) for w in li.xpath('.//*[contains(@class, "MissingWords-Word")]')]
    if links:
        out["sitelinks"] = links
    if missing:
        out["missing"] = missing
    return out


def results_of(r, page):
    """(the page's results, or None and why not)"""
    if "showcaptcha" in str(r.url):
        return None, "Yandex's captcha"
    if r.status_code != 200 or not r.text:
        return None, f"HTTP {r.status_code}"
    out = []
    for li in html.fromstring(r.text).xpath(ITEM):
        res = result(li, PER_PAGE * (page - 1) + len(out) + 1)
        if res:
            out.append(res)
    return (out, "") if out else (None, "no results on the page")


async def search(query, pages=1, proxy=None):
    """[(page, its results)] of pages 1..pages that came, in order"""
    async with AsyncSession(impersonate=IMPERSONATE, proxy=proxy, timeout=60, max_clients=max(10, pages)) as s:
        async def page(p):
            t = time.monotonic()
            params = dict(MAILRU, text=query, **({"p": str(p - 1)} if p > 1 else {}))
            try:
                got, why = results_of(await s.get(URL, params=params, headers={"Referer": "https://mail.ru/"}), p)
            except Exception as e:  # noqa: BLE001 - one page's failure leaves the others
                got, why = None, f"{type(e).__name__}: {e}"
            say(f"page {p}: {len(got)} results in {time.monotonic() - t:.1f} s" if got else f"page {p}: left out ({why})")
            return p, got

        got = await asyncio.gather(*(page(p) for p in range(1, pages + 1)))
    return [(p, res) for p, res in got if res]


def main():
    ap = argparse.ArgumentParser(description="Mail.ru's (Yandex's) first n pages of web results for a query, as JSON")
    ap.add_argument("query")
    ap.add_argument("-n", "--pages", type=int, default=1, help="pages to fetch, all at once (default 1)")
    ap.add_argument("--proxy", help="e.g. socks5h://127.0.0.1:1080 or http://user:pass@host:port")
    a = ap.parse_args()
    got = asyncio.run(search(a.query, max(1, a.pages), a.proxy))
    out = [{"page": p, **r} for p, res in got for r in res]
    for i, r in enumerate(out, 1):  # pages hold 10 to 12 results: number them through
        r["position"] = i
    say(f"{len(out)} web results from {len(got)} pages, {len({r['url'] for r in out})} different links")
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
