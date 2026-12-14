<div align="center">

<img src=".github/sdcf-banner.png" alt="SD Character Finder" width="100%"/>

# 🎭 SD Character Finder

[![SD WebUI](https://img.shields.io/badge/SD_WebUI-A1111%20%7C%20Forge%20%7C%20reForge-blue)](https://github.com/AUTOMATIC1111/stable-diffusion-webui)
[![Forge Neo](https://img.shields.io/badge/Forge-Neo-blue)](https://github.com/Haoming02/sd-webui-forge-classic/tree/neo)
[![Version](https://img.shields.io/badge/Version-0.8.2-brightgreen)](https://github.com/eduardoabreu81/sd-character-finder)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

> **Extension for [Stable Diffusion WebUI](https://github.com/AUTOMATIC1111/stable-diffusion-webui), [Forge](https://github.com/Haoming02/sd-webui-forge-classic/tree/neo) and [reForge](https://github.com/Panchovix/stable-diffusion-webui-reForge)**

</div>

> **Can't remember the exact tag for that specific character? Want to discover a new art style and completely change the look of your generations? Say no more!** 🦸‍♂️

Your ultimate **character encyclopedia** and **artist style discovery** tool directly inside your Stable Diffusion WebUI. Browse **39,006 canonical characters** — backed by 59,508 immutable source representations (20,016 Danbooru + 3,000 e621 + 36,492 AnimaDex) — and **19,800+ unique artist styles** (6,024 Danbooru + 4,032 e621 + 15,879 AnimaDex) without leaving your UI — search characters by name, tag, or series; discover unique art styles with real-time previews; and send both character tags and artist signatures straight to `txt2img` with a single click!

---

## 📋 Table of Contents

- [Character Catalogue v2](#-character-catalogue-v2)
- [What's New](#-whats-new)
- [Completed Milestones](#️-completed-milestones)
- [Features](#-features)
- [Installation](#-installation)
- [Upgrading from v0.6.2](#️-upgrading-from-v062)
- [Quick Start](#-quick-start)
- [Credits](#-credits)

---

## 📚 Character Catalogue v2

Since **v0.7.0** the extension ships a canonical character catalogue at
`data/catalog/characters-v2.db` (schema v5). It replaces the flat v1 database:
one canonical character now holds separate Danbooru, e621, and AnimaDex
representations instead of appearing as three unrelated rows.

**39,006 canonical characters** across **39,007 variations**, backed by
**59,508 immutable source representations** (20,016 Danbooru + 3,000 e621 +
36,492 AnimaDex).

### What it changes

- **Source-faithful prompts** — Each representation keeps its own prompt,
  trigger, image, rank, and URL together. Switching source never rewrites prompt
  punctuation or escaping.
- **Search across identities** — Canonical names, official character aliases,
  original work titles, Western/common work aliases, and prompt tags all match.
  Accepted title matches display the official English work name while keeping
  the original transcription and Japanese title searchable.
- **Honest availability filters** — 20,117 characters are confirmed across
  multiple sources and 4 exclusives have completed manual identity review. The
  remaining 18,885 stay labelled **source-only candidates** rather than being
  presented as reviewed exclusives before that review exists.
- **Local prompt overrides** — Prompt edits are saved per representation source
  in `data/user_overrides_v2.json`. Provider prompts inside the catalogue stay
  immutable and can be restored with **Source prompt**.

### e621 series coverage

e621 series metadata is audited offline from the official daily tag, alias,
implication, and wiki exports. **1,762 of the 3,000** e621 representations
resolve to a work, including 1,273 from unambiguous active copyright
implications. The remaining 1,238 stay unresolved on purpose: the legacy
heuristic they replaced mislabelled publishers and generic tags as works, and no
series is better than a wrong one.

### Integrity and recovery

The packaged database is validated against `data/characters.manifest.json` on
startup — SHA-256, schema version, SQLite integrity, relationships, and expected
record counts. An invalid catalogue shows a recovery warning and a
verified-redownload button.

Two controls live under **Settings → SD Character Finder**:

- **Automatically redownload the verified character catalogue when validation
  fails** — restores a missing or damaged database.
- **Redownload the verified character catalogue on next UI startup** — forces
  one verified redownload, then resets itself.

Downloads are restricted to trusted GitHub HTTPS hosts and verified by size and
SHA-256 before being installed atomically. Maintainers rebuilding or
republishing the catalogue should follow
[docs/CATALOG_REBUILD.md](docs/CATALOG_REBUILD.md).

### Disk usage

The tracked databases are never held open by the running extension. Validated
private copies under `data/runtime/` serve searches instead, so Forge's in-app
Git updater can replace packaged databases on Windows. Those copies cost roughly
**94 MB** of additional local disk space and are replaced atomically after
validation on later updates.

---

## 🆕 What's New

### v0.8.2 — Runs On reForge

- **Runs on [reForge](https://github.com/Panchovix/stable-diffusion-webui-reForge)** - the Results, Recent and Favorites lists keep their 600-pixel height on reForge (Gradio 6), which ignored the old setting and let them grow with every row; A1111, Forge and Forge Neo are unchanged

### v0.8.1 — Status and List Fixes

- **Status stays clear after a search** - it showed the wildcard name of the first result (e.g. *frieren*); that name now fills **Wildcard name (.txt)** under Advanced, as when you pick a character
- **The list starts at the top after a new search** - a short list after a long, scrolled one opened scrolled down, hiding its first results; the same for a new page and the Recent and Favorites lists

### v0.8.0 — New Layout and an Extra Networks Tab

- **List, card and picture side by side** - the results stay on the left, the character card in the middle and the picture on the right, kept in view while the page scrolls; no more scrolling down past the whole list to see who you picked, and back up to pick another
- **Fits any screen** - three columns on a wide screen; on a medium one, the list beside the picture with the card under it; on a phone, the list, and a tap opens the picture and the card, with **Send** and **Add** fixed at the bottom, **← Results** back to the list where you left it and **‹ ›** to the previous or next character
- **A tidier list and card** - the list shows the name and the work; the filters, the extra Danbooru tags and the advanced options (lookup tag, wildcard export) stay folded until you open them; the character's name is the card's title, with **Favorite** beside it
- **Character Finder in Extra Networks** - Settings → SD Character Finder → *Where the Character Finder is*: **Extra Networks** puts it in a **Character Finder** tab after Lora and JSON Builder, in txt2img and img2img; there **Send** and **Add to prompt** write to the prompt of the tab you are in and stay there. **Own tab**, the default, keeps it where it was. Reload UI after the change
- The **Artists** tab follows the same layout

Full version history: [Changelog](https://github.com/eduardoabreu81/sd-character-finder/wiki/Changelog) on the wiki.

---

## 🗺️ Completed Milestones

### v0.1.0 — Huge UX Improvements ✅

### v0.2.0 — UI Overhaul, Live API & Offline Caching ✅
- Total layout overhaul (Split screen logic, Thumbnail on the left).
- Better structure separating Danbooru 'Extra tags' dynamically by category (Character, Copyright, General, Artist and Meta).
- Accurate default tag ordering mimicking NovelAI's preferred weighting style.
- Full internal DB persistency using local files to avoid conflicts.
- Local Base64 Image Caching in `data/covers/` directory to prevent bandwidth usage and timeouts.

### v0.3.1 — Visual Search Stabilization ✅
- Replaced unstable Gradio gallery layout with custom HTML card grid.
- Added card-click selection bridge with consistent behavior across desktop/mobile.
- Added large modal preview (`Click to expand`) from side preview.

### v0.3.2 — Gallery Customization & Auto-Switch ✅
- Exposed thumbnail size and cards-per-row options in WebUI Settings.
- Added automatic tab switching to `txt2img` when sending or appending tags.

### v0.4.0 — e621 Support & Search UX ✅
- Optional e621 support (Unified Database with >3000 characters & Source Filter).
- Recently Viewed history panel for quick character hopping.
- Multi-term `AND` search logic.

### v0.5.0 — Favorites, History & UI Polish ✅
- Favorites system with JSON persistence.
- Recently Viewed history panel for quick character hopping.
- Global pagination controls across all tabs.
- Forge "Save UI Defaults" support.

### v0.6.0 — Artist Style Discovery ✅
- **Artist Style Browser** with dual-preview cards.
- Visual style discovery with side-by-side previews.
- One-click artist tag injection into prompts.
- Separate pagination and display settings for artists.

### v0.6.1 — Artist Tab Polish ✅
- Unified sub-tab structure (Characters + Artists inside one module).
- Live pagination and settings reflection.
- Clean image rendering without cropping.
- Stable status messages after add/copy actions.

### v0.7.0 — Canonical Character Catalogue v2 ✅
- Canonical character / variation / representation model with immutable per-source prompts.
- Manifest-validated catalogue with verified redownload and recovery controls.
- Forge-safe runtime database copies on Windows.
- Offline e621 series audit from the official daily exports.
- Reproducible rebuild chain and a 46-test automated suite.

---

## 🎯 Features

> ⭐ = Core Highlights

### 🔍 Browse Characters
- Browse **39,006 canonical characters** backed by 59,508 source representations (20,016 Danbooru + 3,000 e621 + 36,492 AnimaDex) directly inside the WebUI — no tab switching! ⭐
- Search by character name, tag, or browse alphabetically by series/franchise
- **Switch source per character** — read the Danbooru, e621, or AnimaDex representation of the same character without leaving the card, each with its own untouched prompt ⭐
- Search also matches official character aliases, original work titles, and Western/common work aliases, not just the display name
- Filter by availability: confirmed multi-source characters, reviewed exclusives, or source-only candidates
- Use multiple keywords for precise filtering (e.g., `miku vocaloid` ensures both terms exist)
- Track your session with **Recent searches** and **Favorites** Tabs directly synced local-first. ⭐
- High-performance offline SQLite database ensures instant search results without internet dependence ⭐
- Pagination system keeps the UI snappy even when returning thousands of results

### 🎨 Discover Artist Styles *(NEW in v0.6.0)*
- Browse **19,800+ unique artist styles** (6,024 Danbooru + 4,032 e621 + 15,879 AnimaDex) in a dedicated Artists tab ⭐
- **Dual-preview cards** — Every artist shows two side-by-side examples (e.g., Tifa Lockhart style + Harry Potter style) so you can visually compare their drawing technique before applying it ⭐
- **Visual discovery** — Don't know an artist's name? Just browse the gallery and "scroll until something clicks" — thumbnails make discovering new styles effortless
- **One-click apply** — Click any card, then hit **Add to txt2img** to inject `by artist_name` straight into your prompt
- **Favorites for artists** — Save your favorite art styles for quick access, separate from character favorites
- Separate pagination, thumbnail size, and column settings for the Artists gallery

### 🧭 Layout and Placement *(NEW in v0.8.0)*
- **List, card and picture side by side** — the results stay on the left while you look through characters, the picture on the right stays in view as the page scrolls ⭐
- **Fits the screen** — three columns on a wide screen; the list beside the picture and the card on a medium one; on a phone, the list, then a tap opens the picture and the card, with **Send** and **Add** fixed at the bottom, **← Results** back to the list and **‹ ›** to the previous or next character
- **Your choice of place** — Settings → SD Character Finder → *Where the Character Finder is*: **Own tab** (default) or **Extra Networks**, a **Character Finder** tab next to Lora and JSON Builder in txt2img and img2img, where Send and Add write to that tab's prompt
- Filters, extra Danbooru tags and the advanced options (lookup tag, wildcard export) stay folded until you need them

### 🖼️ Character Info & Preview
- View high-quality character thumbnails instantly (with color-coded Source Badges).
- Stable visual card grid in **Gallery View** with responsive layout (desktop and mobile).
- **Recently Viewed** panel tracks your last clicked characters and artists.
- Click any card to load details and prompt tags.
- Side preview supports **Click to expand** and opens a large modal image.
- Expandable **Live Danbooru Tags** menu: dynamically fetch extra character-specific tags from Danbooru (like clothes, eyes, hair) separated into explicit selectable Checkboxes by Category ⭐
- Automatically sorts appended web-tags following optimal generation standards (NovelAI style formatting).
- Clean, translation-ready interface integrating straight into A1111/Forge standard inputs.

### 🚀 One-Click Prompting
- **Send to Generate** — Instantly replaces your current `txt2img` prompt and **automatically switches you to the tab** (in the Extra Networks tab: the prompt of the tab you are in, without switching).
- **Add to txt2img** (**Add to prompt** in the Extra Networks tab) — Intelligently appends tags to your *existing* prompt ⭐
- **Smart Deduplication** — Automatically removes duplicate words when enabled in Settings
- Supports both **Character tags** and **Artist style tags** seamlessly

### ⚙️ Configuration
- Fully integrated with the native WebUI settings menu (Settings -> Options -> SD Character Finder)
- Configure results per page for **Characters** and **Artists** independently
- **Thumbnail sizes, cards per row**, deduplication behavior, Danbooru API credentials, and default behaviors
- Fast, lightweight, and completely localized

---

## 📦 Installation

### Inside SD WebUI (Recommended)

1. Open your WebUI and go to the **Extensions** tab.
2. Click on the **Install from URL** sub-tab.
3. Paste: https://github.com/eduardoabreu81/sd-character-finder
4. Click **Install**.
5. Go to the **Installed** sub-tab and click **Apply and restart UI**.

> ⚠️ Compatible with AUTOMATIC1111, Forge, and Forge Classic / Neo.

---

## ⬆️ Upgrading from v0.6.2

Update normally — **Extensions → Check for updates → Apply and restart UI**, or
`git pull` inside the extension folder. No manual steps are required.

What happens on the first v0.7.0 start:

1. The v2 catalogue is validated against its manifest and a private runtime copy
   is activated.
2. The old `data/characters.db` is kept byte-identical through the update purely
   as a bridge for the Forge updater. After the restart, v2 recognizes it by
   checksum and removes it. **It is never used as a fallback.** Git then reports
   the file as a local deletion, which is expected and does not affect further
   updates.
3. `data/anima_characters.db` is no longer shipped and is removed; its data now
   lives in the v2 catalogue.

Favorites, recent history, and existing user overrides are preserved. New prompt
edits are stored per representation source in `data/user_overrides_v2.json`.

> ⚠️ **One-time Windows caveat.** If the old **Save Danbooru Tag** behaviour
> modified the tracked `data/characters.db`, Git has to restore a dirty file
> that the running WebUI still holds open. That installation needs one final
> WebUI shutdown before the update applies. Later updates use private runtime
> copies and do not have this limitation.

---

## 🚀 Quick Start

1. Go to the **SD Character Finder** tab in your WebUI (or the **Character Finder** tab of Extra Networks, if you picked it in Settings), then **Characters**.
2. Type a character name or tag (e.g., miku, saber, blue hair), or pick a series from the **Series Dropdown** (e.g., Arknights).
3. Click **🔍 Search**.
4. Click a character in the list to see their picture and tags beside it.
5. Click **➡️ Send to Generate** or **➕ Add to txt2img** to instantly fill your prompt!

### 🎨 Discovering Artist Styles
1. Switch to the **Artists** tab.
2. Browse the gallery visually — each card shows two style examples side-by-side.
3. Found a style you like? Click the card to load the artist's tag.
4. Click **➕ Add to txt2img** to inject `by artist_name` into your prompt.
5. Combine character + artist for unique generations!

---

## 📄 Credits

- **[Danbooru](https://danbooru.donmai.us/)** — For maintaining the incredible tag database and API this project relies upon.
- **[NoobAI-XL / Danbooru Character](https://www.downloadmost.com/NoobAI-XL/danbooru-character/)** — Inspiration and reference for Danbooru character tagging.
- **[Danbooru-Tags-Sort-Exporter](https://github.com/Takenoko3333/Danbooru-Tags-Sort-Exporter)** by Takenoko3333 — Inspiration for the NovelAI-like tag sorting logic.

---

## 📜 License

MIT — see [LICENSE](LICENSE)

---

<div align="center">

Made with ❤️ for the Stable Diffusion community

**[Report Bug](https://github.com/eduardoabreu81/sd-character-finder/issues)** • **[Request Feature](https://github.com/eduardoabreu81/sd-character-finder/issues)** • **[Discussions](https://github.com/eduardoabreu81/sd-character-finder/discussions)** • **[☕ Ko-fi](https://ko-fi.com/eduardoabreu81)**

<sub>More Forge Neo extensions at <a href="https://eduardoabreu81.github.io/">eduardoabreu81.github.io</a></sub>

</div>
