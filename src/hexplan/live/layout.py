"""Where the augment card titles are on screen.

The game draws the augment cards scaled with the window height and centred horizontally, so each title box is
fixed in units of the window height, measured from the window's centre line. That makes one layout work for any
resolution and aspect ratio.

The default comes from aramhex's calibration (Chinese client, 4K, 16:9; github.com/czgreat/aramhex, MIT,
lolhex/vision/detector.py DEFAULT_BOXES). hexplan re-measures it the first time full text detection finds three
augment names in a row and saves the result (data/live/layout.json), so a different client corrects itself.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

from ..sources import write_json

Box = tuple[int, int, int, int]       # x0, y0, x1, y1 in pixels

_REF_AR = 16 / 9
_REF = [(0.2309, 0.3869, 0.3923, 0.4335), (0.4231, 0.3869, 0.5845, 0.4335), (0.6152, 0.3869, 0.7767, 0.4335)]

# Tier label: a strip on the top edge of the card's frame, between the screen above the card and its icon. Measured on
# the LoL wiki's picture of a three-card offer (its card spacing matches _REF), in units of the window height, up from
# the middle of the title: card top edge 0.242, inside of the frame 0.222, top of the icon 0.198.
LABEL_UP, LABEL_W, LABEL_H = 0.242, 0.19, 0.032


@dataclass(frozen=True)
class Layout:
    spacing: float          # distance between card centres / window height
    half_width: float       # half the title box width / window height
    y0: float               # title box top / window height
    y1: float               # title box bottom / window height
    centre: float = 0.0     # middle of the card row minus the window centre, / window height
    source: str = "default (aramhex calibration)"
    confirmed: bool = False   # True once real augment titles were read at these boxes

    def boxes(self, width: int, height: int, count: int = 3) -> list[Box]:
        mid = width / 2 + self.centre * height
        half = min(self.half_width, self.spacing / 2) * height
        out = []
        for i in range(count):
            cx = mid + (i - (count - 1) / 2) * self.spacing * height
            out.append((max(0, round(cx - half)), round(self.y0 * height),
                        min(width, round(cx + half)), round(self.y1 * height)))
        return out

    def label_boxes(self, width: int, height: int, count: int = 3) -> list[Box | None]:
        """Where each card's tier label goes; None for a card whose label would not be fully on screen."""
        k = self.spacing / DEFAULT.spacing            # cards drawn smaller or bigger than usual
        half, h = LABEL_W * k * height / 2, LABEL_H * k * height
        top = ((self.y0 + self.y1) / 2 - LABEL_UP * k) * height - h / 2
        out: list[Box | None] = []
        for i in range(count):
            cx = width / 2 + (self.centre + (i - (count - 1) / 2) * self.spacing) * height
            box = (round(cx - half), round(top), round(cx + half), round(top + h))
            out.append(box if box[0] >= 0 and box[1] >= 0 and box[2] <= width else None)
        return out

    def band(self, width: int, height: int, count: int = 4, pad: float = 0.10) -> Box:
        """Region for full text detection: wide enough for four cards, with room above and below."""
        mid = width / 2 + self.centre * height
        span = ((count - 1) / 2 * self.spacing + self.half_width + 0.06) * height
        return (max(0, round(mid - span)), max(0, round((self.y0 - pad) * height)),
                min(width, round(mid + span)), min(height, round((self.y1 + pad) * height)))


def _default() -> Layout:
    centres = [(b[0] + b[2]) / 2 for b in _REF]
    return Layout(spacing=(centres[2] - centres[0]) / 2 * _REF_AR,
                  half_width=(_REF[0][2] - _REF[0][0]) / 2 * _REF_AR,
                  y0=_REF[0][1], y1=_REF[0][3])


DEFAULT = _default()


def from_text_boxes(boxes: list[Box], width: int, height: int, base: Layout = DEFAULT) -> Layout | None:
    """Three title text boxes read left to right (pixels) -> a measured layout. Text boxes are as wide as the text,
    not the title area, so only the centres are measured; widths and box height keep the base proportions."""
    if len(boxes) < 3 or height <= 0:
        return None
    centres = [(b[0] + b[2]) / 2 for b in boxes]
    gaps = [b - a for a, b in zip(centres, centres[1:])]
    if min(gaps) <= 0 or max(gaps) - min(gaps) > 0.03 * height:
        return None
    spacing = sum(gaps) / len(gaps) / height
    if not 0.20 <= spacing <= 0.50:
        return None
    yc = sum((b[1] + b[3]) / 2 for b in boxes) / len(boxes) / height
    half_h = (base.y1 - base.y0) / 2
    scale = spacing / base.spacing
    return Layout(spacing=spacing, half_width=base.half_width * scale, y0=yc - half_h * scale,
                  y1=yc + half_h * scale, centre=(sum(centres) / len(centres) - width / 2) / height,
                  source=f"measured on a {width}x{height} window", confirmed=True)


def load(path: Path) -> Layout:
    try:
        layout = Layout(**json.loads(path.read_text(encoding="utf-8")))
        layout.boxes(1920, 1080)         # raises if a number is missing
        return layout
    except (OSError, ValueError, TypeError):
        return DEFAULT


def save(layout: Layout, path: Path) -> None:
    write_json(path, asdict(layout))
