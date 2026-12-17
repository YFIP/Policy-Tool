"""
Weekly legal & policy watch for YFIP.

Collects the past week's news from French government sources (see
sources.json), keeps what is relevant to YFIP's clients (keywords.json),
and writes:
  - docs/index.html : the web page the team opens (published by Netlify)
  - history.json    : every item reported, by week (the page shows 12 weeks)
  - state.json      : links already reported, so nothing appears twice

Only public government news is read. No client data is involved.

Usage:
  python collect.py                    weekly run (last 8 days)
  python collect.py --days 30          catch-up: re-scan the last 30 days
                                       (texts already reported are not repeated)
  python collect.py --mode 2027        "what changes in 2027": Journal officiel
                                       texts of the last 120 days (or --days N)
                                       mentioning 2027, summarised on docs/2027.html

Weekly runs also add any new 2027-related text to docs/2027.html, so that page
keeps filling up on its own (e.g. décrets published after 31 December).
"""
import argparse
import datetime as dt
import json
import os
import re
import sys
import unicodedata
from urllib.parse import urljoin, urldefrag

import feedparser
import requests
from bs4 import BeautifulSoup

HERE = os.path.dirname(os.path.abspath(__file__))
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36")
HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/rss+xml,*/*;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
}
_browser = None  # started only if a site blocks plain requests
TIMEOUT = 30
LOOKBACK_DAYS = 8          # a little over a week, so nothing falls between runs
MAX_PER_SOURCE = 15
FIRST_RUN_PER_PAGE = 5     # first time a news page is read, report only its newest few
MAX_SUMMARY_CHARS = 300
KEEP_SEEN_DAYS = 180


def norm(text):
    text = unicodedata.normalize("NFKD", text or "")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", text.lower()).strip()


def clean(text, limit=MAX_SUMMARY_CHARS):
    text = BeautifulSoup(text or "", "html.parser").get_text(" ")
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def match_topics(text, keywords):
    t = norm(text)
    hits = []
    for topic, words in keywords.items():
        if topic.startswith("_"):
            continue
        if any(re.search(r"(^|[^a-z])" + re.escape(norm(w)), t) for w in words):
            hits.append(topic)
    return hits


def short_error(url, exc):
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        why = f"erreur HTTP {exc.response.status_code}"
    elif isinstance(exc, (requests.ConnectionError, requests.Timeout)):
        why = "site injoignable"
    else:
        why = str(exc)[:120]
    return f"{url} : {why}"


class Page:
    def __init__(self, content, text):
        self.content, self.text = content, text


def fetch_with_browser(url):
    """Some government sites (ameli, Interior Ministry) block non-browser
    requests with HTTP 403. Retry those with a real headless Chrome."""
    global _browser
    from playwright.sync_api import sync_playwright
    if _browser is None:
        pw = sync_playwright().start()
        _browser = pw.chromium.launch(executable_path=os.environ.get("CHROME_PATH") or None,
                                      args=["--disable-blink-features=AutomationControlled"])
    ctx = _browser.new_context(user_agent=UA, locale="fr-FR")
    page = ctx.new_page()
    try:
        resp = page.goto(url, wait_until="domcontentloaded", timeout=45000)
        try:
            page.wait_for_load_state("networkidle", timeout=15000)
        except Exception:
            pass
        page.wait_for_timeout(3000)  # let bot checks / scripts finish
        if resp is not None and resp.status >= 400 and resp.status not in (403,):
            raise requests.HTTPError(response=type("R", (), {"status_code": resp.status})())
        html_text = page.content()
        if resp is not None and resp.status == 403 and len(html_text) < 5000:
            raise requests.HTTPError(response=type("R", (), {"status_code": 403})())
        return Page(html_text.encode("utf-8"), html_text)
    finally:
        ctx.close()


def fetch(url):
    try:
        r = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
        r.raise_for_status()
        return Page(r.content, r.text)
    except requests.HTTPError as exc:
        if exc.response is not None and exc.response.status_code in (401, 403, 406, 429):
            try:
                return fetch_with_browser(url)
            except ImportError:
                pass
        raise


def read_rss(source, since):
    last_error = None
    for url in source["urls"]:
        try:
            feed = feedparser.parse(fetch(url).content)
            if feed.bozo and not feed.entries:
                raise ValueError(f"not a valid feed ({feed.bozo_exception})")
            items = []
            for e in feed.entries:
                published = None
                for key in ("published_parsed", "updated_parsed"):
                    if e.get(key):
                        published = dt.datetime(*e[key][:6], tzinfo=dt.timezone.utc)
                        break
                if published and published < since:
                    continue
                items.append({
                    "title": clean(e.get("title"), 200),
                    "link": urldefrag(e.get("link", ""))[0],
                    "date": published.date().isoformat() if published else None,
                    "summary": clean(e.get("summary") or e.get("description")),
                })
            return items, url, None
        except Exception as exc:  # try the next URL for this source
            last_error = short_error(url, exc)
    return [], None, last_error


def extract_links(html_bytes, url, source):
    soup = BeautifulSoup(html_bytes, "html.parser")  # bytes: lets the page's own charset decide
    page_title = clean(soup.title.get_text() if soup.title else "", 100)
    all_hrefs = [urljoin(url, a["href"]) for a in soup.find_all("a", href=True)]
    for tag in soup(["nav", "header", "footer", "script", "style"]):
        tag.decompose()
    base_path = re.sub(r"https?://[^/]+", "", url).rstrip("/")
    want = norm(source.get("link_contains", "")).strip("/")
    items, seen = [], set()
    for a in soup.find_all("a", href=True):
        link = urldefrag(urljoin(url, a["href"]))[0]
        path = re.sub(r"https?://[^/]+", "", link).rstrip("/")
        title = clean(a.get_text(" "), 200)
        # "actualites" matches /Actualites/, /actualites/, /actualite/ …
        if (want and want.rstrip("s") not in norm(path)) or path == base_path \
                or path in seen or len(title) < 20 \
                or re.search(r"[?&](page|p)=\d|/page/\d", link):
            continue
        seen.add(path)
        # A short teaser often sits next to the link inside its card.
        card = a.find_parent(["article", "li", "div"])
        summary = clean(card.get_text(" ")) if card else ""
        if summary.startswith(title):
            summary = summary[len(title):].strip(" -–:")
        items.append({"title": title, "link": link, "date": None, "summary": summary})
    diag = f'page title "{page_title}", {len(all_hrefs)} links, e.g. ' + ", ".join(all_hrefs[:8])
    return items, diag


def read_page(source):
    last_error = None
    for url in source["urls"]:
        try:
            items, diag = extract_links(fetch(url).content, url, source)
            if not items:
                # Plain request got a page but no news: maybe a bot-check page
                # or links built by JavaScript. Try again in a real browser.
                try:
                    items, diag = extract_links(fetch_with_browser(url).content, url, source)
                except ImportError:
                    pass
            if not items:
                print(f"   [diagnostic] {source['name']}: {diag}")
                raise ValueError("aucun lien d'actualité trouvé sur la page")
            return items, url, None
        except Exception as exc:
            last_error = short_error(url, exc)
    return [], None, last_error


from render import render_page, render_2027
from legifrance import read_legifrance

JO_TOPIC = "Nouveaux textes au Journal officiel"
YEAR = "2027"
YEAR_PHRASES = ["1er janvier 2027", "pour 2027", "année 2027"]
DEFAULT_2027_DAYS = 120


def mentions_year(item):
    """True if a reported item is about changes in 2027 (title, summary or AI summary)."""
    blob = item.get("title", "") + " " + item.get("summary", "")
    det = item.get("details") or {}
    for lang in ("fr", "en"):
        d = det.get(lang) or {}
        blob += " " + " ".join(str(v) for v in d.values())
    return YEAR in blob


def update_2027(path, page, items, now, note=None, extract=True):
    """Merge items into changes_2027.json, have the AI list each concrete
    change (year_changes.py), and rebuild docs/2027.html."""
    store = load_json(path, {"items": [], "runs": []})
    known = {it["link"] for it in store["items"]}
    added = [it for it in items if it.get("link") and it["link"] not in known]
    store["items"] = added + store["items"]
    if extract:
        import year_changes
        done, errors = year_changes.enrich(store)
        if done or errors:
            print(f"2027 page: {done} text(s) read" + (f"; problems: {errors}" if errors else ""))
    if note:
        store["runs"] = ([{"date": now.date().isoformat(), "note": note, "added": len(added)}] + store["runs"])[:20]
    with open(path, "w", encoding="utf-8") as f:
        json.dump(store, f, ensure_ascii=False, indent=1)
    with open(page, "w", encoding="utf-8") as f:
        f.write(render_2027(store, now))
    return len(added)


def run_2027(args, sources, keywords, now):
    """Collect Journal officiel texts mentioning 2027 and rebuild the 2027 page."""
    days = args.days or DEFAULT_2027_DAYS
    since = now - dt.timedelta(days=days)
    src = next(s for s in sources if s["type"] == "legifrance")
    found, notes, problems = {}, [], []
    for phrase in YEAR_PHRASES:
        try:
            items, used, error = read_legifrance(src, since, match_topics, keywords, norm, phrase=phrase)
        except Exception as exc:
            items, used, error = [], None, short_error("API Légifrance", exc)
        if error == "SKIP":
            print("– Légifrance skipped (LEGIFRANCE_CLIENT_ID / LEGIFRANCE_CLIENT_SECRET not set)")
            return
        if error:
            problems.append(f'"{phrase}": {error}')
            continue
        notes.append(used)
        for it in items:
            it["topics"] = it.pop("matched_topics", []) or ["Autre"]
            it.pop("nature", None)
            it["source"] = src["name"]
            found.setdefault(it["link"], it)
    note = f"Recherche sur {days} jours : " + " | ".join(notes) + (f" | Problèmes : {problems}" if problems else "")
    n = update_2027(args.changes, args.page_2027, list(found.values()), now, note)
    print(note)
    print(f"\n2027 page: {len(found)} relevant text(s) found, {n} new.")
    if problems and not found:
        sys.exit(1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", default=os.path.join(HERE, "state.json"))
    ap.add_argument("--sources", default=os.path.join(HERE, "sources.json"))
    ap.add_argument("--keywords", default=os.path.join(HERE, "keywords.json"))
    ap.add_argument("--history", default=os.path.join(HERE, "history.json"))
    ap.add_argument("--page", default=os.path.join(HERE, "..", "docs", "index.html"))
    ap.add_argument("--page-2027", default=os.path.join(HERE, "..", "docs", "2027.html"))
    ap.add_argument("--changes", default=os.path.join(HERE, "changes_2027.json"))
    ap.add_argument("--mode", choices=["weekly", "2027"], default="weekly")
    ap.add_argument("--days", type=int, default=0,
                    help="how many days back to read (weekly default 8, 2027 default 120)")
    args = ap.parse_args()

    now = dt.datetime.now(dt.timezone.utc)
    sources = load_json(args.sources, {})["sources"]
    keywords = load_json(args.keywords, {})
    if args.mode == "2027":
        return run_2027(args, sources, keywords, now)

    days = args.days or LOOKBACK_DAYS
    since = now - dt.timedelta(days=days)
    state = load_json(args.state, {"seen": {}, "initialised": []})

    all_items, problems, report = [], [], []
    titles_seen = set()
    for src in sources:
        name = src["name"]
        if src["type"] == "rss":
            items, used_url, error = read_rss(src, since)
        elif src["type"] == "legifrance":
            try:
                items, used_url, error = read_legifrance(src, since, match_topics, keywords, norm)
            except Exception as exc:
                items, used_url, error = [], None, short_error("API Légifrance", exc)
            if error == "SKIP":
                report.append(f"– {name}: skipped (LEGIFRANCE_CLIENT_ID / LEGIFRANCE_CLIENT_SECRET not set)")
                continue
        else:
            items, used_url, error = read_page(src)
        if error:
            problems.append(f"{name} ({error})")
            report.append(f"✗ {name}: {error}")
            continue

        first_time = src["type"] == "page" and name not in state["initialised"]
        kept = []
        for it in items:
            if not it["link"] or it["link"] in state["seen"]:
                continue
            if src["type"] == "legifrance":
                # Already filtered by nature/keywords; every text goes in the JO section,
                # with the client topics it matches as extra tags for the filters.
                topics = [JO_TOPIC] + it.pop("matched_topics", [])
                it.pop("nature", None)
            else:
                topics = match_topics(it["title"] + " " + it["summary"], keywords)
            if src.get("keyword_filter") and not topics:
                continue
            if norm(it["title"]) in titles_seen:  # same article in two feeds
                continue
            titles_seen.add(norm(it["title"]))
            it["source"] = name
            it["topics"] = topics or [src.get("default_topic", "Autre")]
            kept.append(it)

        new_links = [it["link"] for it in items if it["link"]]
        if first_time:
            # Don't report a page's whole back catalogue on the first run.
            kept = kept[:FIRST_RUN_PER_PAGE]
            state["initialised"].append(name)
            for link in new_links:
                state["seen"].setdefault(link, now.date().isoformat())
        kept = kept[:src.get("max_items", MAX_PER_SOURCE)]
        for it in kept:
            state["seen"][it["link"]] = now.date().isoformat()
        all_items += kept
        report.append(f"✓ {name}: {len(items)} read, {len(kept)} new & relevant ({used_url})")

    # Forget links older than KEEP_SEEN_DAYS so the file doesn't grow forever.
    cutoff = (now - dt.timedelta(days=KEEP_SEEN_DAYS)).date().isoformat()
    state["seen"] = {k: v for k, v in state["seen"].items() if v >= cutoff}

    history = load_json(args.history, {"weeks": []})
    week = {
        "start": (now - dt.timedelta(days=max(7, days - 1))).date().isoformat(),
        "end": now.date().isoformat(),
        "items": all_items,
        "problems": problems,
    }
    # A second run on the same day adds to that day's entry instead of replacing it.
    same_day = next((w for w in history["weeks"] if w["end"] == week["end"]), None)
    if same_day:
        week["items"] = same_day["items"] + all_items
        week["start"] = min(week["start"], same_day["start"])
        week["problems"] = problems or same_day.get("problems", [])
    history["weeks"] = [week] + [w for w in history["weeks"] if w["end"] != week["end"]]
    history["weeks"] = history["weeks"][:12]

    os.makedirs(os.path.dirname(os.path.abspath(args.page)), exist_ok=True)
    with open(args.page, "w", encoding="utf-8") as f:
        f.write(render_page(history, now, watch=next((s for s in sources if s["type"] == "legifrance"), None)))
    with open(args.history, "w", encoding="utf-8") as f:
        json.dump(history, f, ensure_ascii=False, indent=1)
    with open(args.state, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1, sort_keys=True)

    # Anything new about 2027 also goes on the 2027 page.
    # (Also reads any 2027 text not yet broken down into changes.)
    year_items = [it for it in all_items if mentions_year(it)]
    if True:
        n = update_2027(args.changes, args.page_2027, year_items, now)
        report.append(f"→ 2027 page: {n} new item(s)")

    print("\n".join(report))
    print(f"\nTotal: {len(all_items)} new item(s) added to the page; {len(problems)} source problem(s).")
    # Fail only if every source failed: then something is wrong with the run itself.
    active = [s for s in sources if not any(r.startswith(f"– {s['name']}:") for r in report)]
    if active and len(problems) == len(active):
        sys.exit(1)


if __name__ == "__main__":
    main()
