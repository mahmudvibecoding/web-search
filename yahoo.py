# /// script
# requires-python = ">=3.10"
# dependencies = ["curl_cffi==0.17.0", "lxml==6.2.1"]
# ///
"""Yahoo's first n pages of web results for a query, as JSON on stdout.

    uv run yahoo.py "toshkent metro"            page 1 (7 results)
    uv run yahoo.py -n 5 "toshkent metro"       pages 1-5, all asked at once
    uv run yahoo.py --host de "..."             start with another of Yahoo's hosts (de.search.yahoo.com)
    uv run yahoo.py --proxy socks5h://127.0.0.1:1080 "..."

Yahoo's desktop search (search.yahoo.com/search) answers scripts with an empty HTTP 500 or not at all; its mobile page
(search.yahoo.com/mobile/s) answers with results: 7 a page, page n starting at result b = 7(n - 1) + 1, so pages don't
depend on each other. The results are Bing's. Each result is given with its page, title, url (the address inside
Yahoo's redirect link), yahooUrl (that link), site, displayUrl, description (HTML, with <b>), favicon and, for a rich
result, the tabs Yahoo shows under it (name, text, url), and the host that answered. A link can be on two pages; repeats
are kept.

Every one of Yahoo's regional hosts has the same mobile page (search, uk, de, fr, ca, au, in, sg, malaysia, hk, tw, es,
it, br .search.yahoo.com), each with its own ranking of the same index. All pages are asked of the first host, so they
follow one ranking; a page that host fails to give (an error, a refusal, an empty page) is asked of the next host, and
so on down the list.
"""
import argparse
import asyncio
import json
import re
import sys
import time
from urllib.parse import unquote

from curl_cffi.requests import AsyncSession
from lxml import html

HOSTS = ["search.yahoo.com", "uk.search.yahoo.com", "de.search.yahoo.com", "fr.search.yahoo.com", "ca.search.yahoo.com",
         "au.search.yahoo.com", "in.search.yahoo.com", "sg.search.yahoo.com", "malaysia.search.yahoo.com",
         "hk.search.yahoo.com", "tw.search.yahoo.com", "es.search.yahoo.com", "it.search.yahoo.com", "br.search.yahoo.com"]
IMPERSONATE = "chrome146"
PER_PAGE = 7
TARGET = re.compile(r"/RU=([^/]+)/R[KS]=")
ALGO = 'div[contains(concat(" ", normalize-space(@class), " "), " algo ")]'
START = time.monotonic()


def say(text):
    print(f"[{time.monotonic() - START:5.1f}s] {text}", file=sys.stderr, flush=True)


def target(href):
    """the address inside a Yahoo redirect link"""
    m = TARGET.search(href or "")
    return unquote(m.group(1)) if m else href


def inner(el):
    """an element's content as HTML, without its own tag nor a lone <span> around it all (rich results' text)"""
    if len(el) == 1 and el[0].tag == "span" and not (el.text or "").strip() and not (el[0].tail or "").strip():
        el = el[0]
    return ((el.text or "") + "".join(html.tostring(c, encoding="unicode", with_tail=True) for c in el)).strip()


def own(algo, path):
    """the elements under a result that belong to it: lxml puts the results after a rich one inside it"""
    return [el for el in algo.xpath(path) if el.xpath(f"ancestor::{ALGO}[1]")[0] is algo]


def result(algo):
    link = own(algo, './/a[@data-matarget="algo"]')[0]
    shown = link.xpath('.//span[contains(@class, "va-mid")]')
    texts = [p for p in own(algo, './/div[contains(@class, "compText")]/p') if not p.xpath(".//a")]
    out = {"title": " ".join(" ".join(link.xpath(".//h3//text()")).split()),
           "url": target(link.get("href")),
           "yahooUrl": link.get("href"),
           "site": " ".join(shown[0].xpath('./span/text()')).strip() if shown else "",
           "displayUrl": " ".join(shown[0].xpath("./text()")).strip() if shown else "",
           "description": inner(texts[0]) if texts else "",
           "favicon": (link.xpath(".//img/@src") or [""])[0]}
    names = [" ".join(" ".join(li.xpath(".//text()")).split())
             for li in own(algo, './/li[contains(@class, "algoTabsBinder-tab")]')]
    tabs = own(algo, './/div[contains(@class, "algoTabsBinder-content")]')
    if tabs:
        out["tabs"] = [{"name": names[i] if i < len(names) else "",
                        "text": " ".join(" ".join(tab.xpath('.//div[contains(@class, "compText")]//span//text()')).split()),
                        "url": target((tab.xpath(".//a/@href") or [""])[0])} for i, tab in enumerate(tabs)]
    return out


def results_of(r):
    """(the page's results, or None and why not)"""
    if r.status_code != 200 or not r.text:
        return None, f"HTTP {r.status_code}, {len(r.text):,} bytes"
    doc = html.fromstring(r.text)
    algos = doc.xpath(f"//{ALGO}")
    if not algos:
        title = doc.xpath("//title/text()")
        return None, f"no results on the page (title {title[0].strip() if title else None!r})"
    return [result(a) for a in algos], ""


async def search(query, pages=1, proxy=None, hosts=HOSTS):
    """[(page, the host that gave it, its results)] of pages 1..pages that came, in order"""
    async with AsyncSession(impersonate=IMPERSONATE, proxy=proxy, timeout=60, max_clients=max(10, pages)) as s:
        async def page(p):
            t = time.monotonic()
            for i, host in enumerate(hosts):
                try:
                    r = await s.get(f"https://{host}/mobile/s", params={"p": query, "b": str(PER_PAGE * (p - 1) + 1)})
                    got, why = results_of(r)
                except Exception as e:  # noqa: BLE001 - the next host is asked instead
                    got, why = None, f"{type(e).__name__}: {e}"
                if got:
                    say(f"page {p}: {len(got)} results from {host} in {time.monotonic() - t:.1f} s")
                    return p, host, got
                say(f"page {p}: {host} gave none ({why})" + ("; asking the next host" if i + 1 < len(hosts) else ""))
            say(f"page {p}: left out (no host gave it)")
            return p, None, None

        got = await asyncio.gather(*(page(p) for p in range(1, pages + 1)))
    return [(p, host, res) for p, host, res in got if res]


def main():
    ap = argparse.ArgumentParser(description="Yahoo's first n pages of web results for a query, as JSON")
    ap.add_argument("query")
    ap.add_argument("-n", "--pages", type=int, default=1, help="pages to fetch, all at once (default 1)")
    ap.add_argument("--host", help="the host to ask first, e.g. de or de.search.yahoo.com (default search.yahoo.com)")
    ap.add_argument("--proxy", help="e.g. socks5h://127.0.0.1:1080 or http://user:pass@host:port")
    a = ap.parse_args()
    hosts = HOSTS
    if a.host:
        first = a.host if "." in a.host else ("search.yahoo.com" if a.host in ("us", "www") else f"{a.host}.search.yahoo.com")
        hosts = [first] + [h for h in HOSTS if h != first]
    got = asyncio.run(search(a.query, max(1, a.pages), a.proxy, hosts))
    out = [{"page": p, **r, "host": host} for p, host, res in got for r in res]
    say(f"{len(out)} web results from {len(got)} pages, {len({r['url'] for r in out})} different links")
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
