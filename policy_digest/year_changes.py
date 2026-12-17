"""
"Ce qui change en 2027": turns each tracked text into a list of concrete changes.

For every item on the 2027 page (a Journal officiel text, or a Service-Public
article such as "Ce qui change en janvier 2027"), the AI reads the full text and
returns each change that takes effect in 2027 and matters to YFIP clients:

  {"area": "...", "date": "2027-01-01",
   "fr": {"title": "...", "what": "...", "notes": ["...", "..."]},
   "en": {...same in English...},
   "legifrance_url": "https://www.legifrance.gouv.fr/..." or null,
   "ref": "Décret n° 2026-1150 du 3 décembre 2026" or null}

The result is stored on the item ("changes_2027"), so each text is read once.
"""
import json
import os
import re
from urllib.parse import quote, urljoin

import requests

import summarize

AREAS = ["Droit des étrangers / CESEDA", "Ressortissants étrangers", "Droit du travail",
         "Sécurité sociale", "Logement", "Fiscalité", "Autre"]
MAX_PER_RUN = 40
MAX_TEXT_CHARS = 60_000
UA = {"User-Agent": "YFIP-veille-juridique/1.0 (+https://github.com/YFIP/Policy-Tool)"}

PROMPT = """You help Your Friend in Paris (YFIP), a relocation and immigration consultancy
for foreigners (mostly Americans) moving to, living and working in France.

Below is an official French text or government news article. List EVERY concrete change
it describes that takes effect in 2027 (on 1 January 2027 or later in 2027) and that
matters to YFIP clients or to YFIP itself. Main areas:
- droit des étrangers / CESEDA (visas, titres de séjour, naturalisation, examens civiques...)
- ressortissants étrangers (rights and obligations of foreign nationals)
- droit du travail (hiring, contracts, minimum wage, employer obligations)
- sécurité sociale (PUMa, CPAM, cotisations, health cover, benefits)
Also include, as "Logement" or "Fiscalité", changes a newly arrived household would
clearly feel (rent rules, rental housing standards, income tax, property tax).
Skip anything with no practical effect for these people.

Reply with ONE JSON object and nothing else:
{{"changes": [
  {{"area": one of {areas},
    "date": "YYYY-MM-DD when it takes effect, or null",
    "fr": {{"title": "short headline of the change, in French",
            "what": "1-2 plain sentences saying exactly what changes - give the numbers, amounts, deadlines, documents, who qualifies",
            "notes": ["2-3 key notes: who is affected, transition rules or conditions, and what YFIP should tell clients"]}},
    "en": {{same keys, same content, in plain English}},
    "legifrance_url": "the most relevant legifrance.gouv.fr link from the LINKS list below, or null",
    "ref": "the official reference of the legal text (e.g. 'Décret n° 2026-1150 du 3 décembre 2026', 'Loi n° 2026-... de financement de la sécurité sociale pour 2027'), or null"
  }}
]}}
Use an empty list if nothing qualifies. Don't invent changes the text doesn't state.

TITLE: {title}
PUBLISHED: {date}
SOURCE: {source}
LINKS (Légifrance links found in the page):
{links}

TEXT:
{body}
"""


def _strip(html_text):
    text = re.sub(r"(?is)<(script|style|nav|header|footer)[^>]*>.*?</\1>", " ", html_text or "")
    text = re.sub(r"<br\s*/?>|</p>|</li>|</h\d>", "\n", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"&nbsp;|&#160;", " ", text)
    text = re.sub(r"[ \t\xa0]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def read_web_page(url):
    """(text, [(legifrance_url, anchor text)]) for a public news page."""
    r = requests.get(url, headers=UA, timeout=30)
    r.raise_for_status()
    html_ = r.text
    main = re.search(r"(?is)<main[^>]*>(.*)</main>", html_)
    body = main.group(1) if main else html_
    links = []
    for href, anchor in re.findall(r'(?is)<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', body):
        full = urljoin(url, href.replace("&amp;", "&"))
        if "legifrance.gouv.fr" in full:
            links.append((full, _strip(anchor)[:200]))
    seen, uniq = set(), []
    for l in links:
        if l[0] not in seen:
            seen.add(l[0])
            uniq.append(l)
    return _strip(body), uniq


def _jorf_id(link):
    m = re.search(r"(JORFTEXT\d+)", link or "")
    return m.group(1) if m else None


def _parse(reply):
    m = re.search(r"\{.*\}", reply, re.S)
    data = json.loads(m.group(0)) if m else {}
    out = []
    for c in data.get("changes") or []:
        if not isinstance(c, dict) or not (c.get("fr") or {}).get("what"):
            continue
        if c.get("area") not in AREAS:
            c["area"] = "Autre"
        for lang in ("fr", "en"):
            block = c.get(lang) or {}
            if isinstance(block.get("notes"), str):
                block["notes"] = [block["notes"]]
            c[lang] = block
        url = c.get("legifrance_url")
        c["legifrance_url"] = url if isinstance(url, str) and "legifrance.gouv.fr" in url else None
        out.append(c)
    return out


def extract(item, legifrance_client=None):
    """List of changes for one item. Raises on network/API errors."""
    link = item.get("link", "")
    jorf = _jorf_id(link)
    links = []
    if jorf and legifrance_client is not None:
        from legifrance import text_parts
        _, body = text_parts(legifrance_client.get_text(jorf))
        links = [(link, item.get("title", ""))]
    elif jorf:
        body = item.get("title", "")
        links = [(link, item.get("title", ""))]
    else:
        body, links = read_web_page(link)
    msg = summarize._get_client().messages.create(
        model=summarize.MODEL,
        max_tokens=6000,
        messages=[{"role": "user", "content": PROMPT.format(
            areas=json.dumps(AREAS, ensure_ascii=False),
            title=item.get("title", ""), date=item.get("date") or "n/a", source=item.get("source", ""),
            links="\n".join(f"- {u} ({a})" for u, a in links[:80]) or "(none)",
            body=(body or item.get("title", ""))[:MAX_TEXT_CHARS])}],
    )
    reply = "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    changes = _parse(reply)
    for c in changes:
        if not c["legifrance_url"] and jorf:
            c["legifrance_url"] = link
    return changes


def legifrance_link(change):
    """Where the 'Voir sur Légifrance' button goes: the text itself if known,
    else a Légifrance search for its reference."""
    if change.get("legifrance_url"):
        return change["legifrance_url"]
    if change.get("ref"):
        return "https://www.legifrance.gouv.fr/search/all?tab_selection=all&query=" + quote(change["ref"])
    return None


def make_legifrance_client():
    cid = os.environ.get("LEGIFRANCE_CLIENT_ID", "").strip()
    secret = os.environ.get("LEGIFRANCE_CLIENT_SECRET", "").strip()
    if not (cid and secret):
        return None
    from legifrance import LegifranceClient
    return LegifranceClient(cid, secret, os.environ.get("LEGIFRANCE_ENV", "production").strip().lower())


def enrich(store, limit=MAX_PER_RUN):
    """Fill in 'changes_2027' for items not read yet. Returns (done, errors)."""
    if not summarize.available():
        return 0, ["ANTHROPIC_API_KEY not set: 2027 changes not extracted"]
    client = None
    done, errors = 0, []
    for item in store.get("items", []):
        if item.get("changes_checked") or done >= limit:
            continue
        if client is None and _jorf_id(item.get("link")):
            client = make_legifrance_client()
        try:
            item["changes_2027"] = extract(item, client)
            item["changes_checked"] = True
            done += 1
            print(f"   [2027] {len(item['changes_2027'])} change(s) in: {item.get('title', '')[:80]}")
        except Exception as exc:
            errors.append(f"{item.get('title', '')[:60]}: {str(exc)[:120]}")
    return done, errors
