# Grok 4.7 News Newsletter Agent — Execution Plan

## 1. Goal

Build a lightweight, zero-maintenance AI news agent powered by **Grok 4.7** that monitors real-time news on **X (Twitter)** and the web, filters out noise, and publishes a clean, mobile-friendly **HTML newsletter page** 3 times a day (Morning, Afternoon, Night) that you can open anytime from a single bookmarked link.

## 2. Architecture Overview

Instead of paying for a server to sit idle 24/7 or cluttering chat apps, the agent uses a **serverless scheduled workflow + static hosting**:

1. **Scheduler & Runner (GitHub Actions — Free):**
   Wakes up a temporary Linux container 3 times a day on a cron schedule, runs your Python script, commits the updated HTML page, and shuts down immediately.

2. **Intelligence & Live Search (Grok 4.7 API):**
   Uses Grok 4.7 with server-side **`x_search()`** and **`web_search()`** enabled so it reads live posts directly from X and news sites without needing a custom scraper.

3. **Newsletter Output (`index.html`):**
   Generates a minimalist, responsive HTML briefing with crisp headlines, 2-line summaries, *why it matters*, source links, and a timestamp.

4. **Free Hosting (GitHub Pages or Vercel):**
   Every time the bot pushes a new `index.html` to the repo, the live site automatically updates within ~30 seconds. Bookmark the URL on your phone or pin it to your home screen like a mini news app.

## 3. Daily Schedule (IST — UTC+5:30)

| Edition | Time (IST) | Cron (UTC for GitHub Actions) | Focus Window |
| :--- | :--- | :--- | :--- |
| **Morning Brief** | 8:00 AM | `30 2 * * *` | Overnight global news & major announcements |
| **Afternoon Pulse** | 2:00 PM | `30 8 * * *` | Breaking updates, India/Asia news, trending X threads |
| **Night Wrap-Up** | 9:00 PM | `30 15 * * *` | Top stories of the day, deep-dives, & discussions |

## 4. What the Bot Must Follow (Agent Instructions)

Every time the script runs, it passes this playbook to Grok 4.7:

* **Role:** You are a sharp, no-fluff news editor writing a clean daily briefing.
* **Topics:** *(Customize this line anytime — e.g., Tech & AI, Crypto/Markets, Sports, Geopolitics, Startups, or a mix.)*
* **Sources:** Prioritize verified primary sources, builders, journalists, and major outlets on X and the web from the **last 7–8 hours**.
* **Output Format:**
  * Return **clean HTML only** (no markdown code fences like ```` ```html ````).
  * **Top 5–7 Headlines:** Bold headline, 2-line summary of *what happened*, 1 line on *why it matters*, and a direct source link.
  * **Trending on X:** 2–3 notable threads, launches, or discussions happening right now.
* **Strict Filters:**
  * Skip generic hype, spam, sponsored PR, and clickbait.
  * Keep copy concise and scannable for mobile reading.

## 5. How It Keeps Running Live (Step-by-Step)

1. **You push two files to a GitHub repository:**
   * `news_agent.py` — calls Grok 4.7 and writes the updated `index.html`.
   * `.github/workflows/news.yml` — runs the script on schedule and commits the new `index.html` back to the repo (`permissions: contents: write`).
2. **You add your API key to GitHub Secrets** (`Settings → Secrets and variables → Actions`):
   * `XAI_API_KEY`
3. **You enable free hosting (1-time setup):**
   * **Option A — GitHub Pages (public repo):** `Settings → Pages → Deploy from a branch → main / (root)`. Your live link will be `https://<username>.github.io/<repo-name>/`.
   * **Option B — Vercel (if you want a private repo):** Connect your GitHub repo to Vercel for free; it auto-redeploys `index.html` on every bot commit.
4. **Automatic updates forever:** You don't need your laptop on or a 24/7 Render server. GitHub's servers run the script in ~20 seconds at 8:00 AM, 2:00 PM, and 9:00 PM IST, update `index.html`, and publish it automatically.

## 6. Optional Enhancements (Add Later)

* **Archive Past Editions:** Save each run as `archive/YYYY-MM-DD-morning.html` so you can browse older briefings.
* **No Duplicate Stories:** Store the last run's headlines in a tiny JSON file and instruct Grok not to repeat them in the next edition.
* **WhatsApp Ping:** Optionally add a simple webhook call (e.g., CallMeBot or Twilio) to send a short WhatsApp message with *"Your Afternoon Brief is live: `<link>`"*.

## 7. Implementation Checklist

* [ ] Get your xAI API key with access to `grok-4.7`.
* [ ] Create a GitHub repo and add `news_agent.py` + `.github/workflows/news.yml`.
* [ ] Add `XAI_API_KEY` to GitHub Repository Secrets.
* [ ] Enable **GitHub Pages** (or connect to **Vercel**).
* [ ] Click **Run workflow** manually once in the **Actions** tab to generate your first live `index.html`.
* [ ] Bookmark the live newsletter URL on your phone (or add it to your home screen).