"""
Emails the latest week of the legal & policy watch to the YFIP team.

Runs after collect.py in the weekly workflow. Does nothing (and doesn't fail)
until these GitHub secrets are set:
  SMTP_HOST      e.g. smtp.zoho.eu
  SMTP_PORT      465 (SSL, default) or 587 (STARTTLS)
  SMTP_USER      the mailbox that sends, e.g. support@yourfriendinparis.com
  SMTP_PASSWORD  an app-specific password for that mailbox (not the normal one)
  MAIL_TO        comma-separated recipients
Optional: MAIL_FROM (defaults to SMTP_USER), PAGE_URL (link to the web page).

Only public government news goes in the email. No client data is involved.
"""
import html
import json
import os
import smtplib
import ssl
import sys
from email.message import EmailMessage

HERE = os.path.dirname(os.path.abspath(__file__))


def env(name, default=""):
    return os.environ.get(name, default).strip()


def gist(item):
    d = (item.get("details") or {}).get("fr") or {}
    return d.get("gist") or item.get("summary") or ""


def build(week, page_url):
    items = week.get("items", [])
    subject = f"Veille juridique YFIP – semaine du {week['start']} au {week['end']} ({len(items)} élément{'s' if len(items) != 1 else ''})"
    rows_txt, rows_html = [], []
    for it in items:
        rows_txt.append(f"- {it['title']}\n  {gist(it)}\n  {it['link']}")
        rows_html.append(
            f'<li style="margin-bottom:12px"><a href="{html.escape(it["link"])}" style="color:#1f3a5f;font-weight:600">'
            f'{html.escape(it["title"])}</a><br><span style="color:#374151">{html.escape(gist(it))}</span>'
            f'<br><span style="color:#6b7280;font-size:12px">{html.escape(it.get("source", ""))}'
            f'{" · " + html.escape(it["date"]) if it.get("date") else ""}</span></li>')
    if not items:
        rows_txt.append("Aucune nouveauté pertinente cette semaine.")
        rows_html.append("<li>Aucune nouveauté pertinente cette semaine.</li>")
    problems = week.get("problems") or []
    link_txt = f"\n\nPage complète (FR/EN) : {page_url}\nCe qui change en 2027 : {page_url.rstrip('/')}/2027.html" if page_url else ""
    text = "\n\n".join(rows_txt) + (f"\n\nSources non lues : {'; '.join(problems)}" if problems else "") + link_txt
    links_html = (f'<p><a href="{html.escape(page_url)}">Page complète (FR/EN)</a> · '
                  f'<a href="{html.escape(page_url.rstrip("/"))}/2027.html">Ce qui change en 2027</a></p>') if page_url else ""
    body_html = (f'<div style="font-family:Arial,sans-serif;max-width:640px">'
                 f'<h2 style="color:#1f3a5f">Veille juridique – {html.escape(week["start"])} au {html.escape(week["end"])}</h2>'
                 f'<ul style="padding-left:18px">{"".join(rows_html)}</ul>'
                 + (f'<p style="color:#92400e">Sources non lues : {html.escape("; ".join(problems))}</p>' if problems else "")
                 + links_html
                 + '<p style="color:#6b7280;font-size:12px">Généré automatiquement. Vérifiez toujours le texte officiel avant de conseiller un client.</p></div>')
    return subject, text, body_html


def main():
    host, user, password, to = env("SMTP_HOST"), env("SMTP_USER"), env("SMTP_PASSWORD"), env("MAIL_TO")
    if not (host and user and password and to):
        print("Email not sent: SMTP_HOST / SMTP_USER / SMTP_PASSWORD / MAIL_TO secrets not set.")
        return
    with open(os.path.join(HERE, "history.json"), encoding="utf-8") as f:
        weeks = json.load(f).get("weeks") or []
    if not weeks:
        print("Email not sent: no week in history.json yet.")
        return
    subject, text, body_html = build(weeks[0], env("PAGE_URL"))
    msg = EmailMessage()
    msg["Subject"], msg["From"] = subject, env("MAIL_FROM") or user
    msg["To"] = ", ".join(a.strip() for a in to.split(",") if a.strip())
    msg.set_content(text)
    msg.add_alternative(body_html, subtype="html")
    port = int(env("SMTP_PORT", "465") or 465)
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(), timeout=30) as s:
                s.login(user, password)
                s.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=30) as s:
                s.starttls(context=ssl.create_default_context())
                s.login(user, password)
                s.send_message(msg)
    except Exception as exc:
        print(f"Email failed: {exc}")
        sys.exit(1)
    print(f"Email sent to {msg['To']}: {subject}")


if __name__ == "__main__":
    main()
