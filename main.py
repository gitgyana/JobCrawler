import argparse
import warnings
from dataclasses import asdict

from parameters import Params, collect_params
from engine import JobFinder
from output import save_results

warnings.filterwarnings("ignore")


def main():
    """
    Gets the job search running and takes care of the whole process.

    Sets up the command-line options first. There are limits for jobs,
    pages, threads, search time, and all that. Defaults are available
    too. Good. Less time answering questions.

    Collects the user's preferences, unless --defaults was passed.
    Shows the final settings and waits for confirmation before starting.
    No point searching the wrong thing because someone missed a setting.

    Then creates the JobFinder, collects job listings, and tries to find
    their actual application links on company websites. Finally, saves
    the results and prints where they went.

    If some jobs couldn't be verified, they can be saved separately.
    Not every company makes its careers page easy to find. Honestly,
    some websites make even simple things unnecessarily difficult.

    Args:
        None

    Returns:
        None
    """
    ap = argparse.ArgumentParser(description="Find DIRECT company job-post links")
    ap.add_argument("--defaults", action="store_true", help="skip questions, use default params (India / CS-IT / Freshers)")
    ap.add_argument("--max-jobs", type=int, default=60, help="how many matching jobs to look up on company sites (default 60)")
    ap.add_argument("--max-pages", type=int, default=800, help="max pages to fetch while collecting jobs (default 800)")
    ap.add_argument("--collect-minutes", type=float, default=10, help="time limit for the collect phase (default 10)")
    ap.add_argument("--resolve-minutes", type=float, default=25, help="time limit for the company-site lookup phase (default 25)")
    ap.add_argument("--threads", type=int, default=10, help="parallel fetch threads (default 10)")
    ap.add_argument("--per-domain", type=int, default=40, help="max pages per domain while collecting (default 40)")
    ap.add_argument("--delay", type=float, default=1.0, help="seconds between hits to the same domain (default 1.0)")
    ap.add_argument("--max-depth", type=int, default=4, help="max link depth while collecting (default 4)")
    ap.add_argument("--queries", type=int, default=20, help="number of discovery search queries (default 20)")
    ap.add_argument("--save-unresolved", action="store_true", help="also save jobs whose company-site post was not found")
    a = ap.parse_args()

    p = Params() if a.defaults else collect_params()
    print("\n" + "-" * 70 + "\n FINAL PARAMETERS")
    for k, v in asdict(p).items():
        print(f"  {k:15}: {v if v else 'ANY'}")
    print("-|^_^|-" * 10)
    if not a.defaults:
        input("Press Enter to start (Ctrl+C anytime to stop and save)... ")

    finder = JobFinder(p, a)
    finder.collect()
    finder.resolve_all()
    fname, n, extra = save_results(finder, p, a.save_unresolved)
    print(f"\n[done] direct company job links: {n}")
    print(f"Saved: {fname}" + (f"\nSaved: {extra}" if extra else ""))


if __name__ == "__main__":
    main()
