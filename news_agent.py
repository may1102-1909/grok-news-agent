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
import random
import asyncio
import datetime
import urllib.request
import urllib.error
from pathlib import Path
from typing import List, Dict, Optional

import feedparser
from google import genai

MODELS = ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-3.8-flash"]
OUTPUT_FILE = Path("index.html")

# Free RSS feeds — AI, agents, ML & open-source news
RSS_FEEDS = [
    (
        "Google News AI",
        "https://news.google.com/rss/search?q=AI+agents+OR+LLM+OR+OpenAI+OR+Nvidia+OR+open+source+AI+when:1d&hl=en-US&gl=US&ceid=US:en",
    ),
    ("Hugging Face Blog", "https://huggingface.co/blog/feed.xml"),
    ("TechCrunch AI", "https://techcrunch.com/category/artificial-intelligence/feed/"),
    ("The Verge AI", "https://www.theverge.com/rss/ai-artificial-intelligence/index.xml"),
    ("Hacker News AI", "https://hnrss.org/newest?q=AI+OR+LLM+OR+agent&points=100"),
    ("Ars Technica", "https://feeds.arstechnica.com/arstechnica/technology-lab"),
    ("Latent Space", "https://www.latent.space/feed"),
    ("Simon Willison", "https://simonwillison.net/atom/everything/"),
]

MAX_PER_FEED = 5           # cap stories taken from any single feed
MAX_TOTAL_ITEMS = 40       # total headlines passed to Gemini (8 feeds x 5)
SUMMARY_MAX_CHARS = 160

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

# X scraping (twscrape) — all 68 AI creators batched safely into 7 queries
X_DB_FILE = "accounts.db"
X_SEARCH_LIMIT = 15
X_MAX_TWEET_CHARS = 220
X_QUERIES = [
    # Batch 1 (Agent Builders)
    "from:steipete OR from:thsottiaux OR from:AlexFinn OR from:nateherk OR from:Teknium OR from:mckaywrigley OR from:mntruell OR from:leerob OR from:ericzakariasson OR from:rileybrown",
    # Batch 2 (Coding & Frameworks)
    "from:corbin_braun OR from:trq212 OR from:jerryjliu0 OR from:_philschmid OR from:jxnlco OR from:HamelHusain OR from:svpino OR from:ammaar OR from:levelsio OR from:marclou",
    # Batch 3 (Agents & Educators)
    "from:hwchase17 OR from:bcherny OR from:simonw OR from:mattshumer_ OR from:karpathy OR from:AndrewYNg OR from:emollick OR from:swyx OR from:rowancheung OR from:_akhaliq",
    # Batch 4 (Lab Leaders)
    "from:sama OR from:gdb OR from:DarioAmodei OR from:demishassabis OR from:ylecun OR from:drfeifei OR from:fchollet OR from:drjimfan OR from:polynoamial OR from:JeffDean",
    # Batch 5 (ML & Open Source)
    "from:rasbt OR from:natolambert OR from:chipro OR from:OfficialLoganK OR from:alexalbert__ OR from:ClementDelangue OR from:Thom_Wolf OR from:osanseviero OR from:arthurmensch OR from:hardmaru",
    # Batch 6 (Daily Curators & Analysts)
    "from:minchoi OR from:kimmonismus OR from:heyBarsee OR from:heykahn OR from:alliekmiller OR from:gregisenberg OR from:LinusEkenstam OR from:nickfloats OR from:fofrAI OR from:dwarkesh_sp",
    # Batch 7 (India & Global Founders)
    "from:AravSrinivas OR from:bindureddy OR from:waitin4agi_ OR from:rrishijain OR from:aaditsh OR from:DAIEvolutionHub OR from:thetanmay OR from:warikoo",
]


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


async def fetch_x_news() -> List[Dict]:
    """
    Scrape recent X posts with twscrape. Never raises: if X_COOKIES is missing,
    invalid, or X rate-limits/blocks a query, log and return whatever we have
    (possibly an empty list) so the RSS-only newsletter still gets generated.
    """
    cookies = (os.getenv("X_COOKIES") or "").strip()
    if not cookies:
        print("[x] X_COOKIES not set or empty — skipping X scraping")
        return []

    try:
        from twscrape import API, gather
    except Exception as exc:
        print(f"[warn] twscrape unavailable ({exc}) — skipping X scraping")
        return []

    try:
        from httpx import HTTPStatusError
    except Exception:
        HTTPStatusError = ()  # type: ignore[assignment,misc]

    try:
        try:
            api = API(X_DB_FILE, raise_when_no_account=True)
        except TypeError:
            api = API(X_DB_FILE)
        await api.pool.add_account_cookies("burner1", cookies)
    except Exception as exc:
        print(f"[warn] X account setup failed ({exc}) — falling back to RSS")
        return []

    posts: List[Dict] = []
    seen_ids = set()

    for index, query in enumerate(X_QUERIES):
        if index > 0:
            await asyncio.sleep(random.uniform(3, 8))
        try:
            tweets = await asyncio.wait_for(
                gather(api.search(query, limit=X_SEARCH_LIMIT)),
                timeout=20,
            )
        except asyncio.TimeoutError:
            print("[warn] X search timed out waiting on queue — falling back to RSS")
            return posts
        except (HTTPStatusError, RuntimeError) as exc:
            print(f"[warn] X search unavailable ({type(exc).__name__}: {exc}) — falling back to RSS")
            return posts
        except Exception as exc:
            msg = str(exc).lower()
            if (
                "403" in msg
                or "no account available" in msg
                or "queue" in msg
                or "httpstatuserror" in type(exc).__name__.lower()
            ):
                print(f"[warn] X search blocked/unavailable ({type(exc).__name__}: {exc}) — falling back to RSS")
                return posts
            print(f"[warn] X search failed for query {query!r}: {exc}")
            continue

        print(f"[x] query {query!r}: {len(tweets)} tweets")
        for tweet in tweets:
            tweet_id = str(getattr(tweet, "id", "") or getattr(tweet, "id_str", ""))
            if not tweet_id or tweet_id in seen_ids:
                continue
            seen_ids.add(tweet_id)

            user = getattr(tweet, "user", None)
            handle = getattr(user, "username", "") or "unknown"
            name = getattr(user, "displayname", "") or handle
            text = strip_html(
                getattr(tweet, "rawContent", "") or getattr(tweet, "content", "")
            )
            url = getattr(tweet, "url", "") or f"https://x.com/{handle}/status/{tweet_id}"
            date = getattr(tweet, "date", None)
            when = (
                date.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")
                if isinstance(date, datetime.datetime)
                else ""
            )
            posts.append(
                {
                    "handle": handle,
                    "name": name,
                    "text": text[:X_MAX_TWEET_CHARS],
                    "url": url,
                    "when": when,
                    "likes": getattr(tweet, "likeCount", 0) or 0,
                    "retweets": getattr(tweet, "retweetCount", 0) or 0,
                }
            )

    print(f"[x] {len(posts)} unique tweets collected")
    return posts


def format_x_posts_for_prompt(posts: List[Dict]) -> str:
    """Render scraped X posts as @{username}: {text[:220]} + link."""
    lines = []
    for index, post in enumerate(posts, 1):
        snippet = post["text"][:X_MAX_TWEET_CHARS]
        line = f"{index}. @{post['handle']}: {snippet}"
        line += f"\n   Link: {post['url']}"
        lines.append(line)
    return "\n".join(lines)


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


def build_prompt(
    edition: str,
    items: List[Dict],
    now_ist: datetime.datetime,
    x_posts: Optional[List[Dict]] = None,
) -> str:
    title, focus = EDITION_META[edition]
    date_str = now_ist.strftime("%A, %d %B %Y, %I:%M %p IST")
    headlines = format_headlines_for_prompt(items)
    x_posts = x_posts or []

    if x_posts:
        x_section = (
            "LIVE POSTS ON X (from the 68 tracked AI creators via twscrape):\n"
            + format_x_posts_for_prompt(x_posts)
        )
        x_guidance = (
            '   - Section 3 "Voices on X (From Your 68 Creators)": pick the highest-signal posts '
            "from the X list above. For each item include the @handle, a concise takeaway, and a "
            "link using the exact Link: URL from the X list. Skip duplicates and low-signal posts.\n"
        )
    else:
        x_section = "LIVE POSTS ON X: none were collected for this run (X_COOKIES missing or X scraping unavailable)."
        x_guidance = (
            '   - Section 3 "Voices on X (From Your 68 Creators)": include this section heading with '
            'a single short note: "No X posts collected in this run (relying on RSS feeds)."\n'
        )

    return f"""You are a sharp, no-fluff AI news editor writing the "{title}" edition on {date_str}.
Focus: {focus}.

Below are the latest headlines fetched from AI/ML/open-source RSS feeds (sorted newest first) and live posts from X. Use ONLY these items as your source material. Do not invent stories, facts, numbers, or URLs. Every link in your HTML must be copied exactly from the "Link:" lines below.

RSS HEADLINES:
{headlines}

{x_section}

Tasks:
1. Select the most important AI, agent, and ML stories for "Top AI, Agent & ML Stories".
2. Select the best open-source, model, paper, repo, Hugging Face, and developer-tool updates for "Open-Source & Research Drops".
3. Curate the highest-signal creator posts for "Voices on X (From Your 68 Creators)".
4. Write ONE complete, self-contained, minimalist HTML page:
   - Start with <!DOCTYPE html> and include <html lang="en">, <head>, <meta charset>, viewport meta, <title>, inline <style> (no external fonts, CSS, or scripts), and <body>.
   - Design: clean, minimalist, mobile-first, light background, generous whitespace, readable typography, subtle dividers.
   - Header: "{title}", current IST timestamp ({date_str}), and a one-line tagline.
   - Include these exact sections in order:
     - Section 1 "Top AI, Agent & ML Stories": from the news articles + RSS. For each story include a bold headline, a 1-2 line summary, a short "Why it matters" line, and a source link using the exact URL from the list with the source name as link text.
     - Section 2 "Open-Source & Research Drops": models, papers, repos, Hugging Face, and tools from the RSS list. Short, scannable items with exact source links.
{x_guidance}   - Footer: "Auto-generated by Gemini 3.8 Flash • Updated {date_str}".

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

    try:
        x_posts = asyncio.run(fetch_x_news())
    except Exception as exc:
        print(f"[warn] X scraping failed ({exc}) — continuing with RSS only")
        x_posts = []
    print(f"[x] {len(x_posts)} X posts available for prompt")

    client = genai.Client(api_key=api_key)
    prompt = build_prompt(edition, items, now_ist, x_posts)

    raw_text = ""
    used_model = None
    last_error = None
    for index, model_name in enumerate(MODELS):
        print(
            f"[gemini] Calling {model_name} "
            f"(RSS headlines + {len(x_posts)} X posts in prompt, no search tool) ..."
        )
        try:
            interaction = client.interactions.create(
                model=model_name,
                input=prompt,
            )
            candidate = (interaction.output_text or "").strip()
            if not candidate:
                raise RuntimeError(f"{model_name} returned an empty response")
            raw_text = candidate
            used_model = model_name
            break
        except Exception as exc:
            last_error = exc
            err_type = type(exc).__name__
            if index < len(MODELS) - 1:
                next_model = MODELS[index + 1]
                print(
                    f"[warn] {model_name} failed ({err_type}: {exc}) — "
                    f"waiting 5s and trying {next_model} ..."
                )
                time.sleep(5)
            else:
                print(f"[error] {model_name} failed ({err_type}: {exc})")

    if not raw_text:
        print(f"[error] All Gemini models failed (last error: {last_error})", file=sys.stderr)
        return 1

    page_html = ensure_complete_page(strip_code_fences(raw_text), edition, now_ist)
    OUTPUT_FILE.write_text(page_html, encoding="utf-8")
    print(f"[ok] Wrote {OUTPUT_FILE} using {used_model} ({len(page_html):,} chars)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
