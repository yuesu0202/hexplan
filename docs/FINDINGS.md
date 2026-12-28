# hexplan findings

Generated from: arammeta 16.24 (2e615ff539); arammeta 16.23 (0a87e1e2b, 6267636 games); arammayhem combos (662); aramhex-data bundled in ..\aramhex\lolhex\data\bundled

## Shrinkage estimated from the data (16.24, TW)
- Augment lift: tau = 3.08 pp, K_aug = 263 games (23534 cells). aramhex uses a fixed k = 300.
- Pick-round deviation: tau = 1.81 pp, K_round = 764 games (86704 cells).

## Replication: 16.23 -> 16.24 (cells with >= 300 games in both)
- Overall lift: r = 0.92 observed vs 0.91 predicted (22718 cells)
- Round deviation: r = 0.32 observed vs 0.68 predicted (68273 cells)
- Calibrated on this replication: stable round tau = 0.84 pp, K_round = 3537 games (used by `recommend`)

## Decision impact (20000 random 3-augment offers, same rarity, >= 1000 games, K_round = 3537)
- Best pick changes when the round is known: round 1 7.1%, round 2 6.6%, round 3 6.2%, round 4 7.1%
- When it changes, the new pick scores 0.33 pp higher on average (by the round model itself, so this is not an independent test)

## Cross-server: TW (arammeta) vs CN (aramhex-data), cells with >= 1000 games each
- Champion x augment lift: r = 0.94 (19689 cells)
- Same sign when both lifts exceed 2 pp: 1.00 (7979 cells)

## Category fit: what explains an augment being better on one champion than on others
Correlation with the champion-specific part of the lift (lift minus the augment's mean on other champions), cells with >= 1000 games:
- champion kit (passive + abilities text): r = 0.01
- champion class and range (Riot tags): r = 0.08
- champion's usual items: r = 0.16
- Riot's offer weight for the augment's groups: r = 0.13
- champion's results with the other augments in the same Riot groups (leave-one-out): r = 0.36

Small samples, tested against 16.23 (independent games): 13831 cells with >= 3000 games are cut down to n games, then each estimator predicts the old patch's lift. Cells: share of the estimation error removed versus shrinking toward 0 / how often the best of 3 same-rarity offers matches the old patch's best.

| games | toward 0 (before) | toward the augment's mean on other champions | toward augment mean + category fit | toward augment mean + champion/item fit only |
|---|---|---|---|---|
| 100 | 0% / 52% | 36% / 67% | 42% / 68% | 37% / 67% |
| 300 | 0% / 62% | 29% / 70% | 34% / 71% | 29% / 70% |
| 1000 | 0% / 73% | 16% / 76% | 19% / 76% | 17% / 76% |

Naturally thin cells (< 1500 games in the new patch, >= 2000 in 16.23): 586 cells. Error removed versus toward 0: augment 4%, category 7%, category_text_only 3%; same pick: zero 66%, augment 69%, category 68%, category_text_only 69%
- `recommend` shrinks toward: toward augment mean + category fit (K = 663 games); coefficients: kit -0.003, class +0.000, items +0.015, pool_weight +0.001, pool_data +0.921

## Curated combos (arammayhem.com, editorial, not measured) against the measured lift
Single-augment combos: mean percentile of the augment's lift among the champion's augments of the same rarity (50th = typical), and mean lift:
- god: 83rd percentile, +3.9 pp (52 combos)
- strong: 69th percentile, +1.1 pp (92 combos)
- blackTech: 56th percentile, +0.0 pp (19 combos)
- entertainment: 54th percentile, -0.1 pp (15 combos)
- (none): 54th percentile, -0.3 pp (28 combos)
- trap: 43rd percentile, -1.4 pp (17 combos)
- bug: 36th percentile, -1.4 pp (2 combos)
- 340 of 662 combos have 2+ augments. Their synergy cannot be measured with public data (no pair counts), so `recommend --held` shows them as unverified hints.

Data: AramMeta (https://arammeta.com/?ref=hexplan); aramhex-data (CC BY-NC 4.0); curated combos: Data: arammayhem.com (https://arammayhem.com/data/, CC BY 4.0).
