# Veille juridique et administrative – Your Friend in Paris

A bilingual (FR/EN toggle) web page listing each week's official news relevant to YFIP clients
(immigration/ANEF, Assurance maladie, taxes, housing, work, family),
updated automatically every Monday morning (Paris time).

**Sources:** Service-Public.gouv.fr (particuliers + professionnels),
the Journal officiel via the Légifrance API (new laws, ordinances, and
relevant decrees/arrêtés), plus quick links to the Interior Ministry and ameli.fr.

## How it works
`.github/workflows/veille.yml` runs `policy_digest/collect.py` every Monday.
It reads the sources, keeps new items matching `policy_digest/keywords.json`,
and rebuilds `docs/index.html`, which Netlify publishes (see `netlify.toml`).

## Légifrance (Journal officiel) setup – one time
1. Create an account on https://piste.gouv.fr and log in.
2. Under *Applications*, create an application (sandbox is fine to start, then production).
3. In the *API* catalogue, subscribe that application to **Légifrance** and accept the terms (CGU).
4. Copy the application's **OAuth client_id** and **client_secret**.
5. In this GitHub repo: *Settings > Secrets and variables > Actions > New repository secret*:
   `LEGIFRANCE_CLIENT_ID` and `LEGIFRANCE_CLIENT_SECRET`.
   (Using sandbox keys? Also add a *variable* or secret `LEGIFRANCE_ENV` = `sandbox`.)
6. *Actions > Veille juridique > Run workflow* to test. The run log shows a
   `✓ Légifrance – Journal officiel` line with how many texts were read.

New texts appear in their own section, "Nouveaux textes au Journal officiel".
A text is kept only if its title or official notice matches one of the four
areas in `sources.json` → `area_keywords` (droit des étrangers / CESEDA,
ressortissants étrangers, droit du travail, sécurité sociale). Individual
measures, drug lists, collective-agreement extensions etc. are excluded.

## AI summaries – one time
Add a repository secret `ANTHROPIC_API_KEY`. Each kept text is then summarised
in French and English: what changes, who it affects, when it applies, and how
it affects YFIP. Texts with no practical effect are dropped. Without the key,
the page shows the official notice instead. The page also lists exactly what
is watched ("Ce que nous suivons sur Légifrance").

## Running it now (no need to wait for Monday)
*Actions > Veille juridique > Run workflow*, then choose a **mode**:
- **weekly**: the normal update (last 8 days).
- **catch-up**: re-scan more days (default 30, or type a number in *days*).
  Use it after a failed week. Texts already on the page are not repeated.
- **2027**: rebuild `docs/2027.html`, *"Ce qui change en 2027"*: every Journal
  officiel text of the last 120 days (or *days*) mentioning 1 January 2027 /
  "pour 2027", in our areas, with AI summaries. Weekly runs keep adding new
  2027 texts to that page, including décrets published after 31 December.

The page updates on Netlify a minute or two after the run finishes.

## Weekly email (optional, off until set up)
Add these repository secrets: `SMTP_HOST` (`smtp.zoho.eu`), `SMTP_PORT` (`465`),
`SMTP_USER` (the sending mailbox), `SMTP_PASSWORD` (an **app-specific password**
from Zoho Mail > Security, not the normal password) and `MAIL_TO`
(comma-separated). Optionally a variable `PAGE_URL` with the Netlify address.
The Monday run then emails the week's items; a manual run sends it only if
*send_email* is ticked.

## Changing what it watches
- **Topics/keywords:** edit `policy_digest/keywords.json`.
- **Sources:** edit `policy_digest/sources.json` (for Légifrance: which natures
  are always kept, which need a keyword match, and title words to exclude).
- **Something not showing?** Check the yellow "Sources non lues" box on the
  page, or the latest run in the Actions tab.

Public government news only. No client data is stored or processed here.
