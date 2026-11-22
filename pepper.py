import html as htmlmod
import itertools
import random
import re
from datetime import datetime
from urllib.parse import urljoin, urlparse, urldefrag

from domain import SEARCH_PEPPERS, SHORTENERS, FORM_HOSTS
from helpers import host_of, base_domain, is_aggregator, is_ats, is_crawl_blocked, company_match, role_terms, title_sim

try:
    from options import EXP_QUERY
except ImportError:
    EXP_QUERY = {"Fresher (0-1 yr)": "fresher", "Internship": "internship"}


# How sure we are about a result. Higher is better. The finder uses this to
# drop anything below the confidence floor the user asked for.
CONFIDENCE_RANK = {"direct": 3, "high": 3, "medium": 2, "low": 1}

# Link text that usually means "this goes to the real application page".
APPLY_TEXT = re.compile(
    r"\b(apply|official\s+(?:career|site|website|portal|page|link)s?|careers?\s+(?:page|portal|site)"
    r"|job\s+(?:link|details?|posting|description)|click\s+here)\b", re.I)

# URL fragments that make an outbound link look like a job or careers page.
APPLY_URL_HINTS = ("apply", "career", "job", "requisition", "opening", "vacanc", "position", "recruit",
                   "joinus", "join-us", "work-with-us")

# Words that make a listing title noisy. "Recruitment 2026: Apply Now" is not a job title.
_NOISE = re.compile(
    r"\b(?:apply\s+(?:now|here|online|link)|apply|is\s+hiring|hiring|recruitment|off[\s-]?campus(?:\s+drive)?|"
    r"walk[\s-]?in(?:\s+drive)?|latest|urgent|opportunit(?:y|ies)|openings?|vacanc(?:y|ies)|jobs?|careers?|"
    r"for\s+freshers?|freshers?|batch|20\d\d(?:\s*[-/]\s*20\d\d)?)\b", re.I)

# Where the company name ends and the noise begins in a title like "Arista Freshers ... Recruitment".
_NOISE_SPLIT = re.compile(
    r"\b(?:freshers?|is\s+hiring|hiring|recruitment|off[\s-]?campus|walk[\s-]?in|careers?|jobs?|drive|openings?|"
    r"apply|internship|work\s+from\s+home|20\d\d)\b", re.I)

# Pages on pepper sites that will never contain a job. Skip them, save the budget.
JUNK_PATH = re.compile(
    r"/(?:privacy|terms|disclaimer|about|contact|faq|editorial|guides?|tools?|learn|code|tracker|author|"
    r"wp-login|wp-admin|cart|login|register|trust-center|corrections|transparency|resources)(?:[-/?]|$)")

# Same-site links that look like individual postings, worth crawling first.
_DETAIL = re.compile(r"/jobs?/|recruit|hiring|apply|fresher|walk-?in|opening|vacanc|off-?campus|internship")

# Paths that look like one specific job, not a careers homepage.
_JOB_SPECIFIC = re.compile(
    r"\d{4,}|[0-9a-f]{8}-[0-9a-f]{4}-|[?&](?:job|req|requisition|position|opening|posting)[\w-]*="
    r"|/(?:job|jobs|position|opening|requisition|apply|vacancy|posting|detail)s?/[^/?#]+", re.I)

# ATS hosts where the company is a subdomain (acme.myworkdayjobs.com) vs. a path segment (/acme).
_TENANT_STYLE = {"myworkdayjobs.com", "workdayjobs.com", "recruitee.com", "breezy.hr", "bamboohr.com",
                 "freshteam.com", "keka.com", "darwinbox.in", "darwinbox.com", "zohorecruit.com",
                 "zohorecruit.in", "teamtailor.com", "personio.de", "personio.com", "icims.com",
                 "pinpointhq.com", "eightfold.ai", "successfactors.com", "successfactors.eu"}
_PATH_STYLE = {"greenhouse.io", "lever.co", "smartrecruiters.com", "ashbyhq.com", "workable.com", "jobvite.com"}
_GENERIC_LABELS = {"www", "careers", "career", "jobs", "apply", "boards", "job-boards", "hire", "talent", "en", "in"}

_STOP = {"and", "the", "for", "with", "fresher", "freshers", "trainee", "new", "all"}


def pepper_base_set():
    """
    Gets the pepper domains as a set of base domains.

    The finder uses this to decide whether a host deserves the extra
    attention. A set, because looking things up in a list over and over
    is how programs get slow and people get annoyed.

    Args:
        None

    Returns:
        set[str]: Base domains of every valid pepper.
    """
    return {base_domain(p) for p in SEARCH_PEPPERS}


def looks_like_detail(url):
    """
    Guesses whether a same-site URL is an individual job post.

    Looks for hints like /job/, recruitment, hiring, fresher, and so on.
    It's a guess. A decent one, but a guess.

    Args:
        url (str): URL to check.

    Returns:
        bool: True if the URL looks like it leads to one posting.
    """
    return bool(_DETAIL.search(url.lower()))


def looks_job_specific(url):
    """
    Checks whether a URL points at one specific job.

    A careers homepage is not a job post. This looks for the things real
    job URLs tend to have: a numeric ID, a UUID, a jobId parameter, or a
    /job/<something> path.

    Args:
        url (str): URL to check.

    Returns:
        bool: True if the URL looks job-specific.
    """
    return bool(_JOB_SPECIFIC.search(url))


def rank_of(confidence):
    """
    Turns a confidence label into a number.

    "high (company ATS)" becomes 3, "medium (...)" becomes 2, and so on.
    Unknown labels become 0 and get dropped. No mercy for mystery labels.

    Args:
        confidence (str): Confidence label starting with high, medium, low or direct.

    Returns:
        int: Rank from 0 to 3.
    """
    return CONFIDENCE_RANK.get((confidence or "").split(" ")[0], 0)


def build_pepper_queries(p, n):
    """
    Builds short search queries meant for site-restricted searches.

    Long queries work on the open web and fall apart on a single site.
    Here we keep it tight: experience, role, an optional place, and the
    current year, because listing sites love putting the year in titles.

    Args:
        p (Params): User's job search preferences.
        n (int): Maximum number of queries to produce.

    Returns:
        list[str]: Short, distinct queries. Possibly fewer than n.
    """
    roles = []
    for r in p.roles:
        terms = role_terms(r)
        if terms and terms[0] not in roles:
            roles.append(terms[0])
    roles = roles or ["software developer"]
    exps = [EXP_QUERY.get(e, e) for e in p.experience] or [""]
    places = [re.sub(r"[()]", "", x).strip() for x in (list(p.cities) + list(p.states))] or [""]
    year = str(datetime.now().year)
    combos = list(itertools.product(roles, exps, places))
    random.shuffle(combos)
    out, seen = [], set()
    for role, exp, place in combos:
        q = " ".join(x for x in (exp, role, place, year) if x)
        if q not in seen:
            seen.add(q)
            out.append(q)
        if len(out) >= n:
            break
    return out


def plan_searches(base_queries, pepper_queries, peppers):
    """
    Lays out the searches to run, in the order they should run.

    One lane for the open web, one lane per pepper. The lanes are
    interleaved, so if the time budget runs out halfway, every source has
    already had a turn. Fairness. Occasionally useful.

    Args:
        base_queries (list[str]): Queries for the unrestricted search.
        pepper_queries (list[str]): Short queries used for each pepper.
        peppers (list[str]): Pepper domains.

    Returns:
        list[tuple[str, str]]: (query, pepper) pairs. Pepper is "" for the open web.
    """
    lanes = [[(q, "") for q in base_queries]] + [[(q, pep) for q in pepper_queries] for pep in peppers]
    return [x for x in itertools.chain.from_iterable(itertools.zip_longest(*lanes)) if x is not None]


def _company_from_url(url):
    """
    Works out a company name from an apply link.

    For ATS links, the company is a path segment (boards.greenhouse.io/acme)
    or a subdomain (acme.myworkdayjobs.com). For everything else, it's the
    main part of the domain. Short names (ibm, tcs) are upper-cased because
    nobody writes "Ibm".

    Args:
        url (str): Apply link.

    Returns:
        str: Best-guess company name, or an empty string.
    """
    host = host_of(url)
    base = base_domain(host)
    segs = [s for s in urlparse(url).path.split("/") if s]
    slug = ""
    if is_ats(host):
        if base in _TENANT_STYLE:
            labels = [l for l in host.split(".")[:-len(base.split("."))] if l not in _GENERIC_LABELS]
            slug = labels[0] if labels else ""
        elif base in _PATH_STYLE and segs:
            slug = segs[0]
        slug = re.sub(r"[-_]+", " ", slug).strip()
    else:
        slug = base.split(".")[0]
    if not slug:
        return ""
    return slug.upper() if len(slug) <= 3 else slug.title()


def guess_company(title, apply_url):
    """
    Guesses which company a listing is about.

    Tries the "Role at Company" pattern, then the words before the first
    noise word ("Arista Freshers ..."). A candidate wins only if the apply
    link's domain agrees with it. Otherwise the apply link itself decides.

    The link is the one thing on the page we can't make up, so it gets the
    last word.

    Args:
        title (str): Page title or heading of the listing.
        apply_url (str): The outbound apply link.

    Returns:
        str: Company name, or an empty string if nothing sensible turns up.
    """
    t = htmlmod.unescape(title or "")
    t = re.split(r"\s[|•]\s", t)[0]
    cands = []
    m = re.match(r"^.*?\s+at\s+(.+)$", t, re.I)
    if m:
        cands.append(m.group(1).strip(" -–—:|,."))
    pre = _NOISE_SPLIT.split(t, maxsplit=1)[0].strip(" -–—:|,.")
    if 1 <= len(pre.split()) <= 4:
        cands.append(pre)
    host = host_of(apply_url)
    for c in cands:
        if c and company_match(host, c):
            return c
    return _company_from_url(apply_url) or (cands[0] if cands else "")


def clean_listing_title(raw, company):
    """
    Turns a listing headline into something that looks like a job title.

    Drops the site name after a pipe, the "at Company" tail, the company
    name at the start, and noise like "Recruitment 2026: Apply Now".
    "Arista Freshers Internal Auditor Recruitment 2026: Apply Now" becomes
    "Internal Auditor". Which is what the job actually is.

    Args:
        raw (str): Headline or page title.
        company (str): Company name, used to strip it from the front.

    Returns:
        str: Cleaned title. Empty if nothing useful is left.
    """
    t = htmlmod.unescape(raw or "")
    t = re.split(r"\s[|•]\s", t)[0]
    m = re.match(r"^(.*?)\s+at\s+.+$", t, re.I)
    if m:
        t = m.group(1)
    cc = re.sub(r"[^a-z0-9]", "", (company or "").lower())
    words = t.split()
    for k in range(1, min(4, len(words)) + 1):
        joined = re.sub(r"[^a-z0-9]", "", "".join(words[:k]).lower())
        if cc and joined in (cc, cc + "s"):
            words = words[k:]
            break
    t = " ".join(words)
    t = _NOISE.sub(" ", t)
    t = re.sub(r"\s[-–—:|]\s", " ", t)
    return re.sub(r"\s+", " ", t).strip(" -–—:|,.")


def loose_title_match(a, b, floor=0.6):
    """
    Compares two job titles without being a stickler about it.

    Listing sites decorate titles. Company sites do too, differently. So
    this accepts either a decent similarity score or most of the meaningful
    words showing up on the other side.

    Args:
        a (str): Title from the listing.
        b (str): Title found on the company's page.
        floor (float, optional): Minimum similarity score. Defaults to 0.6.

    Returns:
        bool: True if the titles are close enough to be the same job.
    """
    if not a or not b:
        return False
    if title_sim(a, b) >= floor:
        return True
    ta = {w for w in re.findall(r"[a-z0-9+#.]{3,}", a.lower()) if w not in _STOP}
    tb = {w for w in re.findall(r"[a-z0-9+#.]{3,}", b.lower()) if w not in _STOP}
    return bool(ta) and len(ta & tb) / len(ta) >= 0.7


def listing_date(soup):
    """
    Finds the publish date of a listing page.

    Checks the usual meta tags, then falls back to the first <time> tag.
    Returns YYYY-MM-DD or nothing. Dates are optional. Nobody dies.

    Args:
        soup (BeautifulSoup): Parsed page.

    Returns:
        str: Date text like "2026-11-22", or an empty string.
    """
    for attrs in ({"property": "article:published_time"}, {"name": "article:published_time"},
                  {"itemprop": "datePosted"}, {"property": "og:updated_time"}):
        tag = soup.find("meta", attrs=attrs)
        if tag and tag.get("content"):
            return tag["content"][:10]
    t = soup.find("time", attrs={"datetime": True})
    return t["datetime"][:10] if t else ""


def harvest_apply_links(soup, page_url):
    """
    Collects outbound "apply" links from a listing page.

    Keeps links that leave the site, aren't aggregators, social networks or
    form builders, and either say "apply" or look like a careers or job URL.
    URL shorteners stay, because they often hide the real link, and the
    finder resolves them later.

    Args:
        soup (BeautifulSoup): Parsed page.
        page_url (str): URL of the page, used to resolve relative links.

    Returns:
        list[dict]: Up to four candidates, best first. Each has url, text and score.
    """
    page_host = host_of(page_url)
    page_base = base_domain(page_host)
    seen, out = set(), []
    for a in soup.find_all("a", href=True)[:600]:
        href = a["href"].strip()
        if not href or href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        url = urldefrag(urljoin(page_url, href))[0]
        if urlparse(url).scheme not in ("http", "https") or url in seen:
            continue
        h = host_of(url)
        b = base_domain(h)
        if not h or b == page_base:
            continue
        if b not in SHORTENERS and (is_aggregator(h) or is_crawl_blocked(h) or h in FORM_HOSTS or b in FORM_HOSTS):
            continue
        text = a.get_text(" ", strip=True)
        text_hit = bool(APPLY_TEXT.search(text))
        url_hit = any(k in url.lower() for k in APPLY_URL_HINTS) or is_ats(h)
        if not (text_hit or url_hit):
            continue
        seen.add(url)
        score = (3 if text_hit else 0) + (2 if url_hit else 0) + (2 if is_ats(h) else 0) \
            + (1 if h.split(".")[0] in ("careers", "jobs", "career") else 0)
        out.append(dict(url=url, text=text, score=score))
    out.sort(key=lambda d: -d["score"])
    return out[:4]


def harvest_listing_jobs(soup, page_url, jobs):
    """
    Turns an aggregator page into a job plus its apply links.

    If the page already has JobPosting data, the apply links get attached to
    the matching job. If it doesn't (most blog-style listing sites), the page
    itself becomes a job: title from the headline, company from the title or
    the apply link, description from the page text.

    Pages that don't look like a single posting, with more than one h1 or
    no usable title, are left alone. Not every page is a job. Most aren't.

    Args:
        soup (BeautifulSoup): Parsed page.
        page_url (str): Page URL.
        jobs (list[dict]): Jobs already extracted from structured data.

    Returns:
        list[dict]: The jobs, with apply_links added, or a single harvested job.
    """
    if not is_aggregator(host_of(page_url)):
        return jobs
    links = harvest_apply_links(soup, page_url)
    if not links:
        return jobs
    urls = [l["url"] for l in links]
    h1s = soup.find_all("h1")
    h1t = h1s[0].get_text(" ", strip=True) if h1s else ""
    if jobs:
        if len(jobs) == 1:
            jobs[0]["apply_links"] = urls
        elif h1t:
            best = max(jobs, key=lambda j: title_sim(h1t, j["title"]))
            if title_sim(h1t, best["title"]) >= 0.85:
                best["apply_links"] = urls
        return jobs
    if len(h1s) > 1:
        return jobs
    ttl = soup.title.get_text(" ", strip=True) if soup.title else ""
    company = guess_company(ttl or h1t, urls[0])
    title = clean_listing_title(h1t or ttl, company)
    if not company or len(title) < 3:
        return jobs
    return [dict(title=title, company=company, company_url="", location="", country="", posted=listing_date(soup),
                 valid_through="", emp_type="", desc=soup.get_text(" ", strip=True)[:2000],
                 url="", apply_links=urls, source="harvest")]
