# Degen Park Kombat — GitHub Pages & Telegram Mini App

Ready-to-deploy GitHub Pages package for **Degen Park Kombat** (9-fighter HTML5 arcade brawler with Tone.js procedural audio, JSZip `.zip` pack importing, Asset Forge PNG export, and native Telegram Mini App polish).

## Repository Layout

```text
degen-park-kombat/
├── index.html          # Telegram Mini App–ready game build
├── form.html           # (Drop in degen_kombat_form.html here when ready)
├── assets/
│   ├── README.md       # Exact expected PNG filenames per fighter
│   ├── <id>.png        # Optional hosted fighter portraits
│   └── <id>_sheet.png  # Optional hosted sprite sheets
├── bot/
│   ├── bot.py          # python-telegram-bot stub (/play, /submit, web_app_data)
│   └── requirements.txt
├── .gitignore
└── README.md
```

## What Changed in `index.html` (TMA Polish)

- Loaded `https://telegram.org/js/telegram-web-app.js` in `<head>`.
- Added `viewport-fit=cover`, safe-area inset padding (`env(safe-area-inset-*)`), `overscroll-behavior: none`, and `--tg-viewport-stable-height` fallback to avoid WebView layout jumps.
- Added a safe `TMA` bridge (`window.Telegram?.WebApp`) that calls `ready()`, `expand()`, `disableVerticalSwipes()`, sets dark header/background colors (`#09090b`), and syncs the native `BackButton` for in-game/modal navigation.
- Wired subtle `HapticFeedback` hooks to fight start, touch controls, blocking, light/heavy hits, `FINISH HIM!`, `DEGENALITY!`, and K.O.
- Added a non-blocking `autoLoadHostedAssets()` loader that checks `assets/<id>.png` and `assets/<id>_sheet.png` on launch and silently falls back to the built-in vector rigs if files aren't hosted yet.
- Verified zero blocking `alert()`, `confirm()`, or `prompt()` calls.

## 1. Deploy to GitHub Pages

1. Create a new public repo under `RandomlyWrite` (e.g. `degen-park-kombat`).
2. Copy the contents of this package into the repo root and push to `main`:
   ```bash
   git init
   git add .
   git commit -m "Initial Telegram Mini App build"
   git branch -M main
   git remote add origin https://github.com/RandomlyWrite/degen-park-kombat.git
   git push -u origin main
   ```
3. In GitHub: **Settings → Pages → Build and deployment → Source: Deploy from a branch → `main` / `/ (root)` → Save**.
4. Wait ~1 minute for your HTTPS URL:
   `https://randomlywrite.github.io/degen-park-kombat/`

## 2. Populate `assets/` (Optional — Works Immediately Without It)

- See `assets/README.md` for all 9 exact fighter filenames (`brad`, `lazerpussy`, `loveme`, `cryptodiva`, `cscore`, `jhonny`, `martin`, `michelle`, `dicey`).
- Keep the 82 MB `Create 2D Character Assets for Degen Kombat.zip` **out of git** (it's already ignored in `.gitignore`). Players can still load it locally via **📦 LOAD .ZIP PACK** inside the game.

## 3. Add `degen_kombat_form.html`

- `degen_kombat_form.html` wasn't found in the `degen kombat` Drive folder during packaging. Drop your copy into the repo root as `form.html` and push — `bot/bot.py` already points `/submit` to `{APP_URL}form.html`.

## 4. Wire `@BotFather`

1. Message `@BotFather` → `/newbot` (or select your existing bot) and copy the `BOT_TOKEN`.
2. Configure the **Menu Button**:
   - `/mybots` → select bot → **Bot Settings → Menu Button → Configure menu button**
   - URL: `https://randomlywrite.github.io/degen-park-kombat/`
   - Title: `PLAY`
3. Optional short-link Mini App (`/newapp`):
   - `/newapp` → select bot → Title: `Degen Park Kombat`
   - Short name: `kombat` (gives `https://t.me/<your_bot>/kombat`)
   - Web App URL: `https://randomlywrite.github.io/degen-park-kombat/`

## 5. Run the Bot Stub (Captures `web_app_data` Submissions)

```bash
cd bot
pip install -r requirements.txt
export BOT_TOKEN="your_botfather_token"
export APP_URL="https://randomlywrite.github.io/degen-park-kombat/"
python bot.py
```

- `/play` opens the game via an inline `WebAppInfo` button.
- `/submit` opens `form.html` via a **reply-keyboard** `WebAppInfo` button (Telegram requires a reply keyboard button for `Telegram.WebApp.sendData()` to deliver payloads to the bot).
- Submissions append to `bot/submissions.jsonl` with sender metadata and timestamp.
