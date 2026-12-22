# Grok 4.7 Tech News Agent — Execution Plan

## 1. Goal
Build a lightweight, zero-maintenance AI news agent powered by **Grok 4.7** that monitors real-time tech news on **X (Twitter)** and the web, filters out noise, and delivers a concise digest **3 times a day** (Morning, Afternoon, Night) directly to your phone.

---

## 2. Architecture Overview
Instead of paying for a server to sit idle 24/7, the agent uses a **serverless scheduled workflow**:

1. **Scheduler & Runner (GitHub Actions — Free):**
   Wakes up a temporary Linux container 3 times a day on a strict cron schedule, runs your Python script, and shuts down immediately after.
2. **Intelligence & Live Search (Grok 4.7 API):**
   Uses Grok 4.7 with server-side **`x_search()`** and **`web_search()`** enabled so it reads live posts directly from X and news sites without needing a custom scraper.
3. **Deduplication (State File / Optional):**
   Saves a small `last_digest.json` (or commits it back to the repo) so the Afternoon and Night runs do not repeat stories already sent in the Morning.
4. **Delivery Channel (Telegram Bot or Discord Webhook — Free):**
   Sends the final formatted summary straight to your phone as a push notification.

---

## 3. Daily Schedule (IST — UTC+5:30)
| Digest | Time (IST) | Cron (UTC for GitHub Actions) | Focus Window |
| :--- | :--- | :--- | :--- |
| **Morning Brief** | 8:00 AM | `30 2 * * *` | Overnight global / US tech news & launches |
| **Afternoon Pulse** | 2:00 PM | `30 8 * * *` | India/Asia tech, breaking updates, trending X threads |
| **Night Wrap-Up** | 9:00 PM | `30 15 * * *` | Major releases, deep-dives, & developer drama |

---

## 4. What the Bot Must Follow (Agent Instructions)
Every time the script runs, it passes this exact playbook to Grok 4.7:

- **Role:** You are a sharp, no-fluff tech news analyst.
- **Sources:** Prioritize verified tech founders, engineers, AI labs, and major tech publications on X and the web from the **last 7–8 hours**.
- **Format:**
  1. **Top 5–7 Stories:** Short headline, 2-sentence summary of *what happened*, and 1 line on *why it matters*.
  2. **Trending on X:** 2–3 notable launches, open-source drops, or heated builder discussions happening right now.
  3. **Links:** Attach direct URLs to the original X post or article.
- **Strict Filters:**
  - Skip crypto shilling, generic AI hype, sponsored PR, and clickbait.
  - Do **not** repeat any story already listed in the previous digest from today.

---

## 5. How It Keeps Running Live (Step-by-Step)
1. **You push two files to a private GitHub repository:**
   - `news_agent.py` (the Python script calling Grok 4.7 and sending the message)
   - `.github/workflows/tech-news.yml` (the schedule file)
2. **You add your API keys to GitHub Secrets** (Settings → Secrets and variables → Actions):
   - `XAI_API_KEY`
   - `TELEGRAM_BOT_TOKEN` & `TELEGRAM_CHAT_ID` (or `DISCORD_WEBHOOK_URL`)
3. **GitHub runs it automatically:** You do not need your laptop on, and you do not need Render running 24/7. GitHub's servers automatically spin up at 8:00 AM, 2:00 PM, and 9:00 PM IST, execute the script in ~20 seconds, send you the news, and shut down.

---

## 6. How You Receive the News (Choose One)

### Option A: Telegram Bot (Recommended for Mobile)
1. Open Telegram, search for **`@BotFather`**, send `/newbot`, and copy the **Bot Token**.
2. Send a message to your new bot, then check `https://api.telegram.org/bot<YOUR_TOKEN>/getUpdates` to grab your **Chat ID**.
3. Your script makes a simple HTTP POST request to Telegram's API, and your phone pings with the formatted digest at each scheduled time.

### Option B: Discord Webhook (Fastest Setup)
1. Create a private Discord server with one channel (`#tech-news`).
2. Go to **Channel Settings → Integrations → Webhooks → New Webhook** and copy the URL.
3. Your script POSTs the digest to that URL, and Discord notifies your phone immediately.

---

## 7. Implementation Checklist
- [ ] Get your xAI API key with access to `grok-4.7`.
- [ ] Create a Telegram Bot or Discord Webhook for delivery.
- [ ] Create a GitHub repo and add `news_agent.py` + `.github/workflows/tech-news.yml`.
- [ ] Add API keys to GitHub Repository Secrets.
- [ ] Click **Run workflow** manually once in the GitHub Actions tab to verify your first live digest arrives on your phone.