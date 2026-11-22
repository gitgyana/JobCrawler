import difflib
import html as htmlmod
import re
import warnings
from functools import lru_cache
from urllib.parse import urlparse
from datetime import datetime

from domain import GENERIC_NAME_WORDS, COMPANY_SUFFIXES, CRAWL_BLOCKED, ATS_BASES, NON_COMPANY_BASES

warnings.filterwarnings("ignore")


def host_of(url):
    """
    Extract the hostname from the given URL.
    Just get the hostname, remove any credentials, port number, and unnecessary 'www.' prefix, and keep everything in lowercase. 
    Saves a little time, I guess.

    Args: url (str): The URL to extract the hostname from.
    Returns: str: The normalized hostname without credentials, port number, or the 'www.' prefix.
    """
    h = urlparse(url).netloc.lower().split("@")[-1].split(":")[0]
    return h[4:] if h.startswith("www.") else h


def base_domain(host):
    """
    Extract the base domain from a hostname.
    Most of the time, taking the last two parts is enough. Some country-specific domains need an extra part, though. 
    A small exception to remember. Nothing worth overthinking.

    Args: host (str): The hostname to extract the base domain from.
    Returns: str: The base domain, preserving three parts for recognized second-level country-code domains and two parts otherwise.
    
    Note: This uses a predefined list of common second-level domain labels. 
    It is a simple heuristic, not a complete Public Suffix List implementation.
    """
    parts = host.split(".")
    if len(parts) <= 2:
        return host
    if len(parts[-1]) == 2 and parts[-2] in {"co", "com", "org", "net", "gov", "ac", "edu", "nic", "ltd", "plc"}:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def is_aggregator(host):
    """
    Check whether a hostname belongs to a known aggregator or information platform.
    Some domains represent platforms rather than individual companies. 
    This checks the hostname's base domain against the predefined collection of non-company domains. 
    No need to make things more complicated.

    Args: host (str): The hostname to check.
    Returns: bool: True if the base domain belongs to a known aggregator or information platform, False otherwise.

    Note: Uses NON_COMPANY_BASES, which combines AGG_BASES and INFO_BASES. 
    """
    return base_domain(host) in NON_COMPANY_BASES


def is_ats(host):
    """
    Checks whether the host belongs to a known Applicant Tracking System (ATS).

    Looks up the host's base domain in ATS_BASES. If it's there, it's an ATS.
    Simple enough. No need to make a whole investigation out of it.

    Args:
        host: The hostname or URL to check.

    Returns:
        bool: True if the host belongs to a known ATS, False otherwise.
    """
    return base_domain(host) in ATS_BASES


def is_crawl_blocked(host):
    """
    Checks whether the host is on the list of domains we shouldn't crawl.

    Some sites are better left alone. This checks the host's base domain
    against CRAWL_BLOCKED and tells us whether to stay away.

    Args:
        host: The hostname or URL to check.

    Returns:
        bool: True if the host is blocked from crawling, False otherwise.
    """
    return base_domain(host) in CRAWL_BLOCKED


def core_tokens(name):
    """
    Gets the important words from a company name.

    Removes whatever is inside parentheses, makes everything lowercase,
    and throws away company suffixes like Pvt, Ltd, Inc, and so on.

    No point comparing two companies just because one decided to
    put "Private Limited" at the end of its name.

    Args:
        name: Company name.

    Returns:
        List of cleaned-up name tokens.
    """
    toks = re.findall(r"[a-z0-9]+", re.sub(r"\(.*?\)", " ", (name or "").lower()))
    while len(toks) > 1 and toks[-1] in COMPANY_SUFFIXES:
        toks.pop()
    return toks


def compact(name):
    """
    Joins all the important words in a company name.

    Removes the spaces between the words. That's it. Makes comparing
    company names a little easier. Sometimes the simple way works fine.

    Args:
        name: Company name.

    Returns:
        A single string containing all the core tokens.
    """
    return "".join(core_tokens(name))


def clean_company(name):
    """
    Cleans up a company name by removing the unnecessary parts.

    Joins the remaining words with spaces. If nothing useful is left,
    just returns the original name. No need to make things complicated.

    Args:
        name: Company name.

    Returns:
        Cleaned company name, or the original name if nothing remains.
    """
    return " ".join(core_tokens(name)) or (name or "")


def company_match(host, company):
    """
    Checks if a website probably belongs to a company.

    Compares the company name with the domain using a few simple tricks:
    full name, initials, distinctive words, and partial matches.

    It's not a background investigation. Just checking whether the
    website and company name look like they belong together.

    Args:
        host: Website hostname or URL.
        company: Company name to check against.

    Returns:
        True if the host looks like a plausible match, False otherwise.
    """
    toks = core_tokens(company)
    cc = "".join(toks)
    if not cc:
        return False
    label = base_domain(host).split(".")[0]
    hostc = re.sub(r"[^a-z0-9]", "", host.lower())
    if label == cc or (len(cc) >= 4 and cc in hostc):
        return True
    if len(toks) >= 2 and len("".join(t[0] for t in toks)) >= 3 and label == "".join(t[0] for t in toks):
        return True
    first = next((t for t in toks if t not in GENERIC_NAME_WORDS and len(t) >= 5), None)
    if first and first in hostc:
        return True
    if len(label) >= 3 and cc.startswith(label) and toks and label.startswith(toks[0]):
        return True
    return False


def ats_evidence(url, company):
    """
    Checks whether the company name shows up in the ATS URL.

    Removes special characters from both sides and looks for the
    company name in the URL. Doesn't bother checking names that are
    too short. Three characters is the minimum.

    Args:
        url: ATS application URL.
        company: Company name.

    Returns:
        True if the company name appears in the URL, False otherwise.
    """
    cc = compact(company)
    return len(cc) >= 3 and cc in re.sub(r"[^a-z0-9]", "", url.lower())


def is_company_url(url, company):
    """
    Checks whether a URL actually belongs to the company.

    First checks who owns the website. Aggregators are out.
    If it's an ATS, the company name needs to appear in the URL.
    Otherwise, checks whether the domain matches the company name.

    No need to trust every website just because it has a job listing.

    Args:
        url: URL to check.
        company: Company name.

    Returns:
        True if the URL looks like a company-owned or company-specific
        recruitment page, False otherwise.
    """
    h = host_of(url)
    if is_aggregator(h):
        return False
    if is_ats(h):
        return ats_evidence(url, company)
    return company_match(h, company)


def _title_variants(t):
    """
    Makes a few versions of a job title.

    Removes HTML entities, bracketed text, and whatever comes after
    common separators like '-' or 'at'. Then cleans up the text.

    Job titles can be written in all sorts of ways. Better to have
    a few versions ready than argue over punctuation.

    Args:
        t: Original job title.

    Returns:
        A set of cleaned, lowercase title variations.
    """
    t = htmlmod.unescape(t or "")
    vs = {t, re.sub(r"\(.*?\)|\[.*?\]", " ", t), re.split(r"\s[-–—|@:]\s|\sat\s", t)[0]}
    out = set()
    for v in vs:
        n = re.sub(r"\s+", " ", re.sub(r"[^a-z0-9+#. ]", " ", v.lower())).strip()
        if n:
            out.add(n)
    return out


def title_sim(a, b):
    """
    Checks how similar two job titles are.

    Tries different versions of both titles and compares them using
    string similarity and word overlap. Keeps the best score.

    Two titles don't have to look exactly the same to mean the same
    thing. People have enough trouble agreeing on job titles already.

    Args:
        a: First job title.
        b: Second job title.

    Returns:
        A similarity score between 0.0 and 1.0.
        Higher means the titles are more alike.
    """
    best = 0.0
    for x in _title_variants(a):
        for y in _title_variants(b):
            r = difflib.SequenceMatcher(None, x, y).ratio()
            tx, ty = set(x.split()), set(y.split())
            j = len(tx & ty) / len(tx | ty) if tx and ty else 0
            best = max(best, 0.5 * r + 0.5 * j)
    return best


def short_title(t):
    """
    Gets rid of the extra stuff in a job title.

    Removes anything inside brackets and cuts off the rest after
    separators like '-' or 'at'. Also cleans up extra spaces.

    Just keeps the part people actually need to read.
    No reason to make a title longer than it needs to be.

    Args:
        t: Original job title.

    Returns:
        A shortened, cleaned-up job title.
    """
    t = htmlmod.unescape(t or "")
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", t)
    t = re.split(r"\s[-–—|@:]\s|\sat\s", t)[0]
    return re.sub(r"\s+", " ", t).strip() or t


@lru_cache(maxsize=4096)
def _term_re(term):
    """
    Compiles a regex to match a term without catching parts of other words.

    Escapes special regex characters and adds boundaries around the term.
    Also caches up to 4096 compiled patterns. Repeating the same work is
    pointless. We have better things to do.

    Args:
        term (str): The term to compile a regex for.

    Returns:
        re.Pattern: A compiled regex that matches the term as a whole.
    """
    return re.compile(r"(?<![a-z0-9])" + re.escape(term) + r"(?![a-z0-9])")


def has_term(blob, term):
    """
    Checks whether a term exists in the given text as a whole word.

    Uses the cached regex pattern to avoid matching the term inside
    another word. Pretty straightforward. No need to overthink it.

    Args:
        blob (str): Text to search through.
        term (str): Term to look for.

    Returns:
        bool: True if the term is found, False otherwise.
    """
    return bool(_term_re(term).search(blob))


def role_terms(role):
    """
    Breaks a role into smaller, searchable terms.

    Splits the role wherever there's a '/', comma, or bracket.
    Converts everything to lowercase and throws away terms shorter
    than three characters. Nobody's going to miss those.

    Args:
        role (str): The job role or title to split.

    Returns:
        list[str]: A list of cleaned role terms.
    """
    parts = [x.strip().lower() for x in re.split(r"[/(),]", role)]
    return [x for x in parts if len(x) > 2]


def edu_terms(e):
    """
    Breaks an education requirement into searchable terms.

    Removes whatever is inside parentheses, splits alternatives by '/',
    and keeps both the original term and a version without periods.
    Gets rid of duplicates too. No point checking the same thing twice.

    Args:
        e (str): Education requirement or qualification.

    Returns:
        list[str]: Unique, lowercase education terms with at least
            three characters.
    """
    cleaned = re.sub(r"\(.*?\)", "", e)
    out = set()
    for part in cleaned.split("/"):
        p = part.strip().lower()
        for v in (p, p.replace(".", "")):
            if len(v) >= 3:
                out.add(v)
    return list(out)


def parse_date(s):
    """
    Tries to turn a string into a date.

    Takes the first 10 characters and expects YYYY-MM-DD.
    If the date is invalid or something goes wrong, returns None.
    Not every string deserves to become a date.

    Args:
        s (str): The date value to parse.

    Returns:
        datetime | None: Parsed datetime object, or None if parsing fails.
    """
    try:
        return datetime.strptime(str(s)[:10], "%Y-%m-%d")
    except Exception:
        return None
