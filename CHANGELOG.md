# Changelog

## 0.5.0 (2026-12-30, first app build)

The first version as a Windows app: hexplan.exe, with no Python, uv or Git needed.

- **Desktop app**: a main window, like aramhex's, with the status, a **Stop / Start** button (Stop pauses the
  helper: no screen reading, no panels), and tabs for Activity, My games and Settings. Closing it keeps hexplan
  in the tray; opening hexplan.exe again brings the window back; **Quit hexplan** stops it. Only one copy runs at
  a time.
- **Settings** save as soon as you change them:
  - panel language (follows the game client, or English / 简体中文 / 繁體中文);
  - win-rate numbers instead of tiers;
  - the item panel;
  - panel opacity;
  - troubleshooting screenshots;
  - update checks;
  - start with Windows.
- **First start** downloads the statistics (a few minutes) into `%LOCALAPPDATA%\hexplan`. Later starts refresh
  them when a new patch is out.
- **Update check**: says when a newer version is on GitHub Releases and opens the page. It never installs
  anything by itself.
- **Item panel** while you can buy (at the start, while dead, just after respawning): the next items for what
  you hold and your augments, plus lines for this enemy team:
  - armor vs magic resist;
  - penetration or health-based damage against tanks;
  - Grievous Wounds against healing.
- **Item pictures** under each item line in the panels, in the same order as the names, so items can be found
  in the shop by sight (NA's Chinese client uses Malaysian Chinese names). Downloaded once per patch, 1-2 MB.
- **Item builds ranked by win rate**, not by how often they're played, and the popular build named when it wins
  clearly less (Ashe's AP build).
- **Augment cards**:
  - the item each augment calls for, on its card;
  - "Picked: X" with that augment's plan;
  - offers that come back after a death are no longer counted as picks;
  - stat anvils are ignored.
- **Champion recognized from its Chinese name** too: on NA's Chinese client one game (Seraphine) went without
  any advice because only English names were compared.

## 0.1.0

Research version, run from source: `hexplan recommend`, `hexplan live` (screen reading, overlay, game log),
`hexplan refresh`.
