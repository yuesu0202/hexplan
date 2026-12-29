"""OCR text -> Mayhem augment id.

Only Mayhem augment names are candidates (Arena shares the id space and some names), so a misread can't land on an
Arena-only augment. Rules, after lowercasing and dropping everything but letters and digits:

- exact name: accept;
- otherwise the closest name by edit similarity, if it scores >= THRESHOLD (>= SHORT_THRESHOLD for names of
  SHORT letters or fewer, where one wrong letter matters more) and the runner-up is at least MARGIN behind;
- a read shorter than the name (a long title cut off by the box edge) is compared as a fragment, if it has at
  least 60% of the name's letters.
"""

from __future__ import annotations

import re
import unicodedata

THRESHOLD = 80.0
SHORT = 6
SHORT_THRESHOLD = 90.0
CJK_THRESHOLD = 72.0      # Chinese names are 2-8 characters: one misread character in four is 75
CJK_SHORT = 3             # three characters or fewer: exact only
CJK_FRAGMENT = 95.0       # a partial Chinese read must match a piece of the name almost exactly
MARGIN = 3.0
_DROP = re.compile(r"[\W_]+")
_CJK = re.compile("[㐀-鿿豈-﫿]")
# Characters OCR confuses between simplified and traditional forms.
_VARIANTS = str.maketrans("內別戶吳眞", "内别户吴真")


def normalize(text: str) -> str:
    return _DROP.sub("", unicodedata.normalize("NFKC", text or "").translate(_VARIANTS).lower())


def is_cjk(key: str) -> bool:
    return bool(_CJK.search(key))


def is_stat_shard(text: str) -> bool:
    """Stat shard choices ("... Shard", "...碎片") appear where the augment titles are; they are not an offer."""
    k = normalize(text)
    return (len(k) >= 5 and (k.endswith("shard") or k.endswith("shards"))) or (len(k) >= 3 and k.endswith("碎片"))


class AugmentMatcher:
    def __init__(self, names: dict[str, str | list[str]]):
        """names: augment id -> display name, or a list of names in several languages (Mayhem augments only)."""
        self._ids: dict[str, list[str]] = {}
        for aid, ns in names.items():
            for name in ([ns] if isinstance(ns, str) else ns):
                k = normalize(name)
                if k and str(aid) not in self._ids.get(k, []):
                    self._ids.setdefault(k, []).append(str(aid))
        self._keys = list(self._ids)

    def __len__(self) -> int:
        return len(self._keys)

    def match(self, text: str) -> tuple[str | None, float]:
        """Best augment id for this text and its similarity (0-100), or (None, score) when unsure."""
        from rapidfuzz import fuzz, process

        k = normalize(text)
        if len(k) < (2 if is_cjk(k) else 3) or not self._keys:
            return None, 0.0
        if k in self._ids:
            return sorted(self._ids[k], key=int)[0], 100.0
        top = process.extract(k, self._keys, scorer=fuzz.ratio, limit=2)
        key, score = top[0][0], top[0][1]
        runner_up = top[1][1] if len(top) > 1 else 0.0
        frags = [x for x in self._keys if len(x) > len(k) >= max(3 if is_cjk(x) else 4, 0.6 * len(x))]
        fragment = False
        if frags:
            fk, fs, _ = process.extractOne(k, frags, scorer=fuzz.partial_ratio)
            if fs > score:
                runner_up = max(runner_up if fk != key else 0.0, score)
                key, score, fragment = fk, fs, True
        if is_cjk(key):
            need = 101.0 if len(key) <= CJK_SHORT else CJK_THRESHOLD
            if fragment:
                # A clipped Chinese title must be a near-exact piece of the name: boxes straddling two cards read
                # pieces of both titles ("片坚不"), which share two characters with unrelated names.
                need = max(need, CJK_FRAGMENT)
        else:
            need = SHORT_THRESHOLD if len(key) <= SHORT else THRESHOLD
        if score < need or score - runner_up < MARGIN:
            return None, float(score)
        return sorted(self._ids[key], key=int)[0], float(score)
