# hexplan

Research project: recommend ARAM: Mayhem augments **together with the plan they imply** (items to build, which
ability to max), using the champion, the augments already held and the items so far, instead of each augment's win
rate on its own.

Design and plan: [docs/DESIGN.md](docs/DESIGN.md).

Status: the Riot API does not serve Mayhem matches (Riot keeps them private), so hexplan works from public aggregate
statistics: [arammeta](https://arammeta.com/) (TW server) for augments and items, and Tencent's official per-champion
statistics (Chinese server) for skill order. See DESIGN.md section 3.

## Setup

Python 3.11+ and [uv](https://docs.astral.sh/uv/):

```
uv sync --extra dev
uv run pytest
```

## Commands

```
# Champions, items, augments and the Mayhem queue id. No key needed.
uv run python -m hexplan static

# Public Mayhem statistics -> CSV tables in data/processed/<source>/<patch or date>/. No key needed.
uv run python -m hexplan fetch all          # or: fetch arammeta / fetch tencent

# What the data says about one champion: augments by pick round, item groups, skill order.
uv run python -m hexplan show Ahri

# Rank the offered augments (optionally for a pick round 1-4) and show the plan for the pick.
uv run python -m hexplan recommend Ahri --round 2 --offered "Wooglet's Witchcap" "Infinite Recursion" Eureka

# Test whether context helps: replication across patches, decision impact, TW vs CN. Writes docs/FINDINGS.md and
# the round calibration that `recommend` uses. 0a87e1e2b = last arammeta snapshot of patch 16.23.
uv run python -m hexplan analyze --old-commit 0a87e1e2b --cn-dir ..\aramhex\lolhex\data\bundled --out docs/FINDINGS.md

# Riot API checks (need a key): what match-v5 returns, and whether it serves your Mayhem games.
uv run python -m hexplan probe --riot-id "YourName#TAG" --platform na1 --matches 5
uv run python -m hexplan diagnose           # League client must be open
```

Everything goes to `data/` (gitignored).

| Source | Fetched how | Tables |
|---|---|---|
| arammeta (TW) | one shallow, sparse `git clone` of its GitHub repo (no load on arammeta.com) | `champions`, `champion_augments` (with round 1-4 splits), `champion_items`, `item_groups` |
| Tencent (CN) | one request per champion, one at a time, cached per day | `skill_orders`, `skill_sequences`, `core_builds`, `items`, `augments` |

The tables are for research use. Don't republish them: arammeta's terms forbid republishing raw tables, Tencent
publishes no license, and Riot asks developers not to publish Mayhem win rates.

## Getting a Riot API key

1. Sign in at <https://developer.riotgames.com> with your Riot account and accept the terms.
2. Copy the **Development API Key** from the dashboard. It expires every 24 hours. Regenerate it there.
3. `copy .env.example .env` and paste the key after `RIOT_API_KEY=`. `.env` is gitignored.
4. For longer collection runs, register a **Personal API Key** for this research project from the same site.

## Data and privacy

Raw match data includes other players' Riot IDs. Keep it in `data/` and don't publish it. Extracted records keep only
the puuid.

## Credits

- Augment and item statistics: **Data: [AramMeta](https://arammeta.com/?ref=hexplan)**
  ([github.com/Lanternko/ARAM-Mayhem-Database](https://github.com/Lanternko/ARAM-Mayhem-Database)). Used as input
  under its data use terms. AramMeta does not endorse this project.
- Skill order and builds: Tencent's public League statistics (101.qq.com).
- The idea builds on [aramhex](https://github.com/czgreat/aramhex) (MIT), which scores Mayhem augments by
  per-champion win rate. The Tencent response format was learned from its `lolhex/data/tencent.py`.
- Augment names: [CommunityDragon](https://www.communitydragon.org/). Items and champions: Riot Data Dragon.

hexplan isn't endorsed by Riot Games and doesn't reflect the views or opinions of Riot Games or anyone officially
involved in producing or managing Riot Games properties. Riot Games, and all associated properties are trademarks or
registered trademarks of Riot Games, Inc.
