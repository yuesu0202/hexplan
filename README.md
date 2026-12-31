# hexplan

[![tests](https://github.com/yuesu0202/hexplan/actions/workflows/tests.yml/badge.svg)](https://github.com/yuesu0202/hexplan/actions/workflows/tests.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**An augment and item helper for League of Legends ARAM: Mayhem.** When the augment cards appear, hexplan
recommends a card, explains why, and shows the items and skill order that go with it. While you can buy, it shows
what to build next for your augments and this game's enemy team.

[简体中文说明](README.zh-CN.md)

## Download

Windows 10/11, 64-bit.

1. Download `hexplan-<version>-win64.zip` from [Releases](https://github.com/yuesu0202/hexplan/releases) and unzip
   it anywhere.
2. In League, set **Video > Window Mode** to **Borderless** (or Windowed). Exclusive fullscreen hides other
   windows.
3. Run **hexplan.exe**. The hexplan window opens; the first start downloads the statistics (a few minutes).
   When it says **Running · waiting for a game**, start a game.

**Stop helper** turns it off without quitting: no screen reading and no panels until you press **Start helper**.
Closing the window keeps hexplan running in the tray (Windows 11 puts new tray icons behind the **^** arrow next
to the clock). Open hexplan.exe again, or click the tray icon, to get the window back. **Quit hexplan** stops it.

If Windows says "Windows protected your PC", click **More info** and then **Run anyway**. The app isn't
code-signed, which costs money every year; the source is all here and the zip is built by GitHub Actions from it.

## What it does

**Augment cards.** A panel opens beside the cards:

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

- **A tier label on each card** (strong, good, average or weak), with the pick in green. The labels sit on the card's
  top edge and clicks go through them. You can turn them off in Settings.
- A recommendation for **this pick round**. Mayhem offers augments at levels 3, 7, 11 and 15, and some augments
  are good early and weak late, or the other way round.
- **Items for each augment**: an augment that upgrades an item or needs a quest item says so on its card. After
  you pick, a "Picked: X" panel shows that augment's plan. If the augment's text fits another build that wins at
  most 2 points less than the champion's best one, that build comes first. If the gap is bigger, the best build
  stays first and the other is marked as an alternative. Once you hold items of the best build, at least as many as of
  the other, there is no switch. The gap is an average over all augments; nobody publishes builds per
  augment.
- **Item builds ranked by win rate**, not by how often they're played. When a champion's most popular build wins
  clearly less, it says so (Ashe's AP build wins about 6.6 points less than crit).

**While you can buy** (at the start, while dead, and for a few seconds after respawning), an item panel:

```
Ashe · Items
· Finish the core (Crit / AS / on-hit): Runaan's Hurricane, then Bloodthirster or Infinity Edge
· Enemy tanks (Malphite, Sion, Ornn): Blade of The Ruined King or Lord Dominik's Regards
· Enemy damage mostly physical (4 of 5): armor, not magic resist (Death's Dance or Plated Steelcaps)
```

An item you already hold is not suggested again; the rest of the build moves up.

When your slots are full, or no good item is left, and you are level 9 with enough gold, it suggests Stat Bonus (the
Stat Anvil). That is a rule, not a measured result: an average silver shard is worth about half its price, so items
come first.

The enemy lines are rules worked out from the enemies' champions and the items they hold:
- armor or magic resist, depending on the enemy team's damage (when the build shown already has an item of the other
  kind, the build stays and the line is about your other items);
- penetration or damage based on health against tanks;
- Grievous Wounds against healing.

They aren't measured win rates, because no public data has item win rates by enemy team.

Each item line also shows the **items' pictures** in the same order, so you can find them in the shop by sight
(the Chinese client on NA uses Malaysian Chinese names, which may not be the ones you know). The pictures are
downloaded once per patch, about 1-2 MB.

**The app.** The hexplan window shows the status (running, in game with which champion, or stopped) with a
**Stop / Start** button, and three tabs:
- **Activity**: what the helper does (cards read, picks, item advice), like a console;
- **My games**: your picks and results, logged on this computer;
- **Settings**, which save as soon as you change them:
  - panel language: follows the game client, or English / 简体中文 / 繁體中文;
  - win-rate numbers instead of tiers;
  - tier labels on the augment cards;
  - the item panel;
  - panel opacity;
  - troubleshooting screenshots;
  - update checks;
  - start with Windows (in the tray, without opening the window).

The tray menu has Open, Stop / Start, the data folder and Quit. The panel never takes focus from the game. Drag
it to move it; right-click to hide it.

## FAQ

**The panel doesn't appear.** Use Borderless or Windowed mode. hexplan reads the card titles from the screen, so
the cards must be visible and not covered. If it still misses them, turn on *Save card screenshots* in Settings,
play a game, and open an issue with the images from the data folder (they show only the card area).

**Can I get banned?** hexplan reads screen pixels and the Live Client Data API that Riot provides on your own
computer for tools like this. It does not read game memory, inject code or send input. It is not endorsed by Riot,
and Riot's policies decide what is allowed, so use it at your own judgement. The panel shows tiers and a
suggestion, and leaves the choice to you.

**My antivirus flags it.** Unsigned Python apps packed with PyInstaller sometimes get false positives. You can
check the source and the GitHub Actions build that made the zip, or run it from source (see below).

**How often do the statistics update?** Each start checks for a new patch and refreshes then (a few minutes).
*Settings > Update statistics* does it by hand. If a source is down, hexplan keeps its last data and tries it again
at the next start.

**What do strong / good / average / weak mean?** How much more often the champion wins with that augment than
its average, for that pick round, after correcting for small samples. *Settings > Show win-rate numbers* shows
the points.

**Which servers and languages?** The statistics are from the Taiwan server (AramMeta), with skill orders from
the Chinese server. The panel reads English, Simplified Chinese (NA's 简体中文 client, zh_MY, or zh_CN) and
Traditional Chinese card titles.

**How do I uninstall?** Click **Quit hexplan**, then delete the unzipped folder and `%LOCALAPPDATA%\hexplan`. If you
turned on *Start with Windows*, turn it off first.

## Privacy

Everything stays on your computer: there's no account, no analytics and no uploads. The network is used only to
download the statistics and to check GitHub for a new version. Details: [PRIVACY.md](PRIVACY.md).

## Data and credits

- Augment and item statistics: **Data: [AramMeta](https://arammeta.com/?ref=hexplan)**
  ([github.com/Lanternko/ARAM-Mayhem-Database](https://github.com/Lanternko/ARAM-Mayhem-Database)), used as input
  under its data use terms. hexplan downloads its published JSON from GitHub, not from arammeta.com. AramMeta does
  not endorse this project.
- Curated combos: **[Data: arammayhem.com](https://arammayhem.com/data/)** (CC BY 4.0).
- Skill order: Tencent's public League statistics (101.qq.com).
- Augment names and descriptions: [CommunityDragon](https://www.communitydragon.org/). Items and champions: Riot
  Data Dragon.
- Screen reading: [RapidOCR](https://github.com/RapidAI/RapidOCR) (Apache-2.0) with PaddleOCR models.
- The idea builds on [aramhex](https://github.com/czgreat/aramhex) (MIT), which scores Mayhem augments by
  per-champion win rate. The Tencent response format was learned from its `lolhex/data/tencent.py`, and the
  default card-title positions come from its `lolhex/vision/detector.py`.

hexplan does not republish these tables. It downloads them on your computer and shows recommendations, with tiers
instead of numbers by default, because Riot asks developers not to publish Mayhem win rates.

## Run from source

Python 3.11+ and [uv](https://docs.astral.sh/uv/):

```
uv sync --extra live --extra dev
uv run python -m hexplan app        # the app (window + tray), data in ./data
uv run pytest
```

Or double-click `hexplan-live.cmd` for the console version (`hexplan live`), which also takes `--save-frames`,
`--show-numbers` and `--report`.

Build the Windows app: `uv sync --extra live --extra build`, then `uv run python packaging/build.py`. This gives
`dist/hexplan/hexplan.exe` and the portable zip, and checks the exe with `--selftest`.

Release: add the version to `CHANGELOG.md` and `pyproject.toml` / `src/hexplan/__init__.py`, then push a tag
`vX.Y.Z`. GitHub Actions runs the tests, builds the zip and creates a **draft** release for review. It stops if the
tag is not the version in `__init__.py`; a tag with a suffix (`v0.6.0-beta.1`) becomes a pre-release.

### Commands

```
uv run python -m hexplan refresh             # once per patch: all sources, analysis, docs/FINDINGS.md
uv run python -m hexplan show Ahri           # what the data says about one champion
uv run python -m hexplan recommend Ahri --round 2 --offered "Wooglet's Witchcap" "Infinite Recursion" Eureka
uv run python -m hexplan recommend Ashe --offered Salvation "Heavy Is The Crown" --enemies Malphite Sion Ornn Jinx Soraka
uv run python -m hexplan live --image shot.png --champion Ahri   # test the card reader on a screenshot
uv run python -m hexplan live --report       # your logged games
uv run python -m hexplan probe --riot-id "Name#TAG" --platform na1   # Riot API checks: need RIOT_API_KEY in .env
```

Everything goes to `data/` (gitignored). Raw match data and game-data samples contain other players' Riot IDs:
keep them there, and don't publish them.

| Source | Fetched how | Tables |
|---|---|---|
| arammeta (TW) | a shallow, sparse `git clone` of its GitHub repo, or the same files over HTTPS without Git | `champions`, `champion_augments` (rounds 1-4), `champion_items`, `item_groups`, `augment_pools` |
| Tencent (CN) | one request per champion, one at a time, cached per day | `skill_orders`, `skill_sequences`, `core_builds` |
| arammayhem.com | two requests per refresh | `combos` (editorial, not measured) |
| CommunityDragon, Data Dragon | string table, item stats, champion classes and ability text | `data/static/static.json` |

## Research

hexplan started as a research project on recommending augments **together with the plan they imply**, instead of
each augment's win rate on its own. The Riot API doesn't serve Mayhem matches, so it works from public aggregate
statistics. Method, sources and decisions: [docs/DESIGN.md](docs/DESIGN.md). Results of the latest refresh:
`docs/FINDINGS.md`.

## License

MIT, see [LICENSE](LICENSE). If you publish a modified build, please use a different name and icon.

hexplan is an unofficial tool, not affiliated with Riot Games or Tencent. hexplan isn't endorsed by Riot Games
and doesn't reflect the views or opinions of Riot Games or anyone officially involved in producing or managing
Riot Games properties. Riot Games, and all associated properties are trademarks or registered trademarks of Riot
Games, Inc.
