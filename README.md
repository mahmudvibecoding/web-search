# web-search

Web search results from the Google, Bing and Yandex indexes through six search engines, as structured JSON: the first n
pages for any query, in parallel where the engine allows. Requests are plain HTTP with a real browser's TLS fingerprint:
no browser, no API keys. Startpage's proof-of-work challenge is solved automatically, and every engine works through a
proxy.

## Scripts

| Script | Engine | Results from | Per page | Pages |
|---|---|---|---|---|
| `startpage.py` | Startpage | Google | 10 | in parallel after page 1 |
| `yahoo_japan.py` | Yahoo Japan | Google | up to 10 | in parallel |
| `yahoo.py` | Yahoo | Bing | 7 | in parallel |
| `bing.py` | Bing | Bing | about 10 | in parallel after page 1 |
| `duckduckgo.py` | DuckDuckGo | mostly Bing | 10, then 15 | one by one |
| `mailru.py` | Mail.ru | Yandex | 10–12 | in parallel |

Details on each engine are at the top of its script.

## Install

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh   # or: brew install uv
git clone https://github.com/mahmudvibecoding/web-search.git
cd web-search
```

[uv](https://docs.astral.sh/uv/) installs Python and the dependencies the first time a script runs.

## Usage

```bash
# first page
uv run startpage.py "pancake recipe"

# first 5 pages, saved to a file
uv run startpage.py -n 5 "pancake recipe" > results.json

# through a proxy
uv run yahoo.py --proxy socks5h://127.0.0.1:1080 "pancake recipe"
```

| Option | Scripts | What it does |
|---|---|---|
| `-n`, `--pages` | all | pages to fetch (default 1) |
| `--proxy` | all | proxy URL: `socks5h://host:port`, `http://user:pass@host:port` |
| `--raw` | startpage, yahoo_japan | each page's data as the engine returned it |
| `--host` | yahoo | regional host to try first: `de`, `uk`, `sg`… (the other 13 are fallbacks) |
| `--market` | bing | Bing market: `ru-RU`, `en-US`… (first page only) |

## Output

Results go to stdout as a JSON array. Each result carries the `page` it came from; the other fields depend on the
engine. The first result of `uv run duckduckgo.py "pancake recipe"`, snippet shortened:

```json
{
  "page": 1,
  "position": 1,
  "title": "Good Old-Fashioned Pancakes Recipe (with Video)",
  "url": "https://www.allrecipes.com/recipe/21014/good-old-fashioned-pancakes/",
  "ddgUrl": "https://www.allrecipes.com/recipe/21014/good-old-fashioned-pancakes/",
  "displayUrl": "www.allrecipes.com/recipe/21014/good-old-fashioned-pancakes/",
  "snippet": "This easy <b>pancake</b> <b>recipe</b> makes delicious, fluffy homemade <b>pancakes</b> from scratch…",
  "favicon": "https://external-content.duckduckgo.com/ip3/www.allrecipes.com.ico"
}
```

Progress goes to stderr, a line per page, so `> results.json` saves only the results.

## Limits

Each engine lets one address search only so much. Past that, Startpage answers "Too many requests" or blocks the
address for a while, Yahoo Japan answers HTTP 429, DuckDuckGo HTTP 202 (a bot check) and Yandex a captcha. A refused
page is reported on stderr and left out. More searches need more addresses, through `--proxy`. Bing at times answers
scripts with results unrelated to the query.
