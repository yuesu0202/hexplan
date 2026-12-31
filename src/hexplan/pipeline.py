"""`hexplan analyze` and `hexplan refresh`.

refresh = the per-patch routine: static data -> fetch every source -> find arammeta's last snapshot of the previous
patch -> analyze (replication, round calibration, category fit, curated combos, TW vs CN) -> docs/FINDINGS.md and the
calibration files `recommend` reads -> one line in data/refresh-log.jsonl.
"""

from __future__ import annotations

import json
import threading
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from . import analysis, paths
from .category import CategoryData, Features, evaluate
from .model import Model
from .show import latest_dir
from .sources import RETRY, arammayhem, arammeta, mark, read_json

CATEGORY_FILE = "category.json"


def analyze(data: Path, old_commit: str | None = None, cn_dir: Path | None = None, out: Path | None = None,
            log=print, old_api: Path | None = None) -> dict:
    """old_api: the previous patch's snapshot already downloaded (arammeta_http.snapshot); else it is read from
    the git clone at old_commit."""
    from .static import load_static, download_static

    new_dir = latest_dir(data / "processed" / "arammeta")
    if not new_dir:
        raise SystemExit("No arammeta data: run `python -m hexplan fetch arammeta` first.")
    static = load_static(data / "static") or download_static(data / "static")
    new = Model.load(new_dir, calibrated=False)
    new_man = read_json(new_dir / "manifest.json")
    sources = [f"arammeta {new_dir.name} ({new_man.get('commit', '')[:10]})"]
    results = {"shrinkage": asdict(new.shrink), "new_patch": new_dir.name}
    old = None
    if old_commit:
        if old_api is not None:
            api = old_api
        else:
            repo = data / "sources" / "arammeta-repo"
            api = arammeta.snapshot(repo, old_commit, data / "sources" / f"arammeta-{old_commit[:10]}")
        man = arammeta.build_tables(api, data / "processed" / "arammeta", commit=old_commit)
        old = Model.load(data / "processed" / "arammeta" / man["patch"], calibrated=False)
        results["old_patch"] = man["patch"]
        results["replication"] = rep = analysis.replication(new, old)
        sources.append(f"arammeta {man['patch']} ({old_commit[:10]}, {man['games']} games)")
        k_cal = rep["round_deviation"].get("k_round_calibrated")
        if k_cal:
            (new_dir / Model.CALIBRATION).write_text(json.dumps(
                {"k_round": k_cal, "old_patch": man["patch"], "old_commit": old_commit,
                 "observed_r": rep["round_deviation"]["observed_r"]}, indent=1), encoding="utf-8")
        log("replication and round calibration done")
    results["decision_impact"] = analysis.decision_impact(Model.load(new_dir))
    cat = CategoryData.load(new_dir)
    if cat.pools and old is not None:
        feats = Features(new, static, cat)
        ev = evaluate(feats, old)
        sim300 = (ev.get("simulated") or {}).get(300, {}).get("error_removed_vs_zero", {})
        name = "category" if sim300.get("category", 0) >= sim300.get("augment", 0) else "augment"
        if sim300.get(name, 0) > 0:
            used = {"name": name, "beta": ev["fits"][name]["beta"], "k": ev["fits"][name]["k"],
                    "tested_against": results["old_patch"], "error_removed_at_300_games": sim300[name]}
            (new_dir / CATEGORY_FILE).write_text(json.dumps(used, indent=1), encoding="utf-8")
            ev["used"] = used
        results["category"] = ev
        log("category fit done")
    combos = arammayhem.load_combos(latest_dir(data / "processed" / "arammayhem"))
    if combos:
        results["curated"] = analysis.curated_check(new, combos)
        sources.append(f"arammayhem combos ({len(combos)})")
    if cn_dir:
        results["cross_server"] = analysis.cross_server(new, analysis.load_cn_lifts(cn_dir))
        sources.append(f"aramhex-data bundled in {cn_dir}")
    results["sources"] = "; ".join(sources)
    text = analysis.render(results)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8")
    results["text"] = text
    return results


def fetch_arammayhem(data: Path, static) -> dict:
    am = latest_dir(data / "processed" / "arammeta")
    prefer: dict[str, set[str]] = {}
    if am:
        from .sources import read_csv
        for r in read_csv(am / "champion_augments.csv"):
            prefer.setdefault(r["champion_id"], set()).add(r["augment_id"])
    raw = arammayhem.fetch(data / "sources" / "arammayhem")
    return arammayhem.build_tables(raw, data / "processed" / "arammayhem", static, prefer)


def try_arammayhem(data: Path, static, log) -> dict | None:
    """The curated combos are an extra: without them (or with the last ones) everything else still works."""
    unfinished = data / "processed" / "arammayhem" / RETRY
    mark(unfinished)
    try:
        man = fetch_arammayhem(data, static)
    except Exception as e:
        log(f"arammayhem: failed ({e.__class__.__name__}: {e}); continuing without new combos")
        return None
    unfinished.unlink(missing_ok=True)
    log(f"arammayhem: {man['rows']['combos']} curated combos ({man['release']})")
    return man


def _tencent_line(man: dict | None) -> str:
    if not man:
        return "tencent: no answer; no skill orders until it can be reached"
    return (f"tencent: stats date {man['stat_date']}, {man['champions']} champions"
            + (f", {len(man['failed'])} not updated" if man["failed"] else ""))


def retry_missing(data: Path, log=print) -> None:
    """Fetch only what the last refresh could not get: Tencent champions without current data, and the curated
    combos. Reads a few local files when nothing is missing."""
    from .sources import tencent as tc
    from .static import load_static

    _, man, champions = tc.current_tables(data / "processed" / "tencent")
    everything = not champions or (data / "processed" / "tencent" / RETRY).is_file()
    combos = data / "processed" / "arammayhem"
    no_combos = latest_dir(combos) is None or (combos / RETRY).is_file()
    if not (everything or man.get("failed") or no_combos):
        return
    static = load_static(data / "static")
    if everything or man.get("failed"):
        log(_tencent_line(tc.update(sorted(static.champions, key=int), data,
                                    only=None if everything else man["failed"])))
    if no_combos:                      # used from the next start: the live helper loads them once
        try_arammayhem(data, static, log)


def retry_in_background(data: Path, log=print) -> None:
    """retry_missing() without holding up the start: a source that is down can take minutes to give up on."""
    def work():
        try:
            retry_missing(data, log=log)
        except Exception as e:
            log(f"Retry failed: {e.__class__.__name__}: {e}")

    threading.Thread(target=work, name="hexplan-retry", daemon=True).start()


def refresh(data: Path, cn_dir: Path | None = None, out: Path | None = None, tencent: bool = True,
            log=print) -> dict:
    from .sources import tencent as tc
    from .static import download_static

    import shutil

    from .sources import arammeta_http

    started = datetime.now(timezone.utc).isoformat(timespec="seconds")
    before = latest_dir(data / "processed" / "arammeta")
    static = download_static(data / "static")
    log(f"static: Data Dragon {static.version}, {len(static.augments)} augments")
    # From source, a Git clone (it keeps the history for comparisons across patches). The packaged app always uses
    # HTTPS: it can't count on the user's Git, and Git failing half way must not cost the first download.
    use_git = shutil.which("git") is not None and not paths.frozen()
    repo = data / "sources" / "arammeta-repo"
    if use_git:
        try:
            commit = arammeta.sync_repo(repo)
            api_dir = repo / "docs" / "api"
        except Exception as e:
            log(f"arammeta: git failed ({e.__class__.__name__}: {e}); downloading over HTTPS instead")
            use_git = False
    if not use_git:
        api_dir = data / "sources" / "arammeta-api"
        commit = arammeta_http.fetch(api_dir)
    man = arammeta.build_tables(api_dir, data / "processed" / "arammeta", commit)
    log(f"arammeta: patch {man['patch']}, {man['games']} games, commit {commit[:10]}")
    am_man = try_arammayhem(data, static, log)
    tc_man = None
    if tencent:
        try:
            tc_man = tc.update(sorted(static.champions, key=int), data)
            log(_tencent_line(tc_man))
        except Exception as e:
            log(f"tencent: failed ({e.__class__.__name__}: {e}); continuing with the last skill orders, if any")
    old_api = None
    if use_git:
        try:
            prev = arammeta.previous_patch_commit(repo, man["patch"])
        except Exception as e:                       # only the comparison needs it: skip, don't fail
            log(f"previous patch: git failed ({e.__class__.__name__}: {e})")
            prev = None
    else:
        try:
            prev = arammeta_http.previous_patch_commit(man["patch"])
            if prev:
                old_api = arammeta_http.snapshot(prev[0], data / "sources" / f"arammeta-{prev[0][:10]}")
        except Exception as e:                       # the same over HTTPS
            log(f"previous patch: download failed ({e.__class__.__name__}: {e})")
            prev = None
    if prev:
        log(f"previous patch {prev[1]}: last arammeta snapshot {prev[0][:10]}")
    else:
        log("previous patch: not found in the fetched history; skipping replication and calibration")
    results = analyze(data, old_commit=prev[0] if prev else None, cn_dir=cn_dir, out=out, log=log, old_api=old_api)
    entry = {"started": started, "patch": man["patch"], "commit": commit, "games": man["games"],
             "new_patch": bool(before is None or before.name != man["patch"]),
             "previous": {"patch": prev[1], "commit": prev[0]} if prev else None,
             "static_version": static.version, "arammayhem_release": am_man["release"] if am_man else None,
             "tencent_date": tc_man["stat_date"] if tc_man else None,
             "k_round": json.loads((data / "processed" / "arammeta" / man["patch"] / Model.CALIBRATION)
                                   .read_text(encoding="utf-8")).get("k_round")
             if (data / "processed" / "arammeta" / man["patch"] / Model.CALIBRATION).is_file() else None,
             "prior": (results.get("category") or {}).get("used", {}).get("name")}
    with open(data / "refresh-log.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    results["log_entry"] = entry
    return results
