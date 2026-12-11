# web-search

Web search results from the Google, Bing and Yandex indexes through six search engines, as structured JSON: the first n
pages for any query, in parallel where the engine allows. Requests are plain HTTP with a real browser's TLS fingerprint
([curl_cffi](https://github.com/lexiforest/curl_cffi)): no headless browser, no API keys. Startpage's proof-of-work
challenge is solved automatically, and every engine works through a proxy.

## Scripts

| Script | Engine | Index | Per page | Pages | Option |
|---|---|---|---|---|---|
| `startpage.py` | Startpage | Google | 10 | 1, then the rest at once | `--raw` |
| `yahoo_japan.py` | Yahoo Japan | Google | up to 10 | all at once | `--raw` |
| `yahoo.py` | Yahoo | Bing | 7 | all at once | `--host` |
| `bing.py` | Bing | Bing | about 10 | 1, then the rest at once | `--market` |
| `duckduckgo.py` | DuckDuckGo | mostly Bing | 10, then 15 | one by one | |
| `mailru.py` | Mail.ru | Yandex | 10–12 | all at once | |

- `--raw`: each page as the engine gave it (every block, pagination), untouched.
- `--host`: Yahoo's regional host to ask first (`de`, `uk`, `sg`…). A page one host fails to give is asked of the next
  of 14.
- `--market`: Bing's market (`ru-RU`, `en-US`…). Bing then gives page 1 only.

Each script's docstring says how it reads its engine.

## Run

Needs [uv](https://docs.astral.sh/uv/). Each script lists its dependencies in its header (PEP 723), and `uv run`
installs them, and Python 3.10+ if missing, on first use.

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh   # or: brew install uv
```

```bash
git clone https://github.com/mahmudvibecoding/web-search.git && cd web-search
uv run startpage.py "pancake recipe"                       # page 1
uv run startpage.py -n 5 "pancake recipe" > results.json   # pages 1-5
uv run yahoo.py --proxy socks5h://127.0.0.1:1080 "pancake recipe"
```

Every script takes `-n`/`--pages` (default 1) and `--proxy` (`socks5h://host:port`, `http://user:pass@host:port`).

## Output

- stdout: a JSON array, an object a result: the `page` it came from and the engine's fields (title, link, snippet,
  display URL…). A link found on two pages is kept on both.
- stderr: a line a page as it comes (results and seconds, or why it was left out), and the totals.

## Limits

Each engine lets one address search only so much. Past that, Startpage answers "Too many requests" or blocks the
address for a while, Yahoo Japan answers HTTP 429, DuckDuckGo HTTP 202 (a bot check) and Yandex a captcha. A refused
page is reported on stderr and left out. More searches need more addresses, through `--proxy`. Bing at times answers
scripts with results unrelated to the query.
