"""Command line entry point.

    python -m showtimes scrape                 # every chain
    python -m showtimes scrape --chain vox     # one chain
    python -m showtimes scrape --dry-run       # print what was found, write nothing
    python -m showtimes build                  # data/ -> site/
    python -m showtimes fallback               # Mac job: re-scrape chains the cloud couldn't reach
"""

from __future__ import annotations

import argparse
import logging
import sys
import traceback

from . import config, store
from .scrapers import available, get_scraper

log = logging.getLogger("showtimes")


def cmd_scrape(args) -> int:
    chains = args.chain or available()
    failures = 0
    for chain in chains:
        if chain not in config.chains():
            log.error("unknown chain %s", chain)
            failures += 1
            continue
        log.info("scraping %s ...", chain)
        try:
            result = get_scraper(chain)().fetch()
            result.ran_on = args.ran_on
        except Exception as e:
            failures += 1
            log.error("%s failed: %s", chain, e)
            log.debug(traceback.format_exc())
            if not args.dry_run:
                store.log_run(chain, "error", 0, 0, f"{type(e).__name__}: {e}"[:300], args.ran_on)
            continue

        days = sorted({s.starts_at.date() for s in result.showtimes})
        span = f"{days[0]} to {days[-1]}" if days else "no dates"
        log.info("%s: %d showtimes (%s), %d coming soon, %d warnings",
                 chain, len(result.showtimes), span, len(result.coming_soon), len(result.warnings))
        for w in result.warnings[:5]:
            log.warning("  %s", w)

        if args.dry_run:
            for s in result.showtimes[:15]:
                print(f"  {s.starts_at:%a %d %b %H:%M}  {s.cinema:<28} {s.format:<9} {s.raw_title}")
            continue
        status, reason = store.save_result(result, force=args.force)
        if status != "ok":
            failures += 1
            log.warning("%s kept old data: %s", chain, reason)
    return 1 if failures and args.strict else 0


def cmd_build(args) -> int:
    from .build import build
    build(fetch_tmdb=not args.offline)
    return 0


def cmd_fallback(args) -> int:
    from .fallback import run
    return run(max_age_hours=args.max_age)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(prog="showtimes")
    p.add_argument("-v", "--verbose", action="store_true")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scrape", help="scrape cinema sites into data/raw")
    s.add_argument("--chain", action="append", help="only this chain (repeatable)")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--force", action="store_true", help="save even if the safety check fails")
    s.add_argument("--strict", action="store_true", help="exit non-zero if any chain fails")
    s.add_argument("--ran-on", default="cloud", choices=["cloud", "mac", "local"])
    s.set_defaults(func=cmd_scrape)

    b = sub.add_parser("build", help="turn data/ into the static site in site/")
    b.add_argument("--offline", action="store_true", help="skip TMDB lookups")
    b.set_defaults(func=cmd_build)

    f = sub.add_parser("fallback", help="re-scrape chains with no good run lately, then push")
    f.add_argument("--max-age", type=float, default=26)
    f.set_defaults(func=cmd_fallback)

    args = p.parse_args(argv)
    logging.basicConfig(level=logging.DEBUG if args.verbose else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
