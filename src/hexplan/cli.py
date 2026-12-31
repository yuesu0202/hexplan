"""Command line: `python -m hexplan <command>`; see README.md."""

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
    from .sources import arammeta, tencent

    if args.source in ("arammeta", "all"):
        commit = arammeta.sync_repo(args.data / "sources" / "arammeta-repo")
        man = arammeta.build_tables(args.data / "sources" / "arammeta-repo" / "docs" / "api",
                                    args.data / "processed" / "arammeta", commit)
        print(f"arammeta: patch {man['patch']}, {man['games']} games, commit {commit[:10]}, rows {man['rows']}"
              f"{', skipped ' + str(man['skipped_augment_rows']) if man['skipped_augment_rows'] else ''}")
        print(f"  {arammeta.ATTRIBUTION}")
    if args.source in ("arammayhem", "all"):
        from .pipeline import fetch_arammayhem
        static = load_static(args.data / "static") or download_static(args.data / "static")
        man = fetch_arammayhem(args.data, static)
        print(f"arammayhem: {man['rows']['combos']} curated combos (editorial, not measured), release {man['release']}"
              f"; {man['rows_with_unresolved']} with an augment name we could not match")
    if args.source in ("tencent", "all"):
        static = load_static(args.data / "static") or download_static(args.data / "static")
        ids = sorted(static.champions, key=int)
        print(f"tencent: fetching {len(ids)} champions (about {len(ids) * 0.5 / 60:.0f} min)...", flush=True)
        man = tencent.update(ids, args.data)
        if not man:
            print("tencent: no answer", file=sys.stderr)
            return 1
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
    enemies = []
    for q in args.enemies:
        e = find_champion(static, q)
        if not e:
            print(f"Unknown enemy champion {q!r}", file=sys.stderr)
            return 2
        enemies.append((e, []))
    print(render(cid, args.offered, args.round, static, args.data, items=args.items, held=args.held,
                 enemies=enemies))
    return 0


def _analyze(args) -> int:
    from .pipeline import analyze

    res = analyze(args.data, old_commit=args.old_commit, cn_dir=args.cn_dir, out=args.out)
    print(res["text"])
    if args.out:
        print(f"Saved to {args.out}")
    return 0


def _refresh(args) -> int:
    from .pipeline import refresh

    res = refresh(args.data, cn_dir=args.cn_dir, out=args.out, tencent=not args.skip_tencent)
    e = res["log_entry"]
    print(res["text"])
    print(f"Refresh: patch {e['patch']}{' (new patch)' if e['new_patch'] else ''}; previous "
          f"{(e['previous'] or {}).get('patch', 'not found')}; K_round {e['k_round'] and round(e['k_round'])}; "
          f"prior {e['prior']}. Logged to {args.data / 'refresh-log.jsonl'}" + (f"; report {args.out}" if args.out else ""))
    return 0


def _live(args) -> int:
    try:
        from .live import runner
    except ImportError as e:
        print(f"hexplan live needs the live extra ({e.name} is missing): uv sync --extra live", file=sys.stderr)
        return 2
    try:
        if args.image:
            return runner.read_images(args.image, args.data, champion=args.champion, rnd=args.round, items=args.items)
        if args.update:
            reason = runner.update_reason(args.data)
            if reason:
                from .pipeline import refresh

                print(f"Refreshing statistics ({reason}); this takes a few minutes...", flush=True)
                try:
                    refresh(args.data, out=args.data / "FINDINGS.md", tencent=True)
                except Exception as e:     # offline or a source is down: play with what we have, if anything
                    print(f"Refresh failed ({e.__class__.__name__}: {e}); using the statistics already here.",
                          file=sys.stderr)
            else:
                print("Statistics are up to date.", flush=True)
                try:
                    from .pipeline import retry_missing

                    retry_missing(args.data)
                except Exception as e:
                    print(f"Retry failed ({e.__class__.__name__}: {e}).", file=sys.stderr)
        if args.report:
            from .live.report import report

            print(report(args.data / "live" / "log.jsonl", args.data))
            return 0
        return runner.run(args.data, overlay=not args.no_overlay, champion=args.champion, save_frames=args.save_frames,
                          show_numbers=args.show_numbers)
    except (ImportError, RuntimeError) as e:
        print(f"hexplan live: {e}", file=sys.stderr)
        return 2


def _app(args) -> int:
    try:
        from .live import app
    except ImportError as e:
        print(f"hexplan app needs the live extra ({e.name} is missing): uv sync --extra live", file=sys.stderr)
        return 2
    return app.main(args.data)


def main(argv: list[str] | None = None) -> int:
    from . import __version__

    parser = argparse.ArgumentParser(prog="hexplan")
    parser.add_argument("--version", action="version", version=f"hexplan {__version__}")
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
    f.add_argument("source", choices=["arammeta", "arammayhem", "tencent", "all"])

    s = sub.add_parser("show", help="what the loaded data says about one champion")
    s.add_argument("champion", help='name or id, e.g. "Ahri" or 103')
    s.add_argument("--top", type=int, default=5)
    s.add_argument("--min-games", type=int, default=1000)

    rc = sub.add_parser("recommend", help="rank the offered augments and show the plan for the pick")
    rc.add_argument("champion", help='name or id, e.g. "Ahri"')
    rc.add_argument("--offered", nargs="+", required=True, help="augment names or ids (quote names with spaces)")
    rc.add_argument("--round", type=int, choices=[1, 2, 3, 4], help="pick round (1-4); compares within that round")
    rc.add_argument("--items", nargs="+", default=[], help="items you hold or plan (names or ids)")
    rc.add_argument("--held", nargs="+", default=[], help="augments you already hold (names or ids)")
    rc.add_argument("--enemies", nargs="+", default=[], help="the enemy champions, for armor vs magic resist and "
                    "items against tanks or healing")

    an = sub.add_parser("analyze", help="test whether context (pick round) helps; summary statistics only")
    an.add_argument("--old-commit", help="arammeta commit of an earlier patch, for the replication test")
    an.add_argument("--cn-dir", type=config.Path, help="aramhex lolhex/data/bundled folder, for TW vs CN")
    an.add_argument("--out", type=config.Path, help="also write the report here, e.g. docs/FINDINGS.md")

    sub.add_parser("app", help="the desktop app: tray icon, settings, the in-game panels (no console)")
    lv = sub.add_parser("live", help="during a game: read the augment cards off the screen and show the pick")
    lv.add_argument("--image", nargs="+", type=config.Path, help="test on screenshots instead of the live game")
    lv.add_argument("--champion", help="champion (for --image, or if the game's local data feed doesn't answer)")
    lv.add_argument("--round", type=int, choices=[1, 2, 3, 4], help="pick round, for --image")
    lv.add_argument("--items", nargs="+", default=[], help="items held, for --image")
    lv.add_argument("--no-overlay", action="store_true", help="print to the console instead of the game window")
    lv.add_argument("--save-frames", action="store_true", help="save card images to data/live/frames (debugging)")
    lv.add_argument("--show-numbers", action="store_true",
                    help="show win-rate points in the window, not only tier words")
    lv.add_argument("--report", action="store_true", help="summarise the games hexplan live has logged")
    lv.add_argument("--update", action="store_true",
                    help="first refresh the statistics if a new patch is out or they are old (a few minutes)")

    rf = sub.add_parser("refresh", help="per-patch routine: fetch everything, find the previous patch, analyze")
    rf.add_argument("--cn-dir", type=config.Path, help="aramhex lolhex/data/bundled folder, for TW vs CN")
    rf.add_argument("--out", type=config.Path, default=config.Path("docs/FINDINGS.md"))
    rf.add_argument("--skip-tencent", action="store_true", help="skip the 173 Tencent requests")

    args = parser.parse_args(argv)
    return {"static": _static, "probe": _probe, "diagnose": _diagnose, "fetch": _fetch,
            "show": _show, "recommend": _recommend, "analyze": _analyze, "app": _app,
            "refresh": _refresh, "live": _live}[args.command](args)
