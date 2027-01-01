# hexplan design

Status: phases 0-6 done on public aggregate data, live helper (phase 8) in a first version (section 5); results
in section 6 and FINDINGS.md. Last updated 2026-12-28.

## 1. Problem

In ARAM: Mayhem (queue 2400) a player picks augments (silver, gold, prismatic) during the game. The right pick
depends on more than the champion:

- the augments already held (a prismatic picked earlier changes what works next),
- the items built or planned (an on-hit augment wants on-hit items),
- how the champion is played (which ability to max).

And the pick changes what to buy and level next.

Existing tools such as [aramhex](https://github.com/czgreat/aramhex) score each offered augment on its own: the
champion's win rate with that augment, smoothed toward the champion's baseline
(`smoothed = (win*games + base*k) / (games + k)`, k = 300, score = smoothed - base). They ignore held augments,
items and skill order. The exceptions are item hints for Weapon of Destiny and per-ability stats for the Pentakill
cards. Their public data (`aramhex-data`, CC BY-NC 4.0, Chinese server) is aggregated per (champion, augment), so it
cannot answer conditional questions.

## 2. Goal

Given champion `c`, held augments `H`, items so far `I` and the offered augments `A`, recommend an augment **and
the plan that goes with it**:

```
score(a) = max over plans b of  P(win | c, H + {a}, I, b, context)
plan(a)  = the b that achieves it: next core items in order + ability max order
```

`context` = patch, game length, and a skill proxy (Mayhem is unranked).

## 3. Data

**Update 2026-12-27: the Riot API does not serve Mayhem.** match-v5 leaves queue 2400 out of match lists and
returns 403 by id (tested on 20 of our own games). Riot says this is intended ([developer-relations
#1109](https://github.com/RiotGames/developer-relations/issues/1109), closed). Riot also asks developers not to
publish Mayhem win rates (quoted in arammayhem.com's data terms). Public Mayhem data found so far:

| Source | Server | Size / date | What it has | Terms |
|---|---|---|---|---|
| [arammeta](https://github.com/Lanternko/ARAM-Mayhem-Database) (`arammeta.com/api/...`) | TW | ~4.27M games on 16.24, current patch only | champion x augment win rate, **by pick round**; champion x item, item pairs, item groups with conditional options, boots, spells, augment categories | Input to own tools OK; visible "Data: AramMeta" link; don't republish raw tables; a few requests per patch |
| [aramhex-data](https://github.com/czgreat/aramhex-data) | CN | 16.24, to 2026-12-23 | champion x augment (by score band), core 3-item builds, Weapon of Destiny items, summoner spells | CC BY-NC 4.0 |
| Tencent official (`mlol.qt.qq.com/.../fuwen_hero_rank`) | CN | daily (checked 2026-12-27) | per champion: augment tiers + pick, builds with win rates, **skill max order + level-up sequences with games and win rates** | No license stated (Tencent's) |
| [arammayhem.com/data](https://arammayhem.com/data/) | not stated | 26.10-26.24 | champion and augment **pick rates only**, combos, items | CC BY 4.0 |

Riot's public patch name 26.24 = game version 16.24.

None of these is match level, so conditional effects (augment x augment, augment x item, augment x skill order) can
only be approximated from the marginals they publish (see section 4). The original plan for the Riot API follows.

Per player per match: champion, augments (ideally in pick order), item purchases in order (timeline
`ITEM_PURCHASED` / `ITEM_UNDO`), ability level-ups (`SKILL_LEVEL_UP`), win, game length, patch.

| Source | What it gives | Limits |
|---|---|---|
| Riot API match-v5 + timeline (global) | Everything above, if `playerAugmentN` is filled for queue 2400 | Dev key: 24 h, 20 req/s, 100 req/2 min. Each match = 2 calls (match + timeline) |
| CommunityDragon `cherry-augments.json` | Augment ids, names, rarity (shared with Arena) | Unofficial |
| Data Dragon | Items, champions | Item ids in Mayhem may include 77xxxx variants |
| aramhex-data | Chinese-server aggregates, for comparison only | Non-commercial; not match-level |

Collection plan (Phase 1): snowball crawl. Start from seed players, take their queue-2400 match ids, then the other
9 players in each match, and so on. Store raw JSON, then extract to tables (see `src/hexplan/extract.py`).
At 100 calls per 2 minutes that is about 1,500 matches/hour, ~36k/day, on a personal key.

## 4. Pitfalls and what we do

1. **Sparsity.** Champion x augment pairs x items is huge. Back off from specific to general estimates
   (c, a, a') -> (c, a) -> (a), or use a model that learns low-rank interactions.
2. **Survivorship in augments.** Longer games give more augment rounds. Control for game length and the number of
   augments held; compare like with like.
3. **We only see picks, not offers.** We don't know which three cards were offered, and stronger players may favour
   some augments. Control for a skill proxy (for example the players' Summoner's Rift rank via league-v4).
4. **Items are an outcome too.** Winners have more gold and finish more items. Use the order of the first 2-3 core
   items, not the final inventory.
5. **Patches.** Augments and items change every patch. Train per patch, or weight recent patches.

## 5. Plan

Revised 2026-12-27, after the Riot API turned out not to serve Mayhem:

| Phase | Work | Status |
|---|---|---|
| 0. Probe | `probe` and `diagnose` on our own games | Done: match-v5 refuses Mayhem |
| 1. Public data | Loaders for arammeta (TW) and Tencent (CN) -> CSV tables; `show` | Done (2026-12-27) |
| 2. Baseline | Lift vs. champion average, shrunk by games, K estimated from data (`src/hexplan/model.py`) | Done |
| 3. Context | Pick round (within-round comparison, calibrated across patches); item follow-ups for a core pair; "Upgrade X" and Weapon of Destiny item links; skill order per champion; TW vs. CN check (`analysis.py`) | Done (first version) |
| 4. Interface | `hexplan recommend Ahri --round 2 --offered a b c [--items ...] [--held ...]` | Done (CLI) |
| 5. Category fit | Augment mechanics (descriptions + Riot augment groups) x champion (class, kit text, Riot group weights, results with similar augments) x items; tested as a shrinkage prior (`category.py`, `features.py`) | Done |
| 6. Refresh | `hexplan refresh`: fetch all sources, find the previous patch's snapshot, analyze, recalibrate, log (`pipeline.py`) | Done |
| 8. Live | `hexplan live`: OCR of the three card titles (layout from window height, self-calibrating), Riot's local Live Client Data API for champion and items, round tracking, overlay window, game log (`src/hexplan/live/`) | Works on a real offer (4 cards, zh_MY client); picks from clicks (not yet seen in a real game) |
| 7. Combinations | Synergy = departure from additive lifts, within round, shrunk toward pool x pool. Needs pair counts: asked arammeta (draft issue); until then curated combos (arammayhem.com, editorial) and shared-mechanics hints | Waiting on data |

## 6. Results so far (2026-12-27; numbers regenerate with `hexplan analyze`, see FINDINGS.md)

- **Augment lift shrinkage from data matches aramhex's choice:** K_aug = 263 games (aramhex uses 300). Lifts
  replicate from 16.23 to 16.24 at r = 0.92, exactly what the shrinkage model predicts (0.91): the per-champion
  augment lift is real and stable.
- **Pick round matters, but less than one patch suggests.** Within 16.24, round deviations look like tau = 1.8 pp.
  Across patches they replicate at r = 0.32 against 0.68 predicted, so about half of that variation does not carry
  over. Calibrating on the replication gives a stable tau = 0.84 pp (K_round = 3,537 games). With it, knowing the
  round changes the best of three same-rarity offers about 7% of the time.
- **Servers agree:** champion x augment lifts on TW (arammeta) and CN (aramhex-data) correlate at r = 0.94, and agree
  in sign in every cell where both exceed 2 pp. Recommendations from one server should transfer.
- Method checks on synthetic data with known effects (tests/test_model.py): the estimators recover the true
  variances, the replication prediction matches when effects are stable, and calibration recovers the stable tau.
  These checks found two bugs that the real-data run alone would have hidden: a per-(champion, round) offset counted as
  round signal, and averaging per-cell reliabilities instead of pooling.

- **Category fit (what kind of augment, what kind of champion, what items).** Target: the champion-specific part
  of the lift (lift minus the augment's mean on other champions). Correlations: the champion's results with the
  other augments in the same Riot group 0.36, the champion's usual items 0.16, Riot's own offer weights 0.13,
  champion class 0.08, ability text 0.01. Used as a prior for small samples and tested on the previous patch's
  independent games: at 300 games it removes 34% of the estimation error versus shrinking toward 0 (29% from the
  augment's mean alone) and the best-of-3 pick matches the next patch 71% of the time instead of 62%. Once items
  and the data-driven group term are in, class and ability text add nothing. So the champion does matter, but
  what carries over is how it performs with similar augments, not what its tooltip says.
- **Curated combos agree with the data.** arammayhem.com's editorial single-augment picks sit at the 83rd
  percentile of the champion's augments ("god"), 69th ("strong") and 43rd ("trap"). This is why the multi-augment
  combos are shown as hints, labelled as not measured.

Combinations (augment x augment): defined as the joint win rate minus the additive prediction (champion base +
lift of A + lift of B), compared within the same pick round and shrunk toward the pool x pool level. Win rate,
not K/D: K/D depends on role and follows from winning. No public source has pair counts. arammeta's champion
files have an empty `sets` field, and a request for pair aggregates is drafted (not posted). Until then,
`recommend --held` shows curated combos and shared mechanics, both labelled as unmeasured.

Explicit item links the data does give: Upgrade augments, Weapon of Destiny's best item, and quest requirements
named in the descriptions (Wooglet's Witchcap: Rabadon's Deathcap + Zhonya's Hourglass; Three Sacred Treasures;
Steel Your Heart). With `--items`, held items fill the build and the empty slots use the champion's usual
items. The resulting adjustment assumes the across-champion item link also holds within a game, and is labelled
that way.

Item groups (arammeta's core pairs) are shown best first: groups with at least 15% of the most played group's
games, ordered by lift, then the rest. They used to be ordered by games, and that is wrong for 35 of 162
champions in 16.24, where the most played build wins at least 2 points less than another common one. Ashe was
the case seen in a real game: the AP build (Malignance + Imperial Mandate, 292k games) wins about 6.6 points less
than crit (Yun Tal + Runaan's, 75k games). When the most played group isn't among the builds shown, the plan
names it as "popular but weaker". Lift is observational: players who choose a build differ in more than the
build.

Enemy team (`matchup.py`, 2026-12-29). The statistics rank items across all games, whatever the enemies. Live
Client Data lists every player's champion and items, so these rules adjust the advice for this game:
- Defense: each enemy's damage type comes from its items. Once it holds two finished items, those decide; before
  that, its usual items in the data count twice and its ability text ("physical/magic damage") counts once.
  Tanks count half. If 70% of the team's damage is physical, the plan says armor, not magic resist, and drops
  magic-resist-only items from the next-item options (and the reverse for magic damage). The build's core stays: if the
  build shown has such an item, the line says to prefer armor for the other items instead. Suggestions: for a
  damage dealer, items with the resist plus its damage stat (Death's Dance, Zhonya's), and the matching boots;
  for a tank, its own resist items.
- Tanks (main class Tank, or mostly health or resist items): against two or more, a damage dealer gets items
  whose text gives percent penetration or damage based on health.
- Healing (two or more ability texts that heal, a support that heals, or two or more life-steal items held):
  against two or more, an item with Grievous Wounds, unless you hold one.
Candidates are the champion's own usual items first. Otherwise any finished item with its damage stat that
appears in Mayhem data, since Data Dragon also lists Arena-only items. The champion's damage type comes from its
held finished items, else from its best-ranked item group, not from all its usual items: popular AP Ashe would
otherwise make Ashe look like an AP champion.

Item panel in the live helper: ARAM allows buying only at the start and while dead, which the feed shows
(`gameTime`, `isDead`). The panel is up for the first 60 s, while dead, and 12 s after respawning. An augment
offer or the after-pick panel takes its place. Nothing reads the shop screen.
Held items (2026-12-31): no line names an item to buy that you hold, and every panel is redrawn when your items change.
Items are compared by name, because Data Dragon lists one item under several ids (one per mode) and Mayhem mixes them;
Archangel's Staff counts as Seraph's Embrace, and upgraded boots as the boots they came from. When a build has nothing
left to add, the best items of the champion's other builds follow, else its usual items, if they win more than average
and suit the held ones. With six finished items there is no item line, and upgrade and quest lines say that the slots
are full; the enemy lines stay, as ideas for a swap.
Stat Bonus (`stat_bonus.py`, 2026-12-31), the item that opens a Stat Anvil, is suggested only when no item line is
left, at level 9 and with its price in gold. A rule: by the LoL wiki's gold values an average silver shard is worth
about 370 of its 750 gold and a gold one about 1,100, and the chances of the tiers are unknown.

Live helper (2026-12-28). Nothing is typed during a game:
- Cards: screen pixels of the three title boxes, read with RapidOCR (recognition only, about 10 ms per card),
  fuzzy-matched to Mayhem augment names only. Full text detection (about 1 s) runs only until the layout is
  confirmed on this computer.
- Riot's Live Client Data API, checked in a real Mayhem game: `gameMode` is `KIWI` on map 12. It gives champion,
  items (Mayhem adds ids like 220013 that Data Dragon doesn't know), level, ability levels, gold and the end
  result. It has **no augment fields**, so held augments must come from the screen too (not done yet). Champion
  and item names follow the client language (Chinese here), so augment names are matched in English, Simplified
  and Traditional Chinese (CommunityDragon `cherry-augments.json` per locale).
- First real offer (NA, 2560x1440 borderless, Simplified Chinese client, Corki): **four cards**, each with a
  type tag (damage / tank / general / support). aramhex's default four-card boxes lined up with the titles, and
  OCR read all of them exactly. The NA Simplified Chinese client uses Riot's **zh_MY** names, not zh_CN
  (质变：金色 vs 质变：黄金阶); with zh_MY all six titles seen matched exactly.
- Overlay: shown with WS_EX_NOACTIVATE so it never takes focus from the game; placed right of the last card.
- Tier labels on the cards (2026-12-31): one small window per card with the tier word, never a number, on the top
  edge of the card's frame. That place was measured on the LoL wiki's picture of a three-card offer; for four cards it is
  estimated from the same card size. Every area read from the screen starts lower, so the labels never appear in what
  the OCR sees. Clicks go through them (WS_EX_LAYERED | WS_EX_TRANSPARENT). A label shows only what the current
  tick read: a card that can't be read says "not read", and the labels go when the cards do, about 2 s before the panel.
  Titles are read again when any small part of the title boxes changes, after each click, and every 3 s. (An average over
  the whole row, used before, could miss one new title among four, for the panel too.)
- Picks (2026-12-29): the feed has no augments, so a left click on a card followed by the offer closing is the
  pick; a click followed by that card changing is a reroll. Held augments feed the next recommendation (curated
  combos). Rounds: counted from offers; when started mid-game, estimated from the level (Mayhem offers at levels
  3/7/11/15, LoL wiki). The first real offer came at level 11, consistent with round 3.
- Started again in the middle of a game (`live/resume.py`, 2027-01-01): offers and picks come back from log.jsonl, only
  for certainly the same game (champion, mode, all ten champions and the moment the game started; no end logged) and
  only when every log line since its start can be read. Otherwise nothing comes back. The last offer may still be
  there whatever the log says, so the next cards decide: it goes on when two of them are in their old places, or when
  no pick was seen and the level is too low for the next offer. If an offer may have passed meanwhile, the next round is
  estimated from the level. For this the log holds the ten champion ids, no player names.
- Display: the panels rate augments with tier words (strong / good / average / weak), not win rates; the option to
  show the numbers was removed (2027-01-01). Riot: "Products cannot display win rates for Augments or Arena Mode
  items. This applies to all websites, applications and overlays." (developer.riotgames.com/docs/lol, unapproved use
  cases). It also asks developers not to publish Mayhem win rates (quoted in arammayhem.com's terms); its general
  policy says products "should not remove game decisions, but may highlight decisions that are important and give
  multiple choices"; Riot's support page lists "drawing conclusions for you during gameplay" as a concern. hexplan is
  a personal research tool; not registered with Riot. `recommend` and `show` also rate in these words, without win
  rates or lifts (2027-01-01).
- CPU: OCR runs only when two title boxes look like titles (dark card background, bright text; separates all
  real offer frames from all gameplay frames seen), plus a forced read every 3 s.
- Item and champion names in the client language from Data Dragon (zh_MY etc.), so the plan matches the shop. The
  language is the one that fits the champion names of all ten players: 74 of 173 are the same in zh_MY and zh_TW.
- Data request for augment pairs and augment x item posted to arammeta: Lanternko/arammeta#116.

Original plan, for the record:

| Phase | Work | Done when |
|---|---|---|
| 0. Probe | `hexplan probe` on your own recent games | The open questions below are answered |
| 1. Pipeline | Crawler, raw store, extraction to Parquet/DuckDB, dedupe, remake filter | 10k+ matches on one patch |
| 2. Baseline | Re-create aramhex's smoothed delta on our data | Baseline numbers per champion |
| 3. Models | (a) build + max order per (champion, augment set), with back-off; (b) augment pick model with interactions | Beats the baseline on held-out matches (log loss, calibration) |
| 4. Interface | CLI: `recommend --champion Ahri --held ... --offered a,b,c`; later maybe an overlay | Usable during a game |

## 6. Open questions (Phase 0 answers these)

1. Does match-v5 fill `playerAugment1..6` for queue 2400?
2. Is the field order the order the augments were picked? (Check against games you remember.)
3. Is there an augment-selection event in the timeline?
4. Which item ids appear in Mayhem timelines, and do 77xxxx ids need mapping to base ids?
5. Are `SKILL_LEVEL_UP` events present for every player?

## 7. Rules

- The API key is only in `.env` or `RIOT_API_KEY`; never logged or committed.
- Raw data includes other players' Riot IDs. It stays in `data/` (gitignored); extracted records keep only the puuid.
- Any in-game overlay must be checked against Riot's developer policies first.

Desktop app (0.5.0, 2026-12-29). `hexplan app`, or hexplan.exe (PyInstaller, one folder, no console), wraps the
same live loop:
- a tray icon (pystray) with status, Settings, My games, the data folder and Quit; one copy at a time (named
  mutex);
- settings in JSON, saved on every change and applied to the running loop: language override, tier labels,
  item panel, opacity, screenshots, update check, and start with Windows (a Run key, packaged app only);
- data in %LOCALAPPDATA%\hexplan for the packaged app;
- the first start runs `refresh`. Without Git it downloads arammeta's JSON over HTTPS from GitHub
  (`sources/arammeta_http.py`): the HEAD commit from the repo's `info/refs`, files from raw.githubusercontent.com
  with ETags. GitHub's API is used only for the previous patch's commit, and if it refuses, calibration is skipped;
- an update check against GitHub Releases that only tells you about a new version.
Releases: pushing a `v*` tag builds the zip in GitHub Actions and creates a draft release; `--selftest` checks the
packaged exe without opening windows.
