#!/usr/bin/env python3
"""
Grok 4.7 Tech News Agent
Pulls live tech/world headlines from free RSS feeds, then asks Grok 4.7
(via the OpenAI-compatible FreeModel API) to write a clean, mobile-friendly
HTML newsletter, saved as index.html.

Runs on GitHub Actions on a schedule (morning / afternoon / night IST).
"""

import os
import re
import sys
import html
import time
import datetime
from typing import List, Dict

import requests
import feedparser
from openai import OpenAI

# ====================== CONFIG ======================
BASE_URL = "https://freemodel.in/v1"
MODEL = "grok-4.7"
OUTPUT_FILE = "index.html"

# Free RSS feeds — tech + AI + world tech news
RSS_FEEDS = [
    ("TechCrunch", "https://techcrunch.com/feed/"),
    ("The Verge", "https://www.theverge.com/rss/index.xml"),
    ("Ars Technica", "https://feeds.arstechnica.com/arstechnica/index"),
    ("Wired", "https://www.wired.com/feed/rss"),
    ("Engadget", "https://www.engadget.com/rss.xml"),
    ("VentureBeat", "https://venturebeat.com/feed/"),
    ("MIT Technology Review", "https://www.technologyreview.com/feed/"),
    ("The Register", "https://www.theregister.com/headlines.atom"),
    ("BBC Technology", "https://feeds.bbci.co.uk/news/technology/rss.xml"),
    ("NYT Technology", "https://rss.nytimes.com/services/xml/rss/nyt/Technology.xml"),
    ("Hacker News", "https://hnrss.org/frontpage"),
    ("Techmeme", "https://www.techmeme.com/feed.xml"),
    ("The Verge AI", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml"),
]

MAX_PER_FEED = 5          # cap stories taken from any single feed
MAX_TOTAL_ITEMS = 45      # total headlines passed to Grok
SUMMARY_MAX_CHARS = 240

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
USER_AGENT = (
    "Mozilla/5.0 (compatible; GrokNewsAgent/1.0; +https://github.com/may1102-1909/grok-news-agent)"
)

EDITION_META = {
    "morning": ("Morning Brief", "Overnight global tech & world news"),
    "afternoon": ("Afternoon Pulse", "Breaking updates & trending stories"),
    "night": ("Night Wrap-Up", "Top stories of the day & what to watch next"),
}
# ====================================================


def get_edition() -> str:
    """Use EDITION env var if provided (manual run), else infer from IST time."""
    edition = (os.getenv("EDITION") or "").strip().lower()
    if edition in EDITION_META:
        return edition
    now_ist = datetime.datetime.now(datetime.timezone.utc).astimezone(IST)
    if now_ist.hour < 12:
        return "morning"
    if now_ist.hour < 18:
        return "afternoon"
    return "night"


def strip_html(text: str) -> str:
    """Remove HTML tags/entities and collapse whitespace."""
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def entry_timestamp(entry) -> datetime.datetime | None:
    """Best-effort published timestamp as an aware UTC datetime."""
    for key in ("published_parsed", "updated_parsed", "created_parsed"):
        value = entry.get(key)
        if value:
            try:
                return datetime.datetime(*value[:6], tzinfo=datetime.timezone.utc)
            except Exception:
                pass
    return None


def fetch_rss_headlines() -> List[Dict[str, str]]:
    """Fetch recent entries from all RSS feeds, dedupe, and sort newest first."""
    items: List[Dict] = []
    headers = {"User-Agent": USER_AGENT}

    for source, url in RSS_FEEDS:
        try:
            resp = requests.get(url, headers=headers, timeout=20)
            if resp.status_code == 429:
                time.sleep(2)
                resp = requests.get(url, headers=headers, timeout=20)
            resp.raise_for_status()
            feed = feedparser.parse(resp.content)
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
    deduped.sort(
        key=lambda it: it["published"] or datetime.datetime.min.replace(tzinfo=datetime.timezone.utc),
        reverse=True,
    )
    return deduped[:MAX_TOTAL_ITEMS]


def format_headlines_for_prompt(items: List[Dict]) -> str:
    """Render the RSS items into a compact numbered list for the model."""
    lines = []
    for i, item in enumerate(items, 1):
        when = ""
        if item["published"]:
            when = item["published"].astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")
        line = f"{i}. [{item['source']}] {item['title']}"
        if when:
            line += f" ({when})"
        if item["summary"]:
            line += f"\n   Summary: {item['summary']}"
        line += f"\n   Link: {item['link']}"
        lines.append(line)
    return "\n".join(lines)


def build_prompt(edition: str, items: List[Dict], now_ist: datetime.datetime) -> str:
    title, focus = EDITION_META[edition]
    headlines = format_headlines_for_prompt(items)
    date_str = now_ist.strftime("%A, %d %B %Y, %I:%M %p IST")

    return f"""You are a sharp, no-fluff tech & world news editor writing the {title} for {date_str}.
Edition focus: {focus}.

Below are the latest headlines pulled from live RSS feeds. Use ONLY these stories (you may use your own general knowledge to explain why a story matters, but do not invent facts, numbers, or links).

{headlines}

Write the newsletter body as clean, semantic HTML (NO markdown, NO ``` code fences, NO <html>/<head>/<body> wrapper — just the inner content).

Required structure:
<h2 class="section-title">Top Stories</h2>
<article class="story">
  <h3 class="headline">Headline text</h3>
  <p class="summary">2-line summary of what happened.</p>
  <p class="why"><strong>Why it matters:</strong> one concise line.</p>
  <a class="source" href="EXACT_LINK_FROM_LIST" target="_blank" rel="noopener">Source name →</a>
</article>
... (6 to 8 top stories, most important first)

<h2 class="section-title">Quick Hits</h2>
<ul class="quick-hits">
  <li><a href="EXACT_LINK_FROM_LIST" target="_blank" rel="noopener">Short headline</a> — one-line takeaway. <span class="src">(Source)</span></li>
  ... (4 to 6 items)
</ul>

<h2 class="section-title">What to Watch</h2>
<p class="watch">1–2 sentences on themes to watch next across tech & AI.</p>

Strict rules:
- Prioritize major tech, AI, startups, chips, policy, product launches, and global tech business news.
- Skip generic hype, clickbait, rumor-only gossip, and duplicate stories.
- Every link must be copied exactly from the provided list. Never invent a URL.
- Keep copy concise, factual, scannable, mobile-first. No emojis.
- Output ONLY the HTML body. Nothing else."""


def call_grok(prompt: str) -> str:
    """Call Grok 4.7 through the FreeModel OpenAI-compatible endpoint."""
    api_key = os.getenv("FREEMODEL_API_KEY")
    if not api_key:
        raise RuntimeError("FREEMODEL_API_KEY environment variable is not set")

    client = OpenAI(api_key=api_key, base_url=BASE_URL)
    response = client.chat.completions.create(
        model=MODEL,
        messages=[{"role": "user", "content": prompt}],
    )
    content = (response.choices[0].message.content or "").strip()
    if not content:
        raise RuntimeError("Grok returned an empty response")
    return content


def clean_html_output(text: str) -> str:
    """Strip markdown code fences / stray preamble around HTML."""
    text = text.strip()
    fence = re.search(r"```(?:html)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fence:
        text = fence.group(1).strip()
    else:
        text = re.sub(r"^```(?:html)?\s*", "", text, flags=re.IGNORECASE)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def wrap_in_template(body_html: str, edition: str, now_ist: datetime.datetime) -> str:
    """Wrap the generated body HTML in a complete, mobile-friendly page."""
    title, focus = EDITION_META[edition]
    date_str = now_ist.strftime("%d %B %Y")
    generated_str = now_ist.strftime("%d %b %Y, %I:%M %p IST")

    template = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Grok 4.7 Tech Brief — {title}</title>
<meta name="description" content="Tech & world news {title} — curated from live RSS by Grok 4.7">
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, Helvetica, Arial, sans-serif;
    background: #0a0a0a; color: #e5e7eb; line-height: 1.6;
    padding: 16px; max-width: 820px; margin: 0 auto;
  }}
  .container {{ background: #111; border-radius: 18px; overflow: hidden; border: 1px solid #222; }}
  header {{
    background: linear-gradient(135deg, #141414, #1c1c1c);
    padding: 26px 24px 22px; border-bottom: 1px solid #222;
    display: flex; justify-content: space-between; align-items: flex-start; gap: 12px;
  }}
  .brand {{ display: flex; align-items: center; gap: 10px; margin-bottom: 8px; }}
  .dot {{ width: 10px; height: 10px; border-radius: 50%; background: #00ff9d; box-shadow: 0 0 10px #00ff9d; }}
  .brand-name {{ font-weight: 800; letter-spacing: 1.5px; font-size: 14px; color: #fff; }}
  h1 {{ font-size: 26px; line-height: 1.2; letter-spacing: -0.02em; color: #f8fafc; }}
  .subtitle {{ color: #94a3b8; font-size: 14px; margin-top: 4px; }}
  .badge {{
    background: #052e22; color: #00ff9d; border: 1px solid #0b4d3a;
    font-size: 11px; font-weight: 700; letter-spacing: 1px;
    padding: 5px 12px; border-radius: 999px; white-space: nowrap; text-transform: uppercase;
  }}
  main {{ padding: 24px; }}
  .timestamp {{ color: #64748b; font-size: 12.5px; margin-bottom: 8px; }}
  .section-title {{
    font-size: 13px; text-transform: uppercase; letter-spacing: 1.6px;
    color: #00ff9d; margin: 28px 0 14px; padding-bottom: 8px; border-bottom: 1px solid #1f2937;
  }}
  .section-title:first-of-type {{ margin-top: 8px; }}
  .story {{ background: #161616; border: 1px solid #1f1f1f; border-radius: 14px; padding: 18px; margin-bottom: 14px; }}
  .headline {{ font-size: 19px; line-height: 1.3; color: #f1f5f9; margin-bottom: 8px; letter-spacing: -0.01em; }}
  .summary {{ color: #cbd5e1; font-size: 14.5px; margin-bottom: 10px; }}
  .why {{
    background: #101a16; border-left: 3px solid #00ff9d; border-radius: 6px;
    padding: 9px 12px; font-size: 13.5px; color: #a7f3d0; margin-bottom: 10px;
  }}
  .why strong {{ color: #00ff9d; }}
  a {{ color: #60a5fa; text-decoration: none; }}
  a:hover {{ text-decoration: underline; }}
  .source {{ font-size: 13.5px; font-weight: 600; }}
  .quick-hits {{ list-style: none; display: grid; gap: 10px; }}
  .quick-hits li {{
    background: #161616; border: 1px solid #1f1f1f; border-radius: 10px;
    padding: 12px 14px; font-size: 14px; color: #cbd5e1;
  }}
  .quick-hits a {{ font-weight: 600; }}
  .src {{ color: #64748b; font-size: 12.5px; }}
  .watch {{ background: #161616; border: 1px solid #1f1f1f; border-radius: 12px; padding: 16px; font-size: 14.5px; color: #cbd5e1; }}
  footer {{ padding: 18px 24px; text-align: center; font-size: 12px; color: #64748b; border-top: 1px solid #1f1f1f; }}
  @media (max-width: 560px) {{
    body {{ padding: 10px; }}
    header {{ padding: 20px 18px; }}
    h1 {{ font-size: 22px; }}
    main {{ padding: 18px; }}
    .headline {{ font-size: 17.5px; }}
  }}
</style>
</head>
<body>
<div class="container">
  <header>
    <div>
      <div class="brand"><span class="dot"></span><span class="brand-name">GROK 4.7 TECH BRIEF</span></div>
      <h1>{title}</h1>
      <div class="subtitle">{focus} • {date_str}</div>
    </div>
    <span class="badge">{edition}</span>
  </header>
  <main>
    <div class="timestamp">Generated {generated_str} from live RSS feeds, curated by Grok 4.7</div>
    {body_html}
  </main>
  <footer>Updates daily at 8:00 AM, 2:00 PM &amp; 9:00 PM IST • Bookmark this page</footer>
</div>
</body>
</html>
"""
    return template


def write_newsletter(html_content: str) -> None:
    with open(OUTPUT_FILE, "w", encoding="utf-8") as fh:
        fh.write(html_content)
    print(f"[ok] Wrote {OUTPUT_FILE} ({len(html_content):,} chars)")


def main() -> int:
    edition = get_edition()
    now_ist = datetime.datetime.now(datetime.timezone.utc).astimezone(IST)
    title, _ = EDITION_META[edition]

    print(f"[start] Grok 4.7 Tech News Agent — {title} ({now_ist:%Y-%m-%d %H:%M IST})")

    items = fetch_rss_headlines()
    if not items:
        print("[error] No headlines fetched from any RSS feed", file=sys.stderr)
        return 1
    print(f"[rss] {len(items)} unique headlines collected")

    prompt = build_prompt(edition, items, now_ist)
    print(f"[grok] Calling {MODEL} via {BASE_URL} ...")
    raw_html = clean_html_output(call_grok(prompt))

    # If the model returned a complete document, keep it; otherwise wrap in our template.
    if re.match(r"^\s*(<!doctype\s+html|<html\b)", raw_html, flags=re.IGNORECASE):
        final_html = raw_html
    else:
        final_html = wrap_in_template(raw_html, edition, now_ist)

    write_newsletter(final_html)
    print("[done] Newsletter generated successfully")
    return 0


if __name__ == "__main__":
    sys.exit(main())
