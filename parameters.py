import itertools
import random
import re
import warnings
from dataclasses import dataclass, field

from options import DEFAULT_ROLES, DEFAULT_EXPERIENCE, DEFAULT_JOB_TYPES, DEFAULT_EDUCATION, ROLES, EXPERIENCE, JOB_TYPES, WORK_MODES, COMPANY_TYPES, EDUCATION, SKILLS, POSTED_WITHIN, INDIA_STATES, INDIA_CITIES, EXP_QUERY
from helpers import role_terms

warnings.filterwarnings("ignore")


@dataclass
class Params:
    """
    Holds all the filters used for a job search.

    Keeps track of what kind of job we're looking for, where we're
    willing to work, and all the other conditions. Defaults are already
    provided for the common stuff. No need to fill everything manually.

    Attributes:
        roles (list): Job roles to search for.
        experience (list): Required experience levels.
        job_types (list): Employment types such as Full-time or Internship.
        work_modes (list): Work arrangements such as Remote or Hybrid.
        company_types (list): Preferred company categories.
        education (list): Education qualifications.
        skills (list): Required or preferred skills.
        extra_keywords (list): Additional search keywords.
        salary (str): Expected salary range or requirement.
        posted_within (str): How recently the job should have been posted.
        country (str): Target country. Defaults to India.
        states (list): Preferred states.
        cities (list): Preferred cities.

    Methods:
        locations(): Returns cities if available, otherwise states.
            Falls back to the country if neither is provided.
    """

    roles: list = field(default_factory=lambda: list(DEFAULT_ROLES))
    experience: list = field(default_factory=lambda: list(DEFAULT_EXPERIENCE))
    job_types: list = field(default_factory=lambda: list(DEFAULT_JOB_TYPES))
    work_modes: list = field(default_factory=list)
    company_types: list = field(default_factory=list)
    education: list = field(default_factory=lambda: list(DEFAULT_EDUCATION))
    skills: list = field(default_factory=list)
    extra_keywords: list = field(default_factory=list)
    salary: str = ""
    posted_within: str = "Any time"
    country: str = "India"
    states: list = field(default_factory=list)
    cities: list = field(default_factory=list)

    def locations(self):
        """
        Gets the locations to use for the job search.

        Cities take priority over states. If neither is selected,
        just use the country. Simple enough. No need to search
        everywhere when the user already knows where they want to go.

        Returns:
            list: Cities, states, or the country as a fallback.
        """
        return (self.cities + self.states) or [self.country]


def ask_multi(title, options, default, allow_custom=True):
    """
    Asks the user to pick multiple options from a list.

    Shows the available choices and accepts numbers, 'a' for all,
    or 'n' for none. Custom text is allowed if enabled.

    Pressing Enter keeps the default selection. At least this way,
    people can change their minds without starting over.

    Args:
        title (str): Heading displayed above the options.
        options (list): Available choices to display.
        default (list): Selections to use when the user presses Enter
            or provides no valid selection.
        allow_custom (bool, optional): Whether to accept options typed
            manually. Defaults to True.

    Returns:
        list: Unique selected options, preserving their input order.
            Returns the default selection if no valid choices are entered.
    """
    print(f"\n--- {title} ---")
    for i, o in enumerate(options, 1):
        print(f"  {i:>2}. {o}")
    print(f"  [Enter] default = {', '.join(default) if default else 'ANY / none'}")
    print("  Type numbers (e.g. 1,3,5), 'a' = all, 'n' = none/any" + (", or your own text." if allow_custom else "."))
    raw = input("> ").strip()
    if not raw:
        return list(default)
    low = raw.lower()
    if low in ("a", "all"):
        return list(options)
    if low in ("n", "none", "any"):
        return []
    out = []
    for tok in re.split(r"[,;]", raw):
        tok = tok.strip()
        if not tok:
            continue
        if tok.isdigit() and 1 <= int(tok) <= len(options):
            out.append(options[int(tok) - 1])
        elif allow_custom and not tok.isdigit():
            out.append(tok)
    return list(dict.fromkeys(out)) or list(default)


def ask_text(prompt, default=""):
    """
    Asks the user for a text input.

    Shows the default value and uses it if the user just presses Enter.
    Otherwise, takes whatever they typed after removing extra spaces.

    Not every question needs a complicated answer. Sometimes Enter is enough.

    Args:
        prompt (str): The question or message displayed to the user.
        default (str, optional): Value to use when no input is provided.
            Defaults to an empty string.

    Returns:
        str: User input, or the default value if left blank.
    """
    raw = input(f"\n{prompt} [Enter = {default if default else 'none'}]\n> ").strip()
    return raw or default


def collect_params():
    """
    Collects all the user's job search preferences.

    Starts with the default settings, then walks through each filter:
    job roles, experience, job type, work mode, company type, education,
    skills, salary, posting date, and location.

    India gets special treatment with separate state and city selections.
    Other countries get a simple comma-separated location input.

    Pressing Enter keeps the defaults wherever available. Nobody wants
    to answer the same questions every single time.

    Returns:
        Params: A Params object containing all the selected search filters.
    """
    p = Params()
    print("-|^_^|-" * 10)
    print(" DIRECT COMPANY JOB LINK FINDER - set your search filters")
    print(" Press Enter on any question to accept the DEFAULT")
    print(" (Default: India | CS/IT jobs | Freshers)")
    print("-|^_^|-" * 10)
    p.roles = ask_multi("JOB ROLE / TITLE", ROLES, DEFAULT_ROLES)
    p.experience = ask_multi("EXPERIENCE LEVEL", EXPERIENCE, DEFAULT_EXPERIENCE, allow_custom=False)
    p.job_types = ask_multi("JOB TYPE", JOB_TYPES, DEFAULT_JOB_TYPES)
    p.work_modes = ask_multi("WORK MODE", WORK_MODES, [])
    p.company_types = ask_multi("COMPANY TYPE (used for discovery queries)", COMPANY_TYPES, [])
    p.education = ask_multi("EDUCATION / QUALIFICATION", EDUCATION, DEFAULT_EDUCATION)
    p.skills = ask_multi("SKILLS / TECHNOLOGIES", SKILLS, [])
    kw = ask_text("EXTRA KEYWORDS (comma separated, e.g. 'walk-in, campus drive')", "")
    p.extra_keywords = [k.strip() for k in kw.split(",") if k.strip()]
    p.salary = ask_text("SALARY (free text, used for discovery queries, e.g. '3 LPA')", "")
    pw = ask_multi("POSTED WITHIN", list(POSTED_WITHIN.keys()), ["Any time"], allow_custom=False)
    p.posted_within = pw[0] if pw else "Any time"
    print("\n" + "-" * 70 + "\n LOCATION FILTERS\n" + "-" * 70)
    p.country = ask_text("COUNTRY", "India")
    if p.country.strip().lower() in ("india", "in", "bharat"):
        p.country = "India"
        p.states = ask_multi("INDIAN STATE / UT (Enter = whole India)", INDIA_STATES, [])
        p.cities = ask_multi("INDIAN CITY (Enter = whole India)", INDIA_CITIES, [])
    else:
        raw = ask_text("STATES / CITIES / REGIONS in that country (comma separated)", "")
        p.cities = [x.strip() for x in raw.split(",") if x.strip()]
    return p


def build_queries(p, n):
    """
    Builds a bunch of search queries from the user's job preferences.

    Combines job roles, experience levels, and locations, then shuffles
    them so the same combinations don't always get searched first.
    Adds job type, work mode, skills, company type, keywords, and salary
    randomly to keep the queries varied.

    Takes only the first n combinations. There's no point making a
    thousand queries if we're only going to use a few.

    Args:
        p (Params): User's job search preferences.
        n (int): Maximum number of queries to generate.

    Returns:
        list[str]: Generated search queries ready to be used for discovery.
    """
    roles = [role_terms(r)[0] for r in p.roles if role_terms(r)] or ["software developer"]
    exps = [EXP_QUERY.get(e, e) for e in p.experience] or [""]
    combos = list(itertools.product(roles, exps, p.locations()))
    random.shuffle(combos)
    out = []
    for role, exp, loc in combos[:n]:
        parts = [exp, role]
        if p.job_types and random.random() < 0.5:
            parts.append(random.choice(p.job_types))
        if p.work_modes and random.random() < 0.6:
            parts.append(random.choice(p.work_modes))
        if p.skills and random.random() < 0.6:
            parts.append(random.choice(p.skills))
        if p.company_types and random.random() < 0.4:
            parts.append(random.choice(p.company_types))
        if p.extra_keywords:
            parts.append(random.choice(p.extra_keywords))
        if p.salary and random.random() < 0.4:
            parts.append(p.salary)
        parts += ["jobs in", loc]
        out.append(" ".join(x for x in parts if x))
    return out
