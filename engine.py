import base64
import heapq
import itertools
import random
import re
import sys
import threading
import time
import warnings
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from urllib.parse import urljoin, urlparse, parse_qs, quote_plus, urldefrag
from urllib.robotparser import RobotFileParser

from options import LOCATION_ALIASES, EXP_SYNONYMS, POSTED_WITHIN
from domain import (SEARCH_PEPPERS, REJECTED_PEPPERS, FORM_HOSTS, SHORTENERS, BAD_EXT, CLOSED_PHRASES, URL_HINTS,
                    ATS_PATTERNS, CAREER_HINTS, SEED_SOURCES_INDIA, SEED_SOURCES_GLOBAL)
from helpers import edu_terms, has_term, parse_date, host_of, is_crawl_blocked, is_company_url, ats_evidence, core_tokens, short_title, title_sim, is_aggregator, clean_company, is_ats, company_match, base_domain, compact, role_terms
from parameters import Params, build_queries
from extraction import extract_jobs
from pepper import (JUNK_PATH, build_pepper_queries, harvest_listing_jobs, loose_title_match, looks_job_specific,
                    looks_like_detail, pepper_base_set, plan_searches, rank_of)

try:
    import requests
    from bs4 import BeautifulSoup
except ImportError:
    sys.exit("Missing dependencies. Run:  pip install requests beautifulsoup4")

warnings.filterwarnings("ignore")


# Identify the crawler honestly so websites know who's making the request.
UA = "Mozilla/5.0 (compatible; DirectJobLinkBot/2.0; personal job research; respects robots.txt)"
# Reuse these headers for every request. No need to rebuild them each time.
HEADERS = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9"}
# Maximum HTML size to read (1.5 MB). No need to swallow an entire website.
MAX_BYTES = 1_500_000
# Maximum URLs allowed in the queue. Keep things under control.
MAX_QUEUE = 200_000
# Minimum title similarity (85%) required to accept a job title match. Close enough isn't always the same job.
MIN_TITLE_SIM = 0.85
# Give pepper sites 3x the normal crawl allowance. They're here for job listings, so let them contribute more.
PEPPER_DOMAIN_FACTOR = 3


class JobFinder:
    def __init__(self, p: Params, a):
        """
        Sets up the job finder and gets everything ready for the search.

        Stores the user's filters and runtime settings, sets collection
        deadlines, initializes locks, queues, caches, and tracking sets.
        Also prepares URL search terms from the selected job roles and
        builds the filters.

        Also works out which domains count as peppers and how confident
        a result has to be before it makes it into the output.

        Quite a few things to keep track of. Better to get them organized
        before the actual work starts.

        Args:
            p (Params): User's job search preferences.
            a (argparse.Namespace): Runtime arguments containing job limits,
                thread count, and collection duration. Optional extras:
                pepper_queries (int, default 6) and min_confidence
                ("low", "medium" or "high", default "medium").

        Returns:
            None
        """
        self.p, self.a = p, a
        self.max_jobs = a.max_jobs
        self.threads = a.threads
        self.collect_deadline = time.time() + a.collect_minutes * 60
        self.resolve_deadline = None
        self.lock = threading.Lock()
        self.search_lock = threading.Lock()
        self.queue, self.counter = [], itertools.count()
        self.seen, self.domain_count = set(), defaultdict(int)
        self.robots, self.next_ok = {}, {}
        self.pages = 0
        self.jobs_seen, self.pending, self.results, self.unresolved = set(), [], [], []
        self.search_cache, self.company_cache, self.company_locks, self.ats_cache = {}, {}, {}, {}
        self.url_terms = [x.replace(" ", "-") for r in p.roles for x in role_terms(r) if len(x) > 5][:12]
        self.pepper_bases = pepper_base_set()
        self.min_rank = {"low": 1, "medium": 2, "high": 3}.get(getattr(a, "min_confidence", "medium"), 2)
        self._build_filters()


    # SECTION: job filters


    def _build_filters(self):
        """
        Prepares all the search and matching filters from the user's preferences.

        Collects role terms, expands location names using their aliases,
        and prepares keyword groups for experience, skills, education,
        job type, work mode, and extra keywords.

        Also decides how many optional filters a job must satisfy and
        how old a posting can be. Better to set the rules once than keep
        figuring them out for every job.

        Args:
            self: Current job finder instance.

        Returns:
            None
        """
        p = self.p
        self.role_terms = [t for r in p.roles for t in role_terms(r)]
        locs = p.cities + p.states
        terms = []
        for l in locs:
            terms += LOCATION_ALIASES.get(l.lower(), [l.lower()])
        self.loc_terms = terms or [p.country.lower()]
        self.country_wide = not locs
        self.country_codes = {"india": ("in", "ind", "india")}.get(p.country.lower(), (p.country.lower(),))
        opt = {}
        et = [t for e in p.experience for t in EXP_SYNONYMS.get(e, [e.lower()])]
        if et:
            opt["experience"] = et
        if p.skills:
            opt["skills"] = [s.lower() for s in p.skills]
        if p.education:
            opt["education"] = [t for e in p.education for t in edu_terms(e)]
        if p.job_types:
            opt["jobtype"] = [x for j in p.job_types for x in (j.lower(), j.lower().replace("-", " "))]
        if p.work_modes:
            wm = []
            for w in p.work_modes:
                wm += ["remote", "work from home", "wfh"] if "home" in w.lower() or w.lower() == "remote" else [w.lower()]
            opt["workmode"] = wm
        if p.extra_keywords:
            opt["extra"] = [k.lower() for k in p.extra_keywords]
        self.opt_groups = opt
        self.opt_needed = max(1, len(opt) // 2) if opt else 0
        self.max_age = POSTED_WITHIN.get(p.posted_within, ("", 0))[1]

    def job_matches(self, job):
        """
        Checks whether a job is worth keeping.

        First checks if the title matches one of the selected roles. Then
        throws out expired jobs and postings that are too old.

        After that, checks the location and makes sure the job satisfies
        enough of the optional filters like experience, skills, education,
        and work mode.

        If it doesn't meet the requirements, it's out. No need to waste
        time looking at jobs that clearly aren't a match.

        Args:
            job (dict): Job listing containing title, company, location,
                country, employment type, description, and posting dates.

        Returns:
            bool: True if the job passes all required checks, False otherwise.
        """
        title_l = job["title"].lower()
        if self.role_terms and not any(has_term(title_l, t) for t in self.role_terms):
            return False
        vt = parse_date(job["valid_through"])
        if vt and vt < datetime.now() - timedelta(days=1):
            return False
        pd = parse_date(job["posted"])
        if self.max_age and pd and (datetime.now() - pd).days > self.max_age + 1:
            return False
        blob = " ".join([job["title"], job["company"], job["location"], job["emp_type"], job["desc"]]).lower()
        loc = (job["location"] + " " + job["country"]).lower()
        if loc.strip():
            ok = any(t in loc for t in self.loc_terms)
            if not ok and self.country_wide:
                ok = job["country"].strip().lower() in self.country_codes
            if not ok and "remote" in loc and any("remote" in t for t in self.loc_terms):
                ok = True
        else:
            ok = any(t in blob for t in self.loc_terms)
        if not ok:
            return False
        if self.opt_needed:
            hit = sum(1 for terms in self.opt_groups.values() if any(has_term(blob, t) for t in terms))
            if hit < self.opt_needed:
                return False
        return True


    # SECTION: queue


    def _is_pepper_host(self, host):
        """
        Checks whether a host belongs to one of the pepper sites.

        Args:
            host (str): Hostname to check.

        Returns:
            bool: True if its base domain is a pepper.
        """
        return base_domain(host) in self.pepper_bases

    def enqueue(self, url, depth, prio):
        """
        Adds a URL to the search queue if it's worth visiting.

        Cleans up the URL, checks whether it's a valid HTTP link, and
        throws out unwanted file types, duplicates, and domains that have
        already reached their crawl limit.

        Pepper sites get two adjustments. Their policy pages (privacy,
        terms, guides, tools) are skipped because no job lives there, and
        their page budget is larger because listing sites are exactly
        where the jobs are.

        If everything looks fine, adds it to the priority queue.
        Higher priority URLs go first. At least the queue knows what
        deserves attention.

        Args:
            url (str): URL to add to the queue.
            depth (int): Current crawl depth of the URL.
            prio (float): Priority assigned to the URL.

        Returns:
            None
        """
        url, _ = urldefrag(url.strip())
        pr = urlparse(url)
        if pr.scheme not in ("http", "https") or not pr.netloc or pr.path.lower().endswith(BAD_EXT):
            return
        if url in self.seen or len(self.queue) > MAX_QUEUE:
            return
        h = host_of(url)
        if is_crawl_blocked(h):
            return
        pepper = self._is_pepper_host(h)
        if pepper and JUNK_PATH.search(pr.path.lower()):
            return
        cap = self.a.per_domain * (PEPPER_DOMAIN_FACTOR if pepper else 1)
        if self.domain_count[h] >= cap:
            return
        self.seen.add(url)
        self.domain_count[h] += 1
        heapq.heappush(self.queue, (-prio, next(self.counter), url, depth))


    # SECTION: network


    def robots_ok(self, url):
        """
        Checks whether we're allowed to crawl a URL.

        Looks for the website's robots.txt file and checks its crawling
        rules for our user agent. Caches the rules so we don't keep asking
        the same website the same question.

        If access is explicitly denied, we stay out. If the file can't be
        reached or the server doesn't provide one, we allow crawling.
        No need to knock on the same door every time.

        Args:
            url (str): URL whose crawling permission needs to be checked.

        Returns:
            bool: True if crawling is allowed, False if robots.txt blocks it.
        """
        p = urlparse(url)
        base = f"{p.scheme}://{p.netloc}"
        with self.lock:
            rp = self.robots.get(base)
        if rp is None:
            rp = RobotFileParser()
            try:
                r = requests.get(base + "/robots.txt", headers=HEADERS, timeout=6)
                if r.status_code == 200:
                    rp.parse(r.text.splitlines())
                elif r.status_code in (401, 403):
                    rp.disallow_all = True
                else:
                    rp.allow_all = True
            except Exception:
                rp.allow_all = True
            with self.lock:
                self.robots[base] = rp
        return rp.can_fetch(UA, url)

    def polite_wait(self, host):
        """
        Makes sure we don't keep hammering the same website.

        Checks how long we need to wait before making another request
        to the given host. Updates the next allowed request time and
        sleeps if there's still time left.

        One request at a time. The website has other things to do too.
        No need to behave like a nuisance.

        Args:
            host (str): Hostname to apply the request delay to.

        Returns:
            None
        """
        with self.lock:
            now = time.time()
            wait = max(0.0, self.next_ok.get(host, 0) - now)
            self.next_ok[host] = now + wait + self.a.delay
        if wait:
            time.sleep(wait)

    def get_html(self, url):
        """
        Fetches the HTML of a webpage without bothering the website too much.

        Checks robots.txt first, waits if necessary, then sends the request.
        Only accepts successful HTML responses and reads up to MAX_BYTES.
        Also follows redirects and returns the final URL.

        If anything goes wrong, returns None and moves on. No point
        arguing with a website that doesn't want to respond.

        Args:
            url (str): URL of the webpage to fetch.

        Returns:
            tuple[str | None, str]:
                - str | None: Page HTML, or None if fetching fails.
                - str: Final URL after redirects, or the original URL
                if the request fails.
        """
        try:
            if not self.robots_ok(url):
                return None, url
            self.polite_wait(host_of(url))
            r = requests.get(url, headers=HEADERS, timeout=10, stream=True, allow_redirects=True)
            try:
                if r.status_code != 200 or "html" not in r.headers.get("Content-Type", "").lower():
                    return None, url
                chunks, size = [], 0
                for ch in r.iter_content(65536):
                    chunks.append(ch)
                    size += len(ch)
                    if size > MAX_BYTES:
                        break
                return b"".join(chunks).decode(r.encoding or "utf-8", errors="ignore"), r.url
            finally:
                r.close()
        except Exception:
            return None, url


    # SECTION: search engines (serialised + cached)


    def search(self, q, df="", pepper=""):
        """
        Searches the web for URLs matching the given query.

        Checks the cache first. If the query has already been searched,
        returns the saved results instead of doing the same work twice.
        Otherwise, tries DuckDuckGo first and falls back to Bing if it
        fails to find anything useful.

        When a pepper is given, the search is restricted to that site
        with a site: operator. The cache key includes it, so the same
        query on two different sites doesn't get mixed up.

        Adds a short random delay between searches. No need to rush.
        It's a search, not a race. Besides, making too many requests
        too quickly is just asking for trouble.

        Args:
            q (str): Search query.
            df (str, optional): Date filter passed to DuckDuckGo.
                Defaults to an empty string.
            pepper (str, optional): Domain to restrict the search to.
                Defaults to an empty string, which means the whole web.

        Returns:
            list[str]: URLs found by the search engines. Returns an
                empty list if neither engine produces results.
        """
        key = (q, df, pepper)
        with self.lock:
            if key in self.search_cache:
                return self.search_cache[key]
        with self.search_lock:
            time.sleep(random.uniform(1.0, 2.2))
            urls = self._ddg(q, df, pepper) or self._bing(q, pepper)
        with self.lock:
            self.search_cache[key] = urls
        return urls


    def _ddg(self, q, df, pepperQuery='', pepperType='site'):
        """
        Searches DuckDuckGo for matching URLs.

        Builds the search URL, applies the date filter if one is provided,
        and extracts result links from the returned HTML.

        Handles redirected URLs and protocol-relative links along the way.
        If DuckDuckGo decides not to cooperate, returns an empty list.
        Can't spend all day waiting on one search engine.

        Args:
            q (str): Search query.
            df (str): Date filter for the search, or an empty string
                to search without a date restriction.
            pepperQuery (str, optional): Domain to restrict the search to.
                Defaults to an empty string.
            pepperType (str, optional): Search restriction type.
                Defaults to 'site'.

        Returns:
            list[str]: Extracted HTTP/HTTPS result URLs, or an empty list
                if the request fails or no results are found.
        """
        try:
            pepper = f"{pepperType}:{pepperQuery}" if pepperQuery else ""
            query = " ".join(x for x in (q, pepper) if x)
            url = "https://html.duckduckgo.com/html/?q=" + quote_plus(query) + (f"&df={df}" if df else "")
            r = requests.get(url, headers=HEADERS, timeout=12)
            if r.status_code != 200:
                return []
            out = []
            for a in BeautifulSoup(r.text, "html.parser").select("a.result__a"):
                href = a.get("href", "")
                if href.startswith("//"):
                    href = "https:" + href
                if "uddg=" in href:
                    href = parse_qs(urlparse(href).query).get("uddg", [""])[0]
                if href.startswith("http"):
                    out.append(href)
            return out
        except Exception:
            return []


    def _bing(self, q, pepperQuery='', pepperType='site'):
        """
        Searches Bing for URLs when another search attempt isn't enough.

        Sends the query, extracts result links, and unwraps Bing's
        redirect URLs to get the actual destinations.

        Some URLs arrive wrapped in encoding that makes a simple task
        unnecessarily complicated. Decodes those too. Just get the
        actual links and get on with it.

        Args:
            q (str): Search query to send to Bing.
            pepperQuery (str, optional): Domain to restrict the search to.
                Defaults to an empty string.
            pepperType (str, optional): Search restriction type.
                Defaults to 'site'.

        Returns:
            list[str]: Extracted HTTP/HTTPS result URLs, or an empty list
                if the request fails or nothing useful turns up.
        """
        try:
            pepper = f"{pepperType}:{pepperQuery}" if pepperQuery else ""
            query = " ".join(x for x in (q, pepper) if x)
            r = requests.get("https://www.bing.com/search?q=" + quote_plus(query), headers=HEADERS, timeout=12)
            out = []
            for a in BeautifulSoup(r.text, "html.parser").select("li.b_algo h2 a"):
                href = a.get("href", "")
                if "bing.com/ck/a" in href:
                    u = parse_qs(urlparse(href).query).get("u", [""])[0]
                    if u.startswith("a1"):
                        u = u[2:] + "=" * (-len(u[2:]) % 4)
                        try:
                            href = base64.urlsafe_b64decode(u).decode()
                        except Exception:
                            continue
                if href.startswith("http"):
                    out.append(href)
            return out
        except Exception:
            return []


    # SECTION: PHASE 1: COLLECT jobs (aggregators are only a data source)


    def discover(self):
        """
        Searches for websites that might have job listings.

        Loads the seed websites for the selected country and adds them to
        the crawling queue, along with every pepper's homepage. Then plans
        the searches: the normal queries on the open web, plus a smaller set
        of short queries restricted to each pepper with site:.

        The open web is always searched. The peppers add to it, they don't
        replace it. The plan interleaves the sources, so if the collection
        deadline hits early, every source has already had a turn.

        Prints one line per search with its source and how many new URLs it
        actually added to the queue. A search that finds nothing new says so.

        Args:
            self: The current job finder instance.

        Returns:
            None
        """
        seeds = SEED_SOURCES_INDIA if self.p.country == "India" else SEED_SOURCES_GLOBAL
        for s in seeds:
            self.enqueue(s, 0, 10)
        for pep in SEARCH_PEPPERS:
            self.enqueue(f"https://{pep}/", 0, 11)
        for bad in REJECTED_PEPPERS:
            print(f"[pepper] ignoring {bad!r}: not a usable domain (needs a TLD, like example.com)")

        base = build_queries(self.p, self.a.queries)
        short = build_pepper_queries(self.p, getattr(self.a, "pepper_queries", 6))
        plan = plan_searches(base, short, SEARCH_PEPPERS)
        df = POSTED_WITHIN.get(self.p.posted_within, ("", 0))[0]
        print(f"\n[collect] {len(plan)} discovery searches "
              f"({len(base)} web + {len(short)} each on {len(SEARCH_PEPPERS)} pepper site(s))...")

        for i, (q, pepper) in enumerate(plan, 1):
            if time.time() > self.collect_deadline:
                print(f"  [!] collection time is up, skipping the last {len(plan) - i + 1} search(es)")
                break
            before = len(self.queue)
            urls = self.search(q, df, pepper)
            for u in urls:
                self.enqueue(u, 0, 13 if pepper else 12)
            tag = f"site:{pepper}" if pepper else "web"
            print(f"  [{i}/{len(plan)}] [{tag}] {q[:60]!r} -> {len(urls)} results, {len(self.queue) - before} new")

    def process(self, url, depth):
        """
        Opens a page and checks if there's anything useful on it.

        Fetches the HTML, parses it, and looks for job postings hidden in
        the structured data. Also collects up to 300 links that might lead
        to other useful pages.

        On listing sites, it goes one step further. It reads the outbound
        "apply" links and turns blog-style posts, which have no structured
        data at all, into jobs.

        Ignores email links, phone links, JavaScript links, and page
        fragments. We're looking for job listings, not random distractions.

        If the page fails or something goes wrong during parsing, returns
        empty results and moves on. No need to make a scene.

        Args:
            url (str): URL of the page to process.
            depth (int): Current crawling depth of the page.

        Returns:
            tuple[str, int, list[dict], list[str]]:
                - str: Final URL after redirects, or the original URL on failure.
                - int: Current crawling depth.
                - list[dict]: Extracted job postings.
                - list[str]: Links discovered on the page.
        """
        html, final = self.get_html(url)
        if not html:
            return url, depth, [], []
        try:
            soup = BeautifulSoup(html, "html.parser")
            jobs = extract_jobs(soup, final)
            jobs = harvest_listing_jobs(soup, final, jobs)
            links = []
            for a in soup.find_all("a", href=True)[:300]:
                href = a["href"].strip()
                if not href.startswith(("mailto:", "tel:", "javascript:", "#")):
                    links.append(urljoin(final, href))
            return final, depth, jobs, links
        except Exception:
            return url, depth, [], []

    def handle(self, url, depth, jobs, links):
        """
        Goes through the jobs found on a page and decides what to do with them.

        Checks each job against the search filters, fills in a missing
        company name when possible, and skips duplicates. If the job has
        a direct company link, saves it. Otherwise, puts it aside for later
        because we're not handing out questionable links.

        After that, looks through the discovered links and gives each one
        a priority based on useful URL hints, job-related terms, and whether
        we've already visited its domain. On pepper sites, links that look
        like individual postings jump the queue and everything else
        doesn't get a bonus for merely living on the same site.

        Stops exploring when the maximum crawl depth is reached.
        No point digging deeper just for the sake of it.

        Args:
            url (str): URL of the page where the jobs and links were found.
            depth (int): Current crawling depth.
            jobs (list[dict]): Job postings extracted from the page.
            links (list[str]): Links discovered on the page.

        Returns:
            None
        """
        host = host_of(url)
        pepper_page = self._is_pepper_host(host)
        got = 0
        for job in jobs:
            if not job["company"]:
                if is_aggregator(host):
                    continue
                job["company"] = base_domain(host).split(".")[0].title()
            if not self.job_matches(job):
                continue
            key = (re.sub(r"\W+", "", job["title"].lower()), compact(job["company"]),
                   re.sub(r"\W+", "", job["location"].lower())[:20])
            if key in self.jobs_seen:
                continue
            self.jobs_seen.add(key)
            got += 1
            jurl = job["url"] or url
            if is_company_url(jurl, job["company"]):
                self.results.append(dict(company=job["company"], title=job["title"], location=job["location"],
                                         url=jurl, confidence="direct (found while crawling)"))
            else:
                self.pending.append(job)
        if depth >= self.a.max_depth:
            return
        for l in links:
            low, lh = l.lower(), host_of(l)
            prio = 1
            if any(h in low for h in URL_HINTS):
                prio += 4
            if any(t in low for t in self.url_terms):
                prio += 2
            if lh == host:
                if pepper_page:
                    prio += 3 if (got or looks_like_detail(l)) else 0
                else:
                    prio += 3 if got else 1
            elif lh not in self.domain_count:
                prio += 1
            self.enqueue(l, depth + 1, prio)

    def collect(self):
        """
        Starts the search and gathers job listings from the web.

        First discovers websites, then sends workers to crawl them in
        parallel. Keeps pulling URLs from the priority queue, processing
        pages, checking jobs, and adding newly discovered links.

        Stops when the job target is reached, the page limit runs out,
        the collection deadline passes, or there's nothing left to visit.

        If interrupted, keeps whatever jobs have already been found.
        No point throwing away the work just because we're done early.

        Prints progress along the way so we know how things are going.
        Not that watching a counter makes the jobs appear any faster.

        Args:
            self: Current job finder instance.

        Returns:
            None
        """
        self.discover()
        print(f"\n[collect] crawling job sources for job details (queue={len(self.queue)}, target={self.max_jobs} jobs)")
        try:
            with ThreadPoolExecutor(self.threads) as ex:
                while (self.queue and self.pages < self.a.max_pages and time.time() < self.collect_deadline
                       and len(self.pending) + len(self.results) < self.max_jobs):
                    batch = []
                    while self.queue and len(batch) < self.threads * 2:
                        _, _, url, depth = heapq.heappop(self.queue)
                        batch.append((url, depth))
                    futures = [ex.submit(self.process, u, d) for u, d in batch]
                    for f in as_completed(futures):
                        url, depth, jobs, links = f.result()
                        self.pages += 1
                        self.handle(url, depth, jobs, links)
                    print(f"  pages={self.pages} queued={len(self.queue)} jobs_matched={len(self.pending) + len(self.results)}",
                          end="\r", flush=True)
        except KeyboardInterrupt:
            print("\n[!] Collect interrupted - moving on with jobs found so far...")
        print(f"\n[collect] done: {self.pages} pages, {len(self.pending)} jobs need company-site lookup, "
              f"{len(self.results)} already on company sites")


    # SECTION: PHASE 2: RESOLVE each job to the company's own job post


    def collect_ats(self, text, info, company=None, trusted=False):
        """
        Looks for ATS company identifiers in the given text.

        Checks the text against known ATS patterns and picks out their company slugs.
        Skips generic names that aren't useful for identifying an actual company.

        If the source isn't trusted, makes sure the slug has some connection
        to the company name before keeping it. No point collecting random
        company identifiers and pretending they're relevant.

        Trusted sources get a pass on that extra check.

        Args:
            text (str): Text to search for ATS identifiers.
            info (dict): Dictionary whose 'ats' set stores discovered
                (ATS type, company slug) pairs.
            company (str, optional): Company name used to verify discovered
                slugs. Defaults to None.
            trusted (bool, optional): Whether to skip company-name matching.
                Defaults to False.

        Returns:
            None
        """
        for kind, pat in ATS_PATTERNS.items():
            for slug in re.findall(pat, text):
                if slug.lower() in ("embed", "jobs", "careers", "api", "v1"):
                    continue
                if not trusted:
                    sc, cc = re.sub(r"[^a-z0-9]", "", slug.lower()), compact(company or "")
                    if not (cc and len(sc) >= 3 and (sc in cc or cc in sc)):
                        continue
                info["ats"].add((kind, slug))

    def company_info(self, company, company_url):
        """
        Gets the ATS and career-site information for a company.

        Checks the cache first. If the company has already been looked up,
        returns the saved information. Otherwise, builds it and stores the
        result for next time.

        Uses a separate lock for each company so multiple threads don't
        waste time looking up the same company at once. One investigation
        is enough. We don't need a crowd doing the same thing.

        Args:
            company (str): Name of the company to investigate.
            company_url (str): Known website URL of the company.

        Returns:
            dict: Collected company information, including discovered ATS
                platforms and career-site details.
        """
        key = compact(company)
        with self.lock:
            clock = self.company_locks.setdefault(key, threading.Lock())
        with clock:
            if key in self.company_cache:
                return self.company_cache[key]
            info = self._build_company_info(company, company_url)
            self.company_cache[key] = info
            return info

    def _build_company_info(self, company, company_url):
        """
        Tries to find the company's actual website and recruitment platform.

        Starts with the website URL we already have. If it's a company
        website, keeps its domain. If it's an ATS link, collects the
        company identifier instead. Aggregators are ignored.

        If the website is still unknown, searches for the company's official
        website and careers page. Checks the results until something actually
        looks like it belongs to the company.

        Once the domain is found, scans its career pages for ATS links.
        No point stopping at the front door when the jobs are inside.

        Args:
            company (str): Name of the company to investigate.
            company_url (str): Previously discovered website or recruitment URL.

        Returns:
            dict | None: Company information containing the domain, discovered
                ATS identifiers, and career-page anchors. Returns None if
                nothing useful is found.
        """
        info = dict(domain=None, ats=set(), anchors=[])
        if company_url and company_url.startswith("http"):
            h = host_of(company_url)
            if is_ats(h):
                self.collect_ats(company_url, info, company)
            elif not is_aggregator(h):
                info["domain"] = base_domain(h)
        if not info["domain"]:
            clean = clean_company(company)
            for q in (f"{clean} official website", f"{clean} careers"):
                for u in self.search(q):
                    h = host_of(u)
                    if is_aggregator(h):
                        continue
                    if is_ats(h):
                        self.collect_ats(u, info, company)
                        continue
                    if company_match(h, company):
                        info["domain"] = base_domain(h)
                        break
                if info["domain"]:
                    break
        if info["domain"]:
            self.scan_careers(info, company)
        return info if (info["domain"] or info["ats"]) else None

    def scan_careers(self, info, company):
        """
        Checks the company's website for career pages and ATS links.

        First tries opening the main website, with and without 'www'.
        Then looks for links that seem related to careers or jobs and
        follows a few of them. If the website isn't helpful, tries the
        usual suspects like /careers, /jobs, and /join-us.

        Goes through the pages it manages to fetch, collects ATS identifiers,
        and saves useful text links with their URLs for later.
        Sometimes the job portal is right there.
        Sometimes websites make it unnecessarily difficult to find.

        Limits the number of pages and links scanned. We have other
        companies to look at too.

        Args:
            info (dict): Company information dictionary. Updates its
                'ats' set and 'anchors' list with discovered results.
            company (str): Company name used when collecting ATS identifiers.

        Returns:
            None
        """
        domain = info["domain"]
        pages, root_host, tried = [], None, set()
        for h in (f"www.{domain}", domain):
            html, final = self.get_html(f"https://{h}/")
            if html:
                root_host = host_of(final)
                pages.append((final, html))
                break
        urls = []
        if pages:
            soup = BeautifulSoup(pages[0][1], "html.parser")
            for a in soup.find_all("a", href=True)[:400]:
                text, href = a.get_text(" ", strip=True).lower(), urljoin(pages[0][0], a["href"])
                hh = host_of(href)
                if (any(k in text or k in href.lower() for k in CAREER_HINTS)
                        and (base_domain(hh) == domain or is_ats(hh)) and href not in urls):
                    urls.append(href)
        urls = urls[:4]
        if len(urls) < 2:
            rh = root_host or f"www.{domain}"
            urls += [f"https://{rh}{p}" for p in ("/careers", "/jobs", "/career", "/join-us", "/about/careers")]
            urls += [f"https://careers.{domain}/", f"https://jobs.{domain}/"]
        fetched = 0
        for u in urls:
            if fetched >= 6 or u in tried:
                continue
            tried.add(u)
            html, final = self.get_html(u)
            if html:
                fetched += 1
                pages.append((final, html))
        for url, html in pages:
            self.collect_ats(url + " " + html, info, company, trusted=True)
            soup = BeautifulSoup(html, "html.parser")
            for a in soup.find_all("a", href=True)[:600]:
                t = a.get_text(" ", strip=True)
                if 3 < len(t) < 140:
                    info["anchors"].append((t, urljoin(url, a["href"])))


    # SECTION: ATS public APIs


    def ats_jobs(self, kind, slug):
        """
        Gets the job listings from a company's ATS platform.

        Checks the cache first. If there's nothing saved, calls the
        appropriate API based on the ATS type and collects the job title,
        application URL, and location.

        Supports Greenhouse, Lever, SmartRecruiters, and Ashby.
        Each platform has its own way of doing things, because apparently
        agreeing on one format was too much to ask.

        If an API request fails, returns an empty list and moves on.
        No point getting stuck over one company's job board.

        Args:
            kind (str): ATS platform name.
            slug (str): Company's identifier or board slug on that platform.

        Returns:
            list[tuple[str, str, str]]: Job listings as tuples containing
                (job title, application URL, location). Returns an empty
                list if the request fails or no jobs are available.
        """
        key = (kind, slug)
        with self.lock:
            if key in self.ats_cache:
                return self.ats_cache[key]
        items = []
        try:
            if kind == "greenhouse":
                r = requests.get(f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs", timeout=12, headers=HEADERS)
                for j in r.json().get("jobs", []):
                    items.append((j.get("title", ""), j.get("absolute_url", ""), (j.get("location") or {}).get("name", "")))
            elif kind == "lever":
                r = requests.get(f"https://api.lever.co/v0/postings/{slug}?mode=json", timeout=12, headers=HEADERS)
                for j in r.json():
                    items.append((j.get("text", ""), j.get("hostedUrl", ""), (j.get("categories") or {}).get("location", "")))
            elif kind == "smartrecruiters":
                r = requests.get(f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100", timeout=12, headers=HEADERS)
                for j in r.json().get("content", []):
                    loc = (j.get("location") or {}).get("city", "")
                    items.append((j.get("name", ""), f"https://jobs.smartrecruiters.com/{slug}/{j.get('id', '')}", loc))
            elif kind == "ashby":
                r = requests.get(f"https://api.ashbyhq.com/posting-api/job-board/{slug}", timeout=12, headers=HEADERS)
                for j in r.json().get("jobs", []):
                    items.append((j.get("title", ""), j.get("jobUrl", ""), j.get("location", "")))
        except Exception:
            items = []
        with self.lock:
            self.ats_cache[key] = items
        return items

    @staticmethod
    def _loc_bonus(a, b):
        """
        Gives a small bonus when two locations have something in common.

        Extracts words of at least three letters from both locations and
        checks if they share any. If they do, adds 0.1. Otherwise, nothing.

        Not exactly a complicated investigation.
        One matching word is enough to give it a little credit.

        Args:
            a (str): First location.
            b (str): Second location.

        Returns:
            float: 0.1 if the locations share at least one word, otherwise 0.0.
        """
        ta, tb = set(re.findall(r"[a-z]{3,}", (a or "").lower())), set(re.findall(r"[a-z]{3,}", (b or "").lower()))
        return 0.1 if ta & tb else 0.0

    def ats_lookup(self, info, job):
        """
        Tries to find the job on the company's actual ATS platform.

        Goes through the discovered ATS boards, fetches their listings,
        and compares each job title with the one we're looking for.
        Gives a small bonus when the locations match and keeps the
        highest-scoring result.

        Only accepts matches that clear the minimum title similarity.
        Close enough isn't always good enough.
        We don't want to send someone to the wrong job application.

        Args:
            info (dict): Company information containing discovered ATS
                platforms and their slugs.
            job (dict): Job listing containing at least 'title' and 'location'.

        Returns:
            dict | None: Matching application URL with a confidence label
                if a suitable listing is found, otherwise None.
        """
        best = None
        for kind, slug in list(info["ats"]):
            for title, url, loc in self.ats_jobs(kind, slug):
                if not url:
                    continue
                s = title_sim(job["title"], title)
                if s >= MIN_TITLE_SIM:
                    score = s + self._loc_bonus(job["location"], loc)
                    if best is None or score > best[0]:
                        best = (score, url)
        return dict(url=best[1], confidence=f"high (company ATS)") if best else None


    # SECTION: verify a candidate page


    def verify_candidate(self, url, job, info):
        """
        Checks whether a URL actually leads to the job we're looking for.

        First throws out aggregators and pages that can't be fetched.
        Then checks whether the final website belongs to the company or
        is a company-specific ATS page. Also rejects pages that look like
        closed or expired job listings.

        Looks for structured JobPosting data and compares the titles.
        If that doesn't work, checks the page heading and title instead,
        but only accepts it if there's an Apply option.

        Doesn't trust a URL just because it looks promising. Better to
        check where it leads before calling it a valid application link.

        Args:
            url (str): Candidate job application URL to verify.
            job (dict): Original job listing containing the company name,
                job title, and other details.
            info (dict | None): Company information containing its known
                domain and discovered ATS identifiers.

        Returns:
            dict | None: Verified application URL with a confidence label,
                or None if the page doesn't appear to be a valid match.
        """
        comp = job["company"]
        h = host_of(url)
        if is_aggregator(h):
            return None
        html, final = self.get_html(url)
        if not html:
            return None
        fh = host_of(final)
        if is_aggregator(fh):
            return None
        soup = BeautifulSoup(html, "html.parser")
        text_l = soup.get_text(" ", strip=True).lower()[:40000]
        if any(ph in text_l[:8000] for ph in CLOSED_PHRASES):
            return None
        dom = (info or {}).get("domain")
        same_site = (dom and base_domain(fh) == dom) or company_match(fh, comp)
        core = " ".join(core_tokens(comp))
        ats_ok = is_ats(fh) and (ats_evidence(final, comp) or (core and core in text_l))
        if not (same_site or ats_ok):
            return None
        best = None
        for n in extract_jobs(soup, final):
            s = title_sim(job["title"], n["title"])
            if s >= MIN_TITLE_SIM and (best is None or s > best[0]):
                best = (s, n)
        if best:
            u = best[1]["url"]
            if not (u and not is_aggregator(host_of(u)) and
                    (base_domain(host_of(u)) == base_domain(fh) or is_ats(host_of(u)))):
                u = final
            return dict(url=u, confidence="high (JobPosting verified)")
        head = soup.find("h1")
        s = max(title_sim(job["title"], head.get_text(" ", strip=True)) if head else 0,
                title_sim(job["title"], soup.title.get_text(" ", strip=True)) if soup.title else 0)
        if s >= MIN_TITLE_SIM and re.search(r"\bapply\b", text_l):
            return dict(url=final, confidence="medium (page title match)")
        return None

    def verify_apply_link(self, url, job):
        """
        Checks an apply link that a listing site pointed us to.

        Listing sites hand us the employer's apply URL directly, so there's
        no searching to do. The only questions are: is it really the
        company's, and is it still open?

        The host has to belong to the company or to an ATS, before and after
        redirects (URL shorteners get followed). Closed postings are out.
        A JobPosting or heading that matches the title earns "high".
        A job-specific URL on a page that opens, but that gives no title
        evidence (JavaScript careers portals, mostly), earns "medium".

        If robots.txt keeps us from opening the page, the link is still
        reported as "medium" when it looks job-specific. We're not crawling
        it, we're passing along a link someone else published. If the page
        just fails to load, it's "low", and the confidence floor usually
        drops it. A careers homepage is never a job post, so it's rejected.

        Args:
            url (str): Apply link taken from a listing page.
            job (dict): Job it was found for. Needs company and title.
                Jobs with source == "harvest" get looser title matching,
                since their titles came from a blog headline.

        Returns:
            dict | None: {url, confidence} if the link checks out, otherwise None.
        """
        comp = job["company"]
        host = host_of(url)
        base = base_domain(host)
        if is_aggregator(host) or host in FORM_HOSTS or base in FORM_HOSTS:
            return None
        shortener = base in SHORTENERS
        if not shortener and not (is_ats(host) or company_match(host, comp)):
            return None
        specific = looks_job_specific(url)
        if not shortener and not self.robots_ok(url):
            return dict(url=url, confidence="medium (listing apply link, site blocks crawlers)") if specific else None
        html, final = self.get_html(url)
        if not html:
            if shortener or not specific:
                return None
            return dict(url=url, confidence="low (listing apply link, page not readable)")
        fh = host_of(final)
        fb = base_domain(fh)
        if is_aggregator(fh) or fh in FORM_HOSTS or fb in FORM_HOSTS:
            return None
        if not (is_ats(fh) or company_match(fh, comp)):
            return None
        specific = specific or looks_job_specific(final)
        soup = BeautifulSoup(html, "html.parser")
        text_l = soup.get_text(" ", strip=True).lower()[:40000]
        if any(ph in text_l[:8000] for ph in CLOSED_PHRASES):
            return None
        same = (lambda a, b: loose_title_match(a, b)) if job.get("source") == "harvest" \
            else (lambda a, b: title_sim(a, b) >= MIN_TITLE_SIM)
        for n in extract_jobs(soup, final):
            if same(job["title"], n["title"]):
                u = n["url"]
                ok = u and not is_aggregator(host_of(u)) and (base_domain(host_of(u)) == fb or is_ats(host_of(u)))
                return dict(url=u if ok else final, confidence="high (listing apply link, JobPosting verified)")
        if not specific:
            return None
        head = soup.find("h1")
        seen_titles = [head.get_text(" ", strip=True) if head else "", soup.title.get_text(" ", strip=True) if soup.title else ""]
        if any(same(job["title"], t) for t in seen_titles if t):
            return dict(url=final, confidence="high (listing apply link, title verified)")
        return dict(url=final, confidence="medium (listing apply link, page open)")

    def resolve(self, job):
        """
        Tries to find the actual application link for a job.

        First checks whether there's still time left. If the job came from
        a listing site that exposed its own apply links, those get checked
        first. They're cheaper than searching and usually right.

        Then investigates the company, looks for its ATS listings, and tries
        to find a matching job title among the discovered career-page links.

        If that doesn't work, searches the company's own domain for the
        job title. As a last attempt, searches the wider web but ignores
        aggregators and websites that don't appear to belong to the company.

        Every candidate gets verified before being accepted. Finding a
        link is easy. Finding the right link is the part that matters.

        Args:
            job (dict): Job listing containing the company name, job title,
                optional company website URL and optional apply_links.

        Returns:
            dict | None: Application URL with its confidence level if a
                suitable link is found, otherwise None.
        """
        if time.time() > self.resolve_deadline:
            return None
        for u in job.get("apply_links", []):
            r = self.verify_apply_link(u, job)
            if r and rank_of(r["confidence"]) >= self.min_rank:
                return r
        comp, qt = job["company"], short_title(job["title"])
        info = self.company_info(comp, job.get("company_url"))
        if not info:
            return None
        r = self.ats_lookup(info, job) if info["ats"] else None
        if r:
            return r
        anchors = sorted(((title_sim(job["title"], t), u) for t, u in info["anchors"]), reverse=True)
        for s, u in anchors[:3]:
            if s >= MIN_TITLE_SIM:
                r = self.verify_candidate(u, job, info)
                if r:
                    return r
        if info["domain"]:
            for u in self.search(f'site:{info["domain"]} "{qt}"')[:6]:
                r = self.verify_candidate(u, job, info)
                if r:
                    return r
        for u in self.search(f'"{qt}" "{clean_company(comp)}" careers apply')[:8]:
            h = host_of(u)
            if is_aggregator(h) or not (is_ats(h) or company_match(h, comp)
                                        or (info["domain"] and base_domain(h) == info["domain"])):
                continue
            r = self.verify_candidate(u, job, info)
            if r:
                return r
        return None

    def resolve_all(self):
        """
        Goes through the collected jobs and tries to find their direct application links.

        Takes the pending jobs, sets a deadline, and sends them off to
        multiple workers for company-site and ATS lookups. Doesn't use
        more than 6 workers at once. No need to turn this into a stampede.

        Keeps track of completed jobs, saves successful matches, and avoids
        adding the same application URL twice. Jobs that can't be resolved
        are recorded separately so they aren't simply forgotten.

        If interrupted, keeps whatever results have already been found.
        That's enough work for one run.

        Args:
            self: Current job finder instance.

        Returns:
            None
        """
        jobs = self.pending[: self.max_jobs]
        self.resolve_deadline = time.time() + self.a.resolve_minutes * 60
        if not jobs:
            return
        print(f"\n[resolve] looking up {len(jobs)} jobs on company websites "
              f"(search is throttled on purpose; this takes a while)...")
        seen_urls = {r["url"] for r in self.results}
        done = 0
        ex = ThreadPoolExecutor(min(self.threads, 6))
        try:
            futs = {ex.submit(self.resolve, j): j for j in jobs}
            for f in as_completed(futs):
                j = futs[f]
                done += 1
                try:
                    r = f.result()
                except Exception:
                    r = None
                if r and r["url"] not in seen_urls:
                    seen_urls.add(r["url"])
                    self.results.append(dict(company=j["company"], title=j["title"], location=j["location"],
                                             url=r["url"], confidence=r["confidence"]))
                    print(f"  [{done}/{len(jobs)}] FOUND  {j['company']} | {j['title'][:45]} -> {r['url']}")
                elif not r:
                    info = self.company_cache.get(compact(j["company"]))
                    self.unresolved.append(dict(company=j["company"], title=j["title"], location=j["location"],
                                                site=(info or {}).get("domain") or "unknown"))
                    print(f"  [{done}/{len(jobs)}] no direct link: {j['company']} | {j['title'][:45]}")
        except KeyboardInterrupt:
            print("\n[!] Interrupted - saving what was found so far...")
            ex.shutdown(wait=False, cancel_futures=True)
            return
        ex.shutdown(wait=True)
