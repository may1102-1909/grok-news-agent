#!/usr/bin/env python3
"""
Grok 4.7 Tech News Agent
Daily newsletter runner for tech & AI news from X and web.
Runs on GitHub Actions + xAI Grok 4.7.
"""

import os
import json
import time
import datetime
from pathlib import Path
from typing import List, Dict, Any

import requests
from xai_sdk import Client
from xai_sdk.chat import user
from xai_sdk.tools import x_search, web_search

# ====================== CONFIG ======================
EDITION = os.getenv("EDITION", "night")          # morning / afternoon / night
XAI_API_KEY = os.getenv("XAI_API_KEY")
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN")

REPO = "may1102-1909/grok-news-agent"
BRANCH = "main"

# Topics — change these for different focus
TOPICS = ["tech", "AI", "artificial intelligence", "Grok", "xAI", "Elon Musk", "startup", "crypto", "semiconductor", "robotics", "space", "breakthrough", "Apple", "Google", "Meta", "Microsoft", "OpenAI"]

# Edition times (IST) + corresponding UTC cron
EDITION_TIMES = {
    "morning": "08:00",
    "afternoon": "14:00",
    "night": "21:00"
}
# ====================================================

def get_xai_client() -> Client:
    if not XAI_API_KEY:
        raise ValueError("XAI_API_KEY environment variable not set")
    return Client(api_key=XAI_API_KEY)


def run_grok_tool_call(client: Client, tool_name: str, params: Dict[str, Any]):
    """Helper to call any xAI tool (x_search or web_search)"""
    tool_map = {
        "x_search": x_search,
        "web_search": web_search
    }
    tool = tool_map.get(tool_name)
    if not tool:
        raise ValueError(f"Unknown tool: {tool_name}")
    return client.chat.create(
        model="grok-4.7",
        tools=[tool(**params)],
        max_turns=3,
        include=["verbose_streaming"]
    )


def extract_headlines_and_summaries(response_text: str) -> List[Dict[str, str]]:
    """Simple but effective parser for the clean output format we expect."""
    lines = response_text.strip().split("\n")
    stories = []
    current = {"headline": "", "summary": "", "why": "", "link": ""}

    for line in lines:
        line = line.strip()
        if not line:
            continue
        if line.startswith("**") and line.endswith("**"):
            if current["headline"]:
                stories.append(current)
            current["headline"] = line[2:-2].strip()
            current["summary"] = ""
            current["why"] = ""
            current["link"] = ""
        elif line.startswith("• Summary:"):
            current["summary"] = line[10:].strip()
        elif line.startswith("• Why it matters:"):
            current["why"] = line[17:].strip()
        elif line.startswith("• Source:"):
            current["link"] = line[9:].strip()
        elif line.startswith("• Link:"):
            current["link"] = line[7:].strip()

    if current["headline"]:
        stories.append(current)
    return stories


def fetch_tech_news() -> List[Dict[str, str]]:
    """Main function that calls Grok 4.7 with tools to gather tech news."""
    client = get_xai_client()

    # Smart queries for different times of day
    if "morning" in EDITION.lower():
        query = " ".join(TOPICS) + " overnight news OR breaking OR announced"
    elif "afternoon" in EDITION.lower():
        query = " ".join(TOPICS) + " today OR breaking OR update OR launch"
    else:
        query = " ".join(TOPICS) + " recap OR roundup OR latest OR deep dive"

    # X Search (real-time buzz on Twitter/X)
    x_params = {
        "allowed_x_handles": ["elonmusk", "xai", "grok", "samaltman", "karpathy", "ylecun", "OpenAI", "AnthropicAI", "MetaAI", "GoogleDeepMind"],
        "from_date": (datetime.datetime.now() - datetime.timedelta(hours=12)).strftime("%Y-%m-%d"),
        "enable_image_understanding": True,
        "enable_video_understanding": True,
    }

    # Web Search
    web_params = {
        "allowed_domains": ["techcrunch.com", "theverge.com", "wired.com", "venturebeat.com", "engadget.com", "arstechnica.com", "theinformation.com", "reuters.com", "bloomberg.com"],
        "excluded_domains": ["facebook.com", "twitter.com", "x.com"],
    }

    print(f"[{EDITION.upper()}] Calling Grok 4.7 for tech news...")

    try:
        # First call x_search for X buzz
        x_resp = run_grok_tool_call(client, "x_search", x_params)
        x_text = x_resp.chat[0].content if hasattr(x_resp, "chat") else x_resp.content

        # Then web_search for news sites
        web_resp = run_grok_tool_call(client, "web_search", web_params)
        web_text = web_resp.chat[0].content if hasattr(web_resp, "chat") else web_resp.content

        # Combine and let Grok do final curation + formatting
        full_input = f"""
        You are a sharp, no-fluff tech & AI news editor.

        Recent X buzz:
        {x_text}

        Fresh web news:
        {web_text}

        Produce a clean, scannable mobile-friendly newsletter with exactly these sections:

        # {EDITION.upper()} TECH BRIEF — {datetime.datetime.now().strftime("%B %d, %Y")}

        ## Top Headlines

        **Headline 1**
        • Summary: 2-line summary
        • Why it matters: 1 line
        • Source: [link]

        **Headline 2**
        • Summary: ...
        • Why it matters: ...
        • Source: ...

        ## Trending on X

        • Thread 1: [short description] — @handle
        • Thread 2: ...

        ## Must-Read Links
        1. [Link] - Source

        Keep it concise, no fluff, emoji-free, mobile-first.
        """

        final_prompt = full_input

        final_resp = client.chat.create(
            model="grok-4.7",
            input=final_prompt,
            max_turns=2
        )

        # Extract the HTML part
        html = final_resp.chat[0].content if hasattr(final_resp, "chat") else final_resp.content

        # Clean it
        html = html.replace("```html", "").replace("```", "").strip()

        return html

    except Exception as e:
        print(f"Error in fetch_tech_news: {e}")
        return f"<p>Error generating newsletter. Please try again later.</p>"


def save_newsletter(html_content: str) -> str:
    """Save the generated HTML to index.html in the repo."""
    output_path = Path("index.html")

    # Backup old file
    if output_path.exists():
        output_path.rename(f"index.html.bak-{datetime.datetime.now():%Y%m%d-%H%M%S}")

    with open(output_path, "w", encoding="utf-8") as f:
        f.write(html_content)

    print(f"✅ Saved newsletter to {output_path}")
    return str(output_path)


def commit_to_github(html_path: str):
    """Commit the new index.html using GitHub CLI."""
    if not GITHUB_TOKEN:
        print("⚠️  GITHUB_TOKEN not set — skipping commit")
        return

    os.system(f'gh auth login --with-token <<< "{GITHUB_TOKEN}"')
    os.system(f'gh repo set-default {REPO}')
    os.system(f'gh extension install --force gh-pages')

    # Add and commit
    os.system(f'git add {html_path}')
    commit_msg = f"chore: auto-generate {EDITION} tech brief"
    os.system(f'git commit -m "{commit_msg}" --allow-empty')

    # Push
    os.system(f'git push origin {BRANCH}')


def main():
    print(f"🚀 Grok 4.7 Tech News Agent — {EDITION.upper()} edition starting...")

    html = fetch_tech_news()
    if "Error" in html:
        print(html)
        return

    output_file = save_newsletter(html)
    commit_to_github(output_file)

    print(f"✅ {EDITION.upper()} edition completed and pushed!")


if __name__ == "__main__":
    main()
