# market-news

A small program that looks for news that can move the Nifty 50 or the gold price in India, and writes one file: `news.json`.
It runs by itself on GitHub every 15 minutes. It shows only its own short texts and the name of the source. No tips, no forecasts.

| I want to change | File |
|---|---|
| a rule, its words, its effect, a text | `rules.json` → `rules` |
| a limit (10%, ₹50 crore, 8 cards a day …) | `rules.json` → `limits`, or `min` of a rule |
| what is never shown | `rules.json` → `drop` |
| a source link | `sources.json` |
| how often Gemini is asked, model names, holidays | `settings.json` |
| a date | `events.json` |
| the instruction for Gemini | `prompts/` |

Edit the file on GitHub (pencil button) and save it. The next run uses it.

Start by hand: **Actions → news → Run workflow**. With the tick at "Only test keys and sources" nothing is published, and the log shows which keys work and how Gemini sorts 15 example headlines.

On a computer: `python3 run.py` (files in `out/`) · `python3 run.py --report` (shown and dropped news of the last days) · `python3 tests/test_all.py`.
