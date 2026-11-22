import re

# Extra job sites for targeted searches and employer-link discovery.
# Valid domains are normalized, validated, and automatically added to 
# the crawler's aggregator and seed lists.
_RAW_SEARCH_PEPPERS = [
    "campustocareer.info",
    "jobcore.in",
    "jobcode.in",
    "careervisn.short.gy",
]


def _normalize_pepper(raw):
    """
    Cleans up a search domain.

    Takes whatever was entered and strips away site:, the URL scheme,
    www, and any paths or query parameters. Then checks whether the
    remaining value looks like a valid domain with a proper TLD.

    If it's invalid, returns None. Better to catch that here than spend
    time wondering why a search isn't working. Seriously, just enter
    the domain properly.

    Args:
        raw (str): Original entry from the search domain list.

    Returns:
        str | None: Cleaned lowercase domain, or None if the entry is invalid.
    """
    s = (raw or "").strip().lower()
    s = re.sub(r"^site:", "", s)
    s = re.sub(r"^https?://", "", s)
    s = re.sub(r"^www\.", "", s)
    s = s.split("/")[0].split("?")[0].strip()
    return s if re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", s) and len(s.rsplit(".", 1)[1]) >= 2 else None


# Clean the list, remove duplicates, and keep invalid entries separate.
# No reason to search the same domain twice. That'd just waste time.
SEARCH_PEPPERS, REJECTED_PEPPERS = [], []
for _raw in _RAW_SEARCH_PEPPERS:
    _p = _normalize_pepper(_raw)
    if _p and _p not in SEARCH_PEPPERS:
        SEARCH_PEPPERS.append(_p)
    elif not _p:
        REJECTED_PEPPERS.append(_raw)


# Job boards and recruitment platforms.
# Good for finding job listings, but don't treat them as company websites.
# Peppers get added at the bottom, so they never need to be listed twice.
AGG_BASES = {
    "naukri.com", "indeed.com", "indeed.co.in", "linkedin.com", "glassdoor.com", "glassdoor.co.in", "internshala.com",
    "freshersworld.com", "freshergo.in", "onefresher.com", "getfirsthire.com", "gofresher.co.in", "fresherify.com",
    "freshersnow.com", "apna.co", "shine.com", "timesjobs.com", "foundit.in", "monster.com", "monsterindia.com",
    "instahyre.com", "cutshort.io", "hirist.tech", "hirist.com", "wellfound.com", "angel.co", "unstop.com",
    "ziprecruiter.com", "simplyhired.com", "jooble.org", "talent.com", "careerjet.co.in", "careerjet.com",
    "adzuna.in", "adzuna.com", "whatjobs.com", "hirect.in", "workindia.in", "quikr.com", "olx.in", "jobhai.com",
    "jobisjob.co.in", "betterteam.com", "remoteok.com", "weworkremotely.com", "dice.com", "careers360.com",
    "letsintern.com", "ncs.gov.in", "freshersvoice.com", "sarkariresult.com", "jobsora.com", "learn4good.com",
    "indiajobs.com", "jobrapido.com", "recruit.net", "ambitionbox.com", "jobsdb.com", "seek.com.au", "reed.co.uk",
    "totaljobs.com", "naukrigulf.com", "bebee.com", "lensa.com", "jobgether.com", "himalayas.app", "builtin.com",
    "angellist.com", "geekwall.in", "jobsforfreshers.in", "freshersjobsadda.com", "offcampusjobs4u.com",
} | set(SEARCH_PEPPERS)

# Social media, business directories, and general information websites.
# Might help with research, but they're not official company destinations.
INFO_BASES = {
    "facebook.com", "twitter.com", "x.com", "instagram.com", "youtube.com", "wikipedia.org", "reddit.com",
    "quora.com", "pinterest.com", "crunchbase.com", "zaubacorp.com", "tofler.in", "mouthshut.com", "justdial.com",
    "sulekha.com", "indiamart.com", "bloomberg.com", "zoominfo.com", "rocketreach.co", "dnb.com", "owler.com",
    "medium.com", "t.me", "whatsapp.com", "telegram.me", "blogspot.com", "wordpress.com", "bing.com",
    "duckduckgo.com", "yahoo.com", "google.co.in", "tiktok.com", "naukri.com",
}

# All domains that shouldn't be treated as actual company websites.
# Just combines the two lists above. Saves repeating the same checks.
NON_COMPANY_BASES = AGG_BASES | INFO_BASES

# Known ATS platforms.
# Companies use these to host their job listings and application pages.
# Need to recognize them when looking for direct application links.
# Job boards do not belong here. A board is not an ATS. It just has opinions.
ATS_BASES = {
    "greenhouse.io", "lever.co", "myworkdayjobs.com", "smartrecruiters.com", "ashbyhq.com", "workable.com",
    "icims.com", "jobvite.com", "taleo.net", "oraclecloud.com", "successfactors.com", "successfactors.eu",
    "recruitee.com", "breezy.hr", "bamboohr.com", "freshteam.com", "zohorecruit.com", "zohorecruit.in",
    "darwinbox.in", "darwinbox.com", "pinpointhq.com", "personio.de", "personio.com", "teamtailor.com",
    "keka.com", "workdayjobs.com", "eightfold.ai", "phenompeople.com", "avature.net", "rippling.com",
}

# URL shorteners. Listing sites love hiding the real apply link behind one.
# We follow these to see where they actually go before trusting them.
SHORTENERS = {"bit.ly", "tinyurl.com", "t.co", "lnkd.in", "goo.gl", "ow.ly", "cutt.ly", "rebrand.ly", "is.gd",
              "rb.gy", "shorturl.at"}

# Form builders and link hubs. An application form on Google Forms is not a company job post.
FORM_HOSTS = {"forms.gle", "docs.google.com", "drive.google.com", "forms.office.com", "typeform.com",
              "airtable.com", "notion.site", "linktr.ee", "wa.me", "t.me"}

# Domains the crawler shouldn't visit.
# Search engines and social platforms mostly. Nothing useful to crawl here.
CRAWL_BLOCKED = {
    "google.com", "bing.com", "duckduckgo.com", "yahoo.com", "facebook.com", "twitter.com", "x.com",
    "instagram.com", "youtube.com", "wikipedia.org", "reddit.com", "quora.com", "pinterest.com",
    "whatsapp.com", "t.me", "medium.com", "play.google.com", "tiktok.com",
}

# Words that don't help much when identifying a company.
# Things like 'technology', 'solutions', and 'services' are too common.
# Ignore them when comparing company names with domains.
GENERIC_NAME_WORDS = {
    "global", "software", "digital", "technologies", "technology", "solutions", "systems", "services",
    "consulting", "group", "india", "tech", "info", "infotech", "the", "data", "cloud", "networks", "labs",
    "innovations", "private", "limited", "pvt", "ltd", "inc", "llc", "llp", "corp", "corporation", "company",
}

# Common legal endings in company names.
# Remove these before comparing names. Pvt Ltd, Inc, etc. aren't useful
# for figuring out whether two names belong to the same company.
COMPANY_SUFFIXES = {"pvt", "private", "ltd", "limited", "inc", "llc", "llp", "corp", "corporation", "co", "company",
                    "plc", "gmbh", "opc", "pte", "india", "incorporated", "ltd.", "pvt."}

# Starting websites for job searches in India. Mostly job boards. 
# Use them to collect job details, not as final application destinations. 
# Verify the actual company link later.
SEED_SOURCES_INDIA = [
    "https://www.freshergo.in", "https://onefresher.com", "https://getfirsthire.com", "https://gofresher.co.in",
    "https://fresherify.com", "https://www.freshersworld.com", "https://internshala.com/jobs",
    "https://apna.co/jobs/freshers-jobs", "https://www.freshersnow.com", "https://www.shine.com",
    "https://www.timesjobs.com", "https://www.foundit.in", "https://www.naukri.com/fresher-jobs",
    "https://in.indeed.com/jobs?q=fresher", "https://cutshort.io", "https://www.instahyre.com",
    "https://unstop.com/jobs", "https://wellfound.com", "https://www.glassdoor.co.in",
]

# Starting websites for searches outside India.
# General and remote-job platforms. Enough to get things moving.
SEED_SOURCES_GLOBAL = [
    "https://www.indeed.com", "https://www.glassdoor.com", "https://www.monster.com",
    "https://www.ziprecruiter.com", "https://wellfound.com", "https://remoteok.com",
    "https://weworkremotely.com", "https://www.simplyhired.com",
]

# Keywords that make a URL look worth crawling.
# Give these links a higher priority. Jobs and careers are what we're after.
URL_HINTS = ["job", "career", "vacanc", "recruit", "hiring", "opening", "apply", "fresher", "intern",
             "walk-in", "walkin", "opportunit", "employment", "work-with-us", "join-us"]

# Keywords that suggest a link leads to a company's careers page.
# Check these when scanning company websites for recruitment pages.
CAREER_HINTS = ["career", "jobs", "join us", "join-us", "work with us", "work-with-us", "opportunit", "hiring",
                "openings", "vacanc", "recruit"]

# File types that aren't useful for this crawler.
# Skip images, documents, scripts, archives, and other unnecessary files.
# No point downloading things we won't use.
BAD_EXT = (".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".ico", ".pdf", ".zip", ".rar", ".exe", ".mp3",
           ".mp4", ".avi", ".mov", ".css", ".js", ".xml", ".json", ".doc", ".docx", ".xls", ".xlsx", ".ppt",
           ".pptx", ".woff", ".woff2", ".ttf", ".apk", ".dmg")

# Phrases that usually mean a job posting is closed or expired.
# Reject these listings. No point keeping jobs nobody can apply for.
CLOSED_PHRASES = [
    "no longer accepting", "no longer available", "position has been filled", "job has expired",
    "this job is closed", "position is closed", "job posting has expired", "no longer open",
    "applications are closed", "this job is no longer", "job not found", "position is no longer",
]

# Patterns for extracting company identifiers from ATS URLs.
# Each key is the ATS platform, and its regex captures the company slug.
# Needed to look up job listings through the platform's API.
ATS_PATTERNS = {
    "greenhouse": r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?([A-Za-z0-9_\-]+)",
    "lever": r"jobs\.lever\.co/([A-Za-z0-9_\-\.]+)",
    "smartrecruiters": r"(?:jobs|careers)\.smartrecruiters\.com/([A-Za-z0-9_\-]+)",
    "ashby": r"jobs\.ashbyhq\.com/([A-Za-z0-9_\-\.]+)",
}
