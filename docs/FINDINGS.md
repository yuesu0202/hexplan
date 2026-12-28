# hexplan findings

Generated from: arammeta 16.24 (eea18a7b1f); arammeta 16.23 (0a87e1e2b, 6267636 games); aramhex-data bundled in ..\aramhex\lolhex\data\bundled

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

Data: AramMeta (https://arammeta.com/); aramhex-data (CC BY-NC 4.0).
