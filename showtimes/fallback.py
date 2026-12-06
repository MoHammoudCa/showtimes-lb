"""The Mac job: scrape whatever the cloud run couldn't reach, then push it.

Runs from launchd (see deploy/). Each run:
  1. git pull, so we see the cloud's latest runs.json
  2. find chains with no good scrape in the last `max_age_hours` (in practice: VOX)
  3. scrape those from here (a Lebanese connection), save, commit and push
The push triggers the GitHub workflow, which rebuilds and redeploys the site.
"""

from __future__ import annotations

import logging
import subprocess

from . import ROOT, store
from .scrapers import available, get_scraper

log = logging.getLogger("showtimes.fallback")


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=ROOT, check=check, capture_output=True, text=True)


def run(max_age_hours: float = 26) -> int:
    try:
        git("pull", "--rebase", "--autostash", "-q")
    except subprocess.CalledProcessError as e:
        log.error("git pull failed: %s", e.stderr.strip())
        return 1

    stale = store.stale_chains(available(), max_age_hours)
    if not stale:
        log.info("everything is fresh, nothing to do")
        return 0
    log.info("stale chains: %s", ", ".join(stale))

    saved = []
    for chain in stale:
        try:
            result = get_scraper(chain)().fetch()
        except Exception as e:
            log.error("%s failed from the Mac too: %s", chain, e)
            store.log_run(chain, "error", 0, 0, f"mac: {type(e).__name__}: {e}"[:300], "mac")
            continue
        result.ran_on = "mac"
        status, reason = store.save_result(result)
        log.info("%s: %d showtimes, %s %s", chain, len(result.showtimes), status, reason)
        if status == "ok":
            saved.append(chain)

    git("add", "data")
    if git("diff", "--cached", "--quiet", check=False).returncode == 0:
        log.info("no changes to push")
        return 0
    label = ", ".join(saved) or "run log"
    git("commit", "-q", "-m", f"data: {label} from mac")
    for attempt in range(2):
        try:
            git("pull", "--rebase", "-q")
            git("push", "-q")
            log.info("pushed")
            return 0
        except subprocess.CalledProcessError as e:
            log.warning("push attempt %d failed: %s", attempt + 1, e.stderr.strip())
    return 1
