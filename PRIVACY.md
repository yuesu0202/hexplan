# Privacy

hexplan runs on your computer and keeps what it records there.

## What it reads

- **Screen pixels** of the League game window: the augment card titles, read with on-device OCR. Only the title
  area is captured, a few times a second, and only while the game window is in front.
- **Riot's local Live Client Data API** (`https://127.0.0.1:2999`), which the game provides for tools like this:
  your champion, items, level, game time, whether you are dead, the result, and every player's champion and
  items. It never leaves your computer.
- **Mouse clicks**, and only their position, only while augment cards are on screen (and about two seconds more,
  until hexplan is sure they are gone) and the game window is in front, to know which card you picked.

It does not read game memory, inject anything, or send keyboard or mouse input.

## What it stores (on this computer only)

In `%LOCALAPPDATA%\hexplan` for the app, or `data/` when run from source:

- `data/live/log.jsonl`: offers, picks, item panels and game results, for **My games** (`--report`). It holds
  champion, augment and item ids, not player names.
- `data/live/app.log` and `errors.log`: messages and errors.
- With **Save card screenshots** turned on: images of the card area, and one raw game-data sample per game. The
  sample contains the other players' Riot IDs, so it stays on this computer and is never uploaded.
- `settings.json`: your settings.

Delete the folder to remove all of it.

## What goes over the network

- **Statistics**, downloaded about once a patch: Data Dragon, Riot's developer site and CommunityDragon (public game
  data), AramMeta (from GitHub), arammayhem.com and Tencent's public pages. Each start also asks Data Dragon for the
  current patch, and tries a source again that was down. These are plain downloads, with no account or identifier.
- **Update check**: one request to GitHub's public API for the latest version number. You can turn it off in
  Settings.

hexplan has no analytics, no telemetry and no account, and it uploads nothing.
