# Degen Park Kombat — `assets/` Guide

Drop transparent PNG fighter portraits and sprite sheets into this folder. On launch, `index.html` checks for each fighter's hosted files automatically and **silently falls back** to the built-in vector stand-in rig if a file isn't present yet (zero errors, zero broken image icons).

## Expected Hosted Filenames (All 9 Fighters in `ROSTER`)

Each fighter ID comes straight from the `ROSTER` array in `index.html`:

| Fighter | ID | Portrait | Sprite Sheet | Special Move |
| :--- | :--- | :--- | :--- | :--- |
| **BRAD** | `brad` | `assets/brad.png` | `assets/brad_sheet.png` | Double Bird Rush (`rush`) |
| **LAZERPUSSY** | `lazerpussy` | `assets/lazerpussy.png` | `assets/lazerpussy_sheet.png` | Septum Lazer (`beam`) |
| **LOVEME** | `loveme` | `assets/loveme.png` | `assets/loveme_sheet.png` | BuzzBallz Bomb (`projectile`) |
| **CRYPTODIVA** | `cryptodiva` | `assets/cryptodiva.png` | `assets/cryptodiva_sheet.png` | Rhinestone Flash (`beam`) |
| **CSCORE** | `cscore` | `assets/cscore.png` | `assets/cscore_sheet.png` | Laptop Hack Beam (`beam`) |
| **JHONNY** | `jhonny` | `assets/jhonny.png` | `assets/jhonny_sheet.png` | White Cap Uppercut (`uppercut`) |
| **MARTIN** | `martin` | `assets/martin.png` | `assets/martin_sheet.png` | Zip-Up Uppercut (`uppercut`) |
| **MICHELLE** | `michelle` | `assets/michelle.png` | `assets/michelle_sheet.png` | Silver Medallion (`projectile`) |
| **DICEY** | `dicey` | `assets/dicey.png` | `assets/dicey_sheet.png` | Hegelian Fire (`projectile`) |

> **Note:** Filenames are **case-sensitive** on GitHub Pages (Linux hosting). Keep everything lowercase (`brad.png`, `brad_sheet.png`).

## Extracting from `Create 2D Character Assets for Degen Kombat.zip`

The Drive archive (`Create 2D Character Assets for Degen Kombat.zip`, ~82 MB) covers **Brad**, **Dicey**, and **Michelle**. You have two options:

1. **Zero-setup browser test:** Open `index.html` and click **📦 LOAD .ZIP PACK** (or drag the `.zip` onto the arcade cabinet). The built-in `parseAssetFilename()` matcher recognizes pose filenames automatically:
   - `idle_stance` / `idle` → `idle` slot
   - `walk` → `walk` slot (sheet hint enabled)
   - `run` → `run` slot (sheet hint enabled)
   - `attack` / `punch` / `kick` → `attack` slot
   - `hit` / `recoil` / `hurt` → `hit` slot
   - `victory` / `taunt` → `victory` slot
   - Single-word name (e.g. `Michelle.PNG`) → `portrait` slot
2. **Host directly on GitHub Pages (fast mobile load for Telegram):**
   - Extract the `.zip` locally (don't commit the 82 MB `.zip` to GitHub).
   - Export/save each fighter's square portrait as `assets/<id>.png` and their transparent 16:9 horizontal strip/sheet as `assets/<id>_sheet.png`.
   - Optimize PNGs before pushing (e.g. `pngquant` or TinyPNG) so mobile Telegram WebViews load fast on cellular connections.

## Adding New Fighters (Sin, Cait, Clariza, Vibe, Nasty, etc.)

1. Generate a transparent 16:9 8-pose sheet (`Idle`, `Walk`, `Light Attack`, `Custom Special`, `Hit Recoil`, `Duck`, `Jump`, `Victory Taunt`) with consistent 2-head-tall proportions and no text labels or drop shadows.
2. Save as `assets/<new_id>.png` and `assets/<new_id>_sheet.png`.
3. Add a matching entry to `const ROSTER = [...]` in `index.html` with `id: '<new_id>'`.
