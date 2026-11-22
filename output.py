import os
import warnings
from dataclasses import asdict
from datetime import datetime

from engine import JobFinder
from parameters import Params
from helpers import is_aggregator, host_of

warnings.filterwarnings("ignore")


def save_results(finder: JobFinder, p: Params, save_unresolved):
    """
    Saves the job links we've managed to find into a text file.

    Removes duplicate URLs and throws out aggregator links. Sorts the
    remaining results, putting high-confidence matches ahead of medium
    ones, then writes everything along with the search parameters and
    collection statistics.

    If requested, also saves jobs whose direct company links couldn't
    be verified into a separate file. Not every job cooperates.
    At least we won't lose track of the stubborn ones.

    Args:
        finder (JobFinder): Job finder instance containing collected
            results, unresolved jobs, and crawl statistics.
        p (Params): Search parameters used during the job search.
        save_unresolved (bool): Whether to save unresolved jobs in
            a separate text file.

    Returns:
        tuple[str, int, str | None]:
            - str: Name of the main results file.
            - int: Number of unique direct job links saved.
            - str | None: Name of the unresolved jobs file, or None
              if no unresolved jobs were saved.
    """
    os.makedirs("links", exist_ok=True)
    now = datetime.now()
    fname = f"links/direct_job_links_{now:%Y%m%d_%H%M%S}.txt"
    rows, seen = [], set()
    for r in finder.results:
        if r["url"] in seen or is_aggregator(host_of(r["url"])):
            continue
        seen.add(r["url"])
        rows.append(r)
    rows.sort(key=lambda r: (r["confidence"].startswith("medium"), r["company"].lower()))
    with open(fname, "w", encoding="utf-8") as f:
        f.write("# Direct Company Job Links\n")
        f.write(f"# Generated : {now:%Y-%m-%d %H:%M:%S}\n")
        f.write(f"# Jobs collected: {len(finder.pending) + len([r for r in finder.results if 'crawling' in r['confidence']])}"
                f" | Direct links found: {len(rows)} | Pages crawled: {finder.pages}\n")
        f.write("# Parameters:\n")
        for k, v in asdict(p).items():
            f.write(f"#   {k}: {v if v else 'ANY'}\n")
        f.write("#\n# FORMAT: Company | Job title | Location | Direct company job link | Confidence\n#\n")
        for r in rows:
            f.write(f"{r['company']} | {r['title']} | {r['location'] or 'n/a'} | {r['url']} | {r['confidence']}\n")
    extra = None
    if save_unresolved and finder.unresolved:
        extra = f"unresolved_jobs_{now:%Y%m%d_%H%M%S}.txt"
        with open(extra, "w", encoding="utf-8") as f:
            f.write("# Jobs whose exact company-site post could not be verified automatically\n")
            f.write("# FORMAT: Company | Job title | Location | Company website (if found)\n#\n")
            for u in finder.unresolved:
                f.write(f"{u['company']} | {u['title']} | {u['location'] or 'n/a'} | {u['site']}\n")
    return fname, len(rows), extra
