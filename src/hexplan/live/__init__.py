"""`hexplan live`: recommend augments during a game with no typing.

Pieces, each usable and testable on its own:

  layout   where the three augment card titles are on screen
  ocr      read a title (RapidOCR; recognition only on the known boxes, full detection to re-measure the layout)
  match    OCR text -> Mayhem augment id (fuzzy, Mayhem names only)
  capture  find the game window and grab pixels (Windows, mss)
  feed     Riot's Live Client Data API on 127.0.0.1:2999: champion, items, level, ability levels, result
  session  which pick round an offer is, rerolls, new games
  engine   the recommendation for one offer (hexplan's model, loaded once)
  overlay  a small always-on-top window with the pick and its plan
  runner   the loop that ties them together, plus `--image` to test on screenshots

Needs the `live` extra: `uv sync --extra live`.
"""
