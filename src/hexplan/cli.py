"""Command line: `python -m hexplan static` and `python -m hexplan probe`."""

from __future__ import annotations

import argparse
import sys

from . import config
from .static import download_static, load_static


def _static(args) -> int:
    data = download_static(args.data / "static")
    print(f"Data Dragon {data.version}: {len(data.champions)} champions, {len(data.items)} items, "
          f"{len(data.augments)} augments; ARAM: Mayhem queue id = {data.mayhem_queue}")
    if data.mayhem_queue != config.MAYHEM_QUEUE_ID:
        print(f"WARNING: expected queue {config.MAYHEM_QUEUE_ID}; update config.MAYHEM_QUEUE_ID", file=sys.stderr)
        return 1
    return 0


def _probe(args) -> int:
    from .probe import render_markdown, run_probe
    from .riot import RiotClient

    key = config.load_api_key()
    if not key:
        print("RIOT_API_KEY is not set. Copy .env.example to .env and paste your key.", file=sys.stderr)
        return 2
    static = load_static(args.data / "static") or download_static(args.data / "static")
    report, run_dir = run_probe(RiotClient(key), static, args.riot_id, args.platform, args.matches,
                                raw_dir=args.data / "raw", out_dir=args.data / "probe")
    print(render_markdown(report))
    print(f"Saved to {run_dir}")
    return 0


def _diagnose(args) -> int:
    from .diagnose import render, run_diagnose
    from .lcu import LCU, find_lockfile, parse_lockfile
    from .riot import RiotClient

    key = config.load_api_key()
    if not key:
        print("RIOT_API_KEY is not set. Copy .env.example to .env and paste your key.", file=sys.stderr)
        return 2
    lockfile = find_lockfile(args.lockfile)
    if not lockfile:
        print("League client not found. Open the League client (log in, stay on the home screen) and retry, "
              "or pass --lockfile <League install folder>\\lockfile.", file=sys.stderr)
        return 2
    lcu = LCU(parse_lockfile(lockfile.read_text(encoding="utf-8")))
    report = run_diagnose(lcu, RiotClient(key), args.games, args.data / "lcu")
    out = args.data / "diagnose.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(report), encoding="utf-8")
    print(render(report))
    print(f"Saved to {out}")
    return 0


def _fetch(args) -> int:
    from datetime import datetime, timedelta, timezone

    from .sources import arammeta, tencent

    if args.source in ("arammeta", "all"):
        commit = arammeta.sync_repo(args.data / "sources" / "arammeta-repo")
        man = arammeta.build_tables(args.data / "sources" / "arammeta-repo" / "docs" / "api",
                                    args.data / "processed" / "arammeta", commit)
        print(f"arammeta: patch {man['patch']}, {man['games']} games, commit {commit[:10]}, rows {man['rows']}"
              f"{', skipped ' + str(man['skipped_augment_rows']) if man['skipped_augment_rows'] else ''}")
        print(f"  {arammeta.ATTRIBUTION}")
    if args.source in ("tencent", "all"):
        static = load_static(args.data / "static") or download_static(args.data / "static")
        today_cn = datetime.now(timezone(timedelta(hours=8))).strftime("%Y%m%d")
        ids = sorted(static.champions, key=int)
        print(f"tencent: fetching {len(ids)} champions (about {len(ids) * 0.5 / 60:.0f} min)...", flush=True)
        raw, failed = tencent.fetch_all(ids, args.data / "sources" / "tencent" / today_cn)
        man = tencent.build_tables(raw, args.data / "processed" / "tencent", failed)
        print(f"tencent: stats date {man['stat_date']}, {man['champions']} champions, rows {man['rows']}"
              + (f", failed {man['failed']}" if man["failed"] else ""))
    return 0


def _show(args) -> int:
    from .show import find_champion, render

    static = load_static(args.data / "static") or download_static(args.data / "static")
    cid = find_champion(static, args.champion)
    if not cid:
        print(f"Unknown champion {args.champion!r}", file=sys.stderr)
        return 2
    print(render(cid, static, args.data, top=args.top, min_games=args.min_games))
    return 0


def _recommend(args) -> int:
    from .recommend import render
    from .show import find_champion

    static = load_static(args.data / "static") or download_static(args.data / "static")
    cid = find_champion(static, args.champion)
    if not cid:
        print(f"Unknown champion {args.champion!r}", file=sys.stderr)
        return 2
    print(render(cid, args.offered, args.round, static, args.data))
    return 0


def _analyze(args) -> int:
    from dataclasses import asdict

    from . import analysis
    from .model import Model
    from .show import latest_dir
    from .sources import arammeta, read_json

    new_dir = latest_dir(args.data / "processed" / "arammeta")
    if not new_dir:
        print("No arammeta data: run `python -m hexplan fetch arammeta` first.", file=sys.stderr)
        return 2
    import json

    new = Model.load(new_dir, calibrated=False)
    sources = [f"arammeta {new_dir.name} ({read_json(new_dir / 'manifest.json').get('commit', '')[:10]})"]
    results = {"shrinkage": asdict(new.shrink)}
    if args.old_commit:
        repo = args.data / "sources" / "arammeta-repo"
        api = arammeta.snapshot(repo, args.old_commit, args.data / "sources" / f"arammeta-{args.old_commit[:10]}")
        man = arammeta.build_tables(api, args.data / "processed" / "arammeta", commit=args.old_commit)
        old = Model.load(args.data / "processed" / "arammeta" / man["patch"], calibrated=False)
        results["replication"] = rep = analysis.replication(new, old)
        sources.append(f"arammeta {man['patch']} ({args.old_commit[:10]}, {man['games']} games)")
        k_cal = rep["round_deviation"].get("k_round_calibrated")
        if k_cal:
            (new_dir / Model.CALIBRATION).write_text(json.dumps(
                {"k_round": k_cal, "old_patch": man["patch"], "old_commit": args.old_commit,
                 "observed_r": rep["round_deviation"]["observed_r"]}, indent=1), encoding="utf-8")
    results["decision_impact"] = analysis.decision_impact(Model.load(new_dir))
    if args.cn_dir:
        results["cross_server"] = analysis.cross_server(new, analysis.load_cn_lifts(args.cn_dir))
        sources.append(f"aramhex-data bundled in {args.cn_dir}")
    results["sources"] = "; ".join(sources)
    text = analysis.render(results)
    print(text)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
        print(f"Saved to {args.out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="hexplan")
    parser.add_argument("--data", type=config.Path, default=config.DATA_DIR, help="data directory (default: data)")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("static", help="download champions, items, augments and queues (no key needed)")

    p = sub.add_parser("probe", help="fetch your recent Mayhem matches and report which fields exist")
    p.add_argument("--riot-id", required=True, help='your Riot ID, e.g. "Name#NA1"')
    p.add_argument("--platform", required=True, choices=sorted(config.PLATFORM_TO_REGION))
    p.add_argument("--matches", type=int, default=5, help="how many recent matches (default 5)")

    d = sub.add_parser("diagnose", help="compare your games in the local client with what the Riot API returns")
    d.add_argument("--games", type=int, default=20, help="recent games to check (default 20)")
    d.add_argument("--lockfile", type=config.Path, default=None, help="path to the League client lockfile")

    f = sub.add_parser("fetch", help="download public Mayhem statistics and build CSV tables")
    f.add_argument("source", choices=["arammeta", "tencent", "all"])

    s = sub.add_parser("show", help="what the loaded data says about one champion")
    s.add_argument("champion", help='name or id, e.g. "Ahri" or 103')
    s.add_argument("--top", type=int, default=5)
    s.add_argument("--min-games", type=int, default=1000)

    rc = sub.add_parser("recommend", help="rank the offered augments and show the plan for the pick")
    rc.add_argument("champion", help='name or id, e.g. "Ahri"')
    rc.add_argument("--offered", nargs="+", required=True, help="augment names or ids (quote names with spaces)")
    rc.add_argument("--round", type=int, choices=[1, 2, 3, 4], help="pick round (1-4); compares within that round")

    an = sub.add_parser("analyze", help="test whether context (pick round) helps; summary statistics only")
    an.add_argument("--old-commit", help="arammeta commit of an earlier patch, for the replication test")
    an.add_argument("--cn-dir", type=config.Path, help="aramhex lolhex/data/bundled folder, for TW vs CN")
    an.add_argument("--out", type=config.Path, help="also write the report here, e.g. docs/FINDINGS.md")

    args = parser.parse_args(argv)
    return {"static": _static, "probe": _probe, "diagnose": _diagnose, "fetch": _fetch,
            "show": _show, "recommend": _recommend, "analyze": _analyze}[args.command](args)
