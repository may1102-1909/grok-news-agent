#!/usr/bin/env python3
"""
Gemini 3.8 Flash Tech News Agent
Fetches the latest headlines from free tech RSS feeds with feedparser, then
asks Gemini 3.8 Flash (via the official google-genai SDK) to select the top
stories and write a complete, minimalist HTML newsletter to index.html.

Runs on GitHub Actions three times a day (8:00 AM, 2:00 PM, 9:00 PM IST).
"""

import os
import re
import sys
import time
import html
import datetime
import urllib.request
import urllib.error
from pathlib import Path
from typing import List, Dict, Optional

import feedparser
from google import genai

MODEL = "gemini-3.8-flash"
OUTPUT_FILE = Path("index.html")

# Free RSS feeds — tech + AI + startup + world tech news
RSS_FEEDS = [
    ("TechCrunch", "https://techcrunch.com/feed/"),
    ("The Verge", "https://www.theverge.com/rss/index.xml"),
    ("Hacker News", "https://hnrss.org/frontpage"),
    ("Ars Technica", "https://feeds.arstechnica.com/arstechnica/index"),
    ("Engadget", "https://www.engadget.com/rss.xml"),
    ("Wired", "https://www.wired.com/feed/rss"),
    ("MIT Technology Review", "https://www.technologyreview.com/feed/"),
    ("BBC Technology", "https://feeds.bbci.co.uk/news/technology/rss.xml"),
    ("Techmeme", "https://www.techmeme.com/feed.xml"),
]

MAX_PER_FEED = 5           # cap stories taken from any single feed
MAX_TOTAL_ITEMS = 45       # total headlines passed to Gemini
SUMMARY_MAX_CHARS = 220

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
USER_AGENT = (
    "Mozilla/5.0 (compatible; GeminiNewsAgent/1.0; "
    "+https://github.com/may1102-1909/grok-news-agent)"
)

EDITION_META = {
    "morning": ("Morning Brief", "Overnight global tech, AI & startup news"),
    "afternoon": ("Afternoon Pulse", "Breaking tech, AI & startup updates"),
    "night": ("Night Wrap-Up", "Top tech, AI & startup stories of the day"),
}


def get_edition() -> str:
    """Use EDITION env var if valid (manual run), else infer from current IST time."""
    edition = (os.getenv("EDITION") or "").strip().lower()
    if edition in EDITION_META:
        return edition
    hour = datetime.datetime.now(datetime.timezone.utc).astimezone(IST).hour
    if hour < 12:
        return "morning"
    if hour < 18:
        return "afternoon"
    return "night"


def strip_html(text: str) -> str:
    """Remove HTML tags/entities and collapse whitespace."""
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def entry_timestamp(entry) -> Optional[datetime.datetime]:
    """Best-effort published timestamp as an aware UTC datetime."""
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        value = entry.get(key)
        if value:
            try:
                return datetime.datetime(*value[:6], tzinfo=datetime.timezone.utc)
            except Exception:
                pass
    return None


def download_feed(url: str) -> bytes:
    """Download a feed with a browser-like UA and a short 429 retry."""
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/rss+xml, application/atom+xml, application/xml, text/xml, */*",
    }
    for attempt in range(2):
        request = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.read()
        except urllib.error.HTTPError as exc:
            if exc.code == 429 and attempt == 0:
                time.sleep(2)
                continue
            raise
    raise RuntimeError(f"Failed to download {url}")


def fetch_rss_headlines() -> List[Dict]:
    """Fetch recent entries from all RSS feeds, dedupe, sort newest first."""
    items: List[Dict] = []

    for source, url in RSS_FEEDS:
        try:
            feed = feedparser.parse(download_feed(url))
        except Exception as exc:
            print(f"[warn] RSS fetch failed ({source}): {exc}")
            continue

        entries = feed.entries[:MAX_PER_FEED]
        print(f"[rss] {source}: {len(feed.entries)} entries, using {len(entries)}")
        for entry in entries:
            title = strip_html(entry.get("title", ""))
            link = (entry.get("link") or "").strip()
            if not title or not link:
                continue
            summary = strip_html(entry.get("summary", "") or entry.get("description", ""))
            if source == "Hacker News":
                summary = re.sub(r"(Article URL|Comments URL):\s*\S+", "", summary).strip()
            items.append(
                {
                    "source": source,
                    "title": title,
                    "link": link,
                    "summary": summary[:SUMMARY_MAX_CHARS],
                    "published": entry_timestamp(entry),
                }
            )

    # Dedupe by normalized title
    seen = set()
    deduped = []
    for item in items:
        key = re.sub(r"[^a-z0-9]+", "", item["title"].lower())
        if not key or key in seen:
            continue
        seen.add(key)
        deduped.append(item)

    # Newest first; items without dates go to the end
    epoch = datetime.datetime.min.replace(tzinfo=datetime.timezone.utc)
    deduped.sort(key=lambda item: item["published"] or epoch, reverse=True)
    return deduped[:MAX_TOTAL_ITEMS]


def format_headlines_for_prompt(items: List[Dict]) -> str:
    """Render RSS items as a numbered list the model can cite from."""
    lines = []
    for index, item in enumerate(items, 1):
        line = f"{index}. [{item['source']}] {item['title']}"
        if item["published"]:
            when = item["published"].astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")
            line += f" ({when})"
        if item["summary"]:
            line += f"\n   Summary: {item['summary']}"
        line += f"\n   Link: {item['link']}"
        lines.append(line)
    return "\n".join(lines)


def build_prompt(edition: str, items: List[Dict], now_ist: datetime.datetime) -> str:
    title, focus = EDITION_META[edition]
    date_str = now_ist.strftime("%A, %d %B %Y, %I:%M %p IST")
    headlines = format_headlines_for_prompt(items)

    return f"""You are a sharp, no-fluff tech news editor writing the "{title}" edition on {date_str}.
Focus: {focus}.

Below are the latest headlines fetched from live RSS feeds, sorted newest first. Use ONLY these items as your source material. Do not invent stories, facts, numbers, or URLs. Every link in your HTML must be copied exactly from the "Link:" lines below.

{headlines}

Tasks:
1. Pick the 6 to 8 most important stories for "Top Stories" (prioritize tech, AI, startups, chips, product launches, and policy news from the last 8 hours where available).
2. Pick 4 to 6 more items for "Quick Hits".
3. Write ONE complete, self-contained, minimalist HTML page:
   - Start with <!DOCTYPE html> and include <html lang="en">, <head>, <meta charset>, viewport meta, <title>, inline <style> (no external fonts, CSS, or scripts), and <body>.
   - Design: clean, minimalist, mobile-first, light background, generous whitespace, readable typography, subtle dividers.
   - Header: "{title}", today's date ({now_ist.strftime('%d %B %Y')}), and one-line tagline.
   - Section "Top Stories": for each story include a bold headline, a 2-line summary of what happened, a short "Why it matters" line, and a source link using the exact URL from the list with the source name as link text.
   - Section "Quick Hits": short bulleted items, each linking to the exact URL from the list with a one-line takeaway and source name.
   - Section "What to Watch": 1 to 2 sentences on themes to watch, grounded only in the provided items.
   - Footer: "Auto-generated by Gemini 3.8 Flash • Updates daily at 8:00 AM, 2:00 PM & 9:00 PM IST".

Strict rules:
- Skip rumors, clickbait, sponsored content, and duplicate stories.
- Concise, factual, scannable copy. No emojis.
- Output ONLY the raw HTML document. No markdown code fences, no commentary before or after.
"""


def strip_code_fences(text: str) -> str:
    """Remove ```html / ``` markdown fences if the model added them."""
    text = text.strip()
    fenced = re.search(r"```(?:html)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        return fenced.group(1).strip()
    text = re.sub(r"^```(?:html)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def ensure_complete_page(content: str, edition: str, now_ist: datetime.datetime) -> str:
    """Guarantee the output is a full HTML document (wrap a bare fragment if needed)."""
    if re.match(r"^\s*(<!doctype\s+html|<html\b)", content, flags=re.IGNORECASE):
        return content

    title, _ = EDITION_META[edition]
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title} — Tech & AI News</title>
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Arial, sans-serif;
         background: #ffffff; color: #111827; line-height: 1.6; margin: 0; padding: 20px; }}
  main {{ max-width: 720px; margin: 0 auto; }}
  h1 {{ font-size: 26px; margin: 0 0 4px; letter-spacing: -0.02em; }}
  .meta {{ color: #6b7280; font-size: 13px; margin-bottom: 24px; }}
  h2 {{ font-size: 15px; text-transform: uppercase; letter-spacing: 1.2px; color: #6b7280;
        margin: 28px 0 12px; border-bottom: 1px solid #e5e7eb; padding-bottom: 6px; }}
  article, li {{ margin-bottom: 14px; }}
  h3 {{ font-size: 18px; margin: 0 0 4px; }}
  a {{ color: #2563eb; }}
  footer {{ margin-top: 32px; padding-top: 14px; border-top: 1px solid #e5e7eb;
            color: #6b7280; font-size: 12px; }}
</style>
</head>
<body>
<main>
<h1>{title}</h1>
<div class="meta">{now_ist.strftime('%A, %d %B %Y, %I:%M %p IST')} • Latest in tech, AI &amp; startups</div>
{content}
<footer>Auto-generated by Gemini 3.8 Flash • Updates daily at 8:00 AM, 2:00 PM &amp; 9:00 PM IST</footer>
</main>
</body>
</html>
"""


def main() -> int:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        print("[error] GEMINI_API_KEY environment variable is not set", file=sys.stderr)
        return 1

    edition = get_edition()
    now_ist = datetime.datetime.now(datetime.timezone.utc).astimezone(IST)
    title, _ = EDITION_META[edition]
    print(f"[start] {title} — {now_ist:%Y-%m-%d %H:%M IST}")

    items = fetch_rss_headlines()
    if not items:
        print("[error] No headlines fetched from any RSS feed", file=sys.stderr)
        return 1
    print(f"[rss] {len(items)} unique headlines collected")

    client = genai.Client(api_key=api_key)
    prompt = build_prompt(edition, items, now_ist)

    print(f"[gemini] Calling {MODEL} (RSS headlines in prompt, no search tool) ...")
    interaction = client.interactions.create(
        model=MODEL,
        input=prompt,
    )

    raw_text = (interaction.output_text or "").strip()
    if not raw_text:
        print("[error] Model returned an empty response", file=sys.stderr)
        return 1

    page_html = ensure_complete_page(strip_code_fences(raw_text), edition, now_ist)
    OUTPUT_FILE.write_text(page_html, encoding="utf-8")
    print(f"[ok] Wrote {OUTPUT_FILE} ({len(page_html):,} chars)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
