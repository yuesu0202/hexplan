# hexplan

Research project: recommend ARAM: Mayhem augments **together with the plan they imply** (items to build, which
ability to max), using the champion, the augments already held and the items so far, instead of each augment's win
rate on its own.

Design and plan: [docs/DESIGN.md](docs/DESIGN.md).

Status: the Riot API does not serve Mayhem matches (Riot keeps them private), so hexplan works from public aggregate
statistics: [arammeta](https://arammeta.com/) (TW server) for augments and items, and Tencent's official per-champion
statistics (Chinese server) for skill order. See DESIGN.md section 3.

## Quick start: the in-game helper (Windows)

1. Install [uv](https://docs.astral.sh/uv/) and [Git](https://git-scm.com/), then clone this repo.
2. In League, set **Video > Window Mode** to **Borderless** (or Windowed).
3. Double-click **`hexplan-live.cmd`** before or during a game. The first run installs the packages and downloads
   the statistics (a few minutes); later runs refresh them only when a new patch is out.
4. Play. When the augment cards appear, a small panel opens right of the cards:

   ```
   Ahri · round 2
   Pick card 2: Eureka
   1  Mystic Punch  ·  weak
   2  Eureka  ·  strong
   3  Infinite Recursion  ·  strong
   Near tie with Infinite Recursion; Eureka fits this champion and its items better.
   · Items (AP burst): Luden's Echo + Shadowflame, then Rite of Ruin or Rabadon's Deathcap
   · Skills: max Q>E>W, order QWEQQRQEQEREEWW
   Data: AramMeta
   ```

   It never takes focus from the game. Drag it to move it; right-click to hide it. Clicking a card hides it.
   The panel follows your client's language: English, Simplified Chinese (NA's 简体中文 = zh_MY, or zh_CN) or
   Traditional Chinese (zh_TW), for its labels, tiers, reasons, augment, champion and item names.

   While you can buy (at the start, while dead and for a few seconds after respawning), an item panel shows
   instead. It lists the next items for what you hold and the augments you took, and lines for this enemy team:

   ```
   Ashe · Items
   · Finish the core (Crit / AS / on-hit): Runaan's Hurricane, then Bloodthirster or Infinity Edge
   · Enemy tanks (Malphite, Sion, Ornn): Blade of The Ruined King or Lord Dominik's Regards
   · Enemy damage mostly physical (4 of 5): armor, not magic resist (Death's Dance or Plated Steelcaps)
   ```

   The enemy lines are rules (armor vs magic resist, penetration or health-based damage against tanks, Grievous
   Wounds against healing), worked out from the enemies' champions and the items they hold. They are not measured
   results: public data has no item win rates by enemy team.
5. Close the console window to stop. `uv run python -m hexplan live --report` lists the games it logged, your
   picks and how often you followed the recommendation.

Start it before the first augment offer if you can: it counts offers to know the pick round (started later, it
estimates the round from your level). Options: `--show-numbers` (win-rate points instead of tier words),
`--no-overlay` (console only), `--save-frames` (save card images for debugging).

hexplan live reads screen pixels and Riot's local Live Client Data API only: no game memory, no injection, no
simulated input. It is a personal research tool, not registered with Riot. Riot asks developers not to publish
Mayhem win rates and prefers tools that highlight decisions and leave them to the player, which is why the panel
shows tiers and a suggestion rather than numbers by default. Check Riot's third-party policies before sharing it
as a product.

## Setup (development)

Python 3.11+ and [uv](https://docs.astral.sh/uv/):

```
uv sync --extra dev            # add --extra live for `hexplan live` (screen reading: RapidOCR, mss, OpenCV)
uv run pytest
```

## Commands

```
# Champions, items, augments and the Mayhem queue id. No key needed.
uv run python -m hexplan static

# Once per patch: static data, every source, previous-patch lookup, analysis, calibration, docs/FINDINGS.md,
# and one line in data/refresh-log.jsonl. --skip-tencent skips the 173 Tencent requests.
uv run python -m hexplan refresh --cn-dir ..\aramhex\lolhex\data\bundled

# Public Mayhem statistics -> CSV tables in data/processed/<source>/<patch or date>/. No key needed.
uv run python -m hexplan fetch all          # or: fetch arammeta / fetch arammayhem / fetch tencent

# What the data says about one champion: augments by pick round, item groups, skill order.
uv run python -m hexplan show Ahri

# Rank the offered augments (optionally for a pick round 1-4) and show the plan for the pick. --items and --held
# add how each augment fits your build and the augments you hold (hypotheses, labelled as such).
uv run python -m hexplan recommend Ahri --round 2 --offered "Wooglet's Witchcap" "Infinite Recursion" Eureka
uv run python -m hexplan recommend Ahri --round 3 --offered Eureka "Mystic Punch" --items "Rabadon's Deathcap" --held "Infinite Recursion"

# During a game, no typing: reads the three augment cards off the screen (OCR), your champion and items from Riot's
# local in-game feed, and shows the pick and its plan in a small window beside the cards. Needs the live extra
# (uv sync --extra live) and the game in borderless or windowed mode. English and Chinese clients.
uv run python -m hexplan live
uv run python -m hexplan live --no-overlay             # print to the console instead
uv run python -m hexplan live --image shot1.png shot2.png --champion Ahri --round 2   # test on screenshots

# The analysis step of refresh on its own: replication across patches, round calibration, category fit, curated
# combos, TW vs CN. 0a87e1e2b = last arammeta snapshot of patch 16.23 (refresh finds it by itself).
uv run python -m hexplan analyze --old-commit 0a87e1e2b --cn-dir ..\aramhex\lolhex\data\bundled --out docs/FINDINGS.md

# Riot API checks (need a key): what match-v5 returns, and whether it serves your Mayhem games.
uv run python -m hexplan probe --riot-id "YourName#TAG" --platform na1 --matches 5
uv run python -m hexplan diagnose           # League client must be open
```

Everything goes to `data/` (gitignored).

| Source | Fetched how | Tables |
|---|---|---|
| arammeta (TW) | one shallow, sparse `git clone` of its GitHub repo (no load on arammeta.com) | `champions`, `champion_augments` (with round 1-4 splits), `champion_items`, `item_groups` |
| arammeta (TW) | same clone: Riot's augment groups (`augment-pools.json`) | `augment_pools`, `pool_weights`, `augment_descriptions` |
| Tencent (CN) | one request per champion, one at a time, cached per day | `skill_orders`, `skill_sequences`, `core_builds`, `items`, `augments` |
| arammayhem.com | two requests per refresh, cached per data release | `combos` (editorial combos with tags such as god / strong / trap; not measured) |
| CommunityDragon, Data Dragon | `static`: string table (augment descriptions), item stats, champion classes and ability text | `data/static/static.json` |

The tables are for research use. Don't republish arammeta or Tencent tables: arammeta's terms forbid republishing
raw tables, Tencent publishes no license, and Riot asks developers not to publish Mayhem win rates. arammayhem.com's
data is CC BY 4.0.

## Getting a Riot API key

1. Sign in at <https://developer.riotgames.com> with your Riot account and accept the terms.
2. Copy the **Development API Key** from the dashboard. It expires every 24 hours. Regenerate it there.
3. `copy .env.example .env` and paste the key after `RIOT_API_KEY=`. `.env` is gitignored.
4. For longer collection runs, register a **Personal API Key** for this research project from the same site.

## How `hexplan live` works

- **Cards:** Mayhem offers four cards (three-card offers are handled too). It grabs only the card-title boxes from the game window about three times a second and reads
  them with RapidOCR. The game scales the cards with the window height, so the boxes are fixed in those units
  (default positions from aramhex's calibration). If they read nothing, full text detection finds the titles and
  the measured layout is saved to `data/live/layout.json`. Titles are matched only against Mayhem augment names,
  in English and Chinese (zh_MY, which is the NA client's Simplified Chinese; zh_CN; zh_TW).
- **Champion and items:** Riot's Live Client Data API (`127.0.0.1:2999`), which Riot provides for tools like
  this. It's local and read-only. It does not list augments, so the augments you hold aren't known yet.
- **Pick round:** counted from the offers it sees (a card reroll stays in the same round). If hexplan starts
  mid-game, the round is unknown and the score uses all rounds.
- **The window:** pick, scores (win-rate points against the champion's average), the reason, the item and skill
  plan, and a clickable "Data: AramMeta" link, right of the last card. It never takes focus from the game.
  Drag to move, right-click to hide.
- It reads screen pixels only: no game memory, no injection, no simulated input. Logs stay in `data/live/`.

## Data and privacy

Raw match data includes other players' Riot IDs. Keep it in `data/` and don't publish it. Extracted records keep only
the puuid.

## Credits

- Augment and item statistics: **Data: [AramMeta](https://arammeta.com/?ref=hexplan)**
  ([github.com/Lanternko/ARAM-Mayhem-Database](https://github.com/Lanternko/ARAM-Mayhem-Database)). Used as input
  under its data use terms. AramMeta does not endorse this project. `recommend` and `show` link each champion's
  arammeta page with `?ref=hexplan`.
- Curated combos: **[Data: arammayhem.com](https://arammayhem.com/data/)** (CC BY 4.0).
- Skill order and builds: Tencent's public League statistics (101.qq.com).
- The idea builds on [aramhex](https://github.com/czgreat/aramhex) (MIT), which scores Mayhem augments by
  per-champion win rate. The Tencent response format was learned from its `lolhex/data/tencent.py`, and the
  default card-title positions for `hexplan live` come from its `lolhex/vision/detector.py`.
- Screen reading: [RapidOCR](https://github.com/RapidAI/RapidOCR) (Apache-2.0) with PaddleOCR models.
- Augment names and descriptions: [CommunityDragon](https://www.communitydragon.org/). Items and champions: Riot
  Data Dragon.

hexplan isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially
involved in producing or managing Riot Games properties. Riot Games, and all associated properties are trademarks or
registered trademarks of Riot Games, Inc.
