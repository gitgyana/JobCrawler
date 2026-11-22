import html as htmlmod
import json
import sys
import warnings
from urllib.parse import urljoin

try:
    from bs4 import BeautifulSoup
except ImportError:
    sys.exit("Missing dependencies. Run:  pip install beautifulsoup4")

warnings.filterwarnings("ignore")


# Based on schema.org JSON-LD


def _txt(v):
    """
    Tries to turn a value into readable text.

    Handles strings, numbers, dictionaries, and lists. For dictionaries,
    looks for 'name' or '@value'. For lists, joins the non-empty values
    with commas. Anything it doesn't understand gets an empty string.

    Can't make sense of everything. At least it fails quietly.

    Args:
        v (Any): The value to convert into text.

    Returns:
        str: A cleaned text representation of the value, or an empty
            string if the value isn't supported.
    """
    if v is None:
        return ""
    if isinstance(v, str):
        return v.strip()
    if isinstance(v, (int, float)):
        return str(v)
    if isinstance(v, dict):
        return _txt(v.get("name") or v.get("@value") or "")
    if isinstance(v, list):
        return ", ".join(x for x in (_txt(i) for i in v) if x)
    return ""


def _iter_nodes(x, depth=0):
    """
    Walks through nested lists and dictionaries and yields every dictionary.

    Keeps digging into nested structures, but stops after depth 8.
    No need to explore forever. It's just JSON, not some hidden treasure.

    Args:
        x (Any): The nested list or dictionary to traverse.
        depth (int, optional): Current recursion depth. Defaults to 0.

    Yields:
        dict: Each dictionary found during traversal.
    """
    if depth > 8:
        return
    if isinstance(x, list):
        for i in x:
            yield from _iter_nodes(i, depth + 1)
    elif isinstance(x, dict):
        yield x
        for v in x.values():
            if isinstance(v, (list, dict)):
                yield from _iter_nodes(v, depth + 1)


def _is_jobposting(n):
    """
    Checks whether a node is marked as a JobPosting.

    Looks at '@type' and accepts both a plain string and a list of types.
    Either way, if JobPosting is in there, we're good.

    Args:
        n (dict): The structured data node to check.

    Returns:
        bool: True if the node represents a JobPosting, False otherwise.
    """
    t = n.get("@type")
    return t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t)


def _location(node):
    """
    Figures out where the job is located.

    Checks jobLocation, handles both single locations and lists, and
    picks out the city, region, and country when available. Also marks
    the job as Remote if it's listed as TELECOMMUTE.

    Some jobs have multiple locations. Apparently choosing one was
    too difficult.

    Args:
        node (dict): JobPosting structured data containing location details.

    Returns:
        tuple[str, str]:
            - str: Combined job locations, separated by semicolons.
            - str: Country name, or an empty string if unavailable.
    """
    parts, country = [], ""
    jl = node.get("jobLocation")
    for loc in (jl if isinstance(jl, list) else [jl]):
        if isinstance(loc, str):
            parts.append(loc)
            continue
        if not isinstance(loc, dict):
            continue
        addr = loc.get("address", loc)
        if isinstance(addr, str):
            parts.append(addr)
        elif isinstance(addr, dict):
            seg = [_txt(addr.get(k)) for k in ("addressLocality", "addressRegion", "addressCountry")]
            parts.append(", ".join(s for s in seg if s))
            country = country or _txt(addr.get("addressCountry"))
    if str(node.get("jobLocationType", "")).upper() == "TELECOMMUTE":
        parts.append("Remote")
    return "; ".join(p for p in parts if p), country


def extract_jobs(soup, page_url):
    """
    Extracts job listings hidden in a page's structured data.

    Goes through JSON-LD scripts, finds JobPosting entries, and pulls
    out the title, company, location, dates, employment type, description,
    and application URL.

    Handles nested data, broken JSON, missing fields, HTML descriptions,
    and relative URLs. Because apparently a job listing can't just be
    a job listing.

    Args:
        soup (BeautifulSoup): Parsed HTML page.
        page_url (str): URL of the page, used to resolve relative job URLs.

    Returns:
        list[dict]: Extracted job listings, each containing:
            - title (str): Job title.
            - company (str): Hiring company name.
            - company_url (str): Company's website URL.
            - location (str): Job location or locations.
            - country (str): Job country.
            - posted (str): Job posting date.
            - valid_through (str): Application validity date.
            - emp_type (str): Employment type.
            - desc (str): Plain-text job description, limited to 2000 characters.
            - url (str): Absolute job listing URL.
    """
    jobs = []
    for tag in soup.find_all("script", type="application/ld+json"):
        raw = tag.string or tag.get_text() or ""
        if "JobPosting" not in raw:
            continue
        try:
            data = json.loads(raw, strict=False)
        except Exception:
            continue
        for n in _iter_nodes(data):
            if not _is_jobposting(n):
                continue
            title = _txt(n.get("title"))
            if not title:
                continue
            org = n.get("hiringOrganization")
            company = _txt(org.get("name")) if isinstance(org, dict) else _txt(org)
            curl = ""
            if isinstance(org, dict):
                c = org.get("sameAs") or org.get("url") or ""
                curl = c[0] if isinstance(c, list) and c else (c if isinstance(c, str) else "")
            loc, country = _location(n)
            desc = _txt(n.get("description"))
            if desc:
                desc = BeautifulSoup(htmlmod.unescape(desc), "html.parser").get_text(" ", strip=True)[:2000]
            url = _txt(n.get("url"))
            url = urljoin(page_url, url) if url else ""
            jobs.append(dict(
                title=htmlmod.unescape(title), company=htmlmod.unescape(company), company_url=curl,
                location=loc, country=country, posted=_txt(n.get("datePosted")),
                valid_through=_txt(n.get("validThrough")),
                emp_type=_txt(n.get("employmentType")).replace("_", " "), desc=desc, url=url,
            ))
    return jobs
