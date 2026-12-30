import time
import json
import os
import re
import shutil
import argparse
from html import unescape
from html.parser import HTMLParser
from urllib.parse import quote_plus, urlencode, urljoin
import requests
import unicodedata
from concurrent.futures import ThreadPoolExecutor, as_completed

# ==========================================
# CONFIGURATION & SECRETS
# ==========================================
# Reads webhook from GitHub Actions secrets or local environment variable
DISCORD_WEBHOOK_URL = os.getenv("DISCORD_WEBHOOK_URL", "YOUR_DISCORD_WEBHOOK_URL_HERE")
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
HISTORY_FILE = os.getenv("HISTORY_FILE", os.path.join(BASE_DIR, "seen_jobs.local.json"))
JOBS_CACHE_FILE = os.getenv("JOBS_CACHE_FILE", os.path.join(BASE_DIR, "jobs_cache.json"))
COMPANIES_FILE = os.path.join(BASE_DIR, "companies.json")

# Pre-compiled regex patterns for performance
REGEX_WORD_BOUNDARY = r"(?<!\w){}(?!\w)"
REGEX_NORMALIZE = re.compile(r"[^a-z0-9]+")
REGEX_TAG_REMOVAL = re.compile(r"<[^>]+>")
REGEX_ICIMS_CARD = re.compile(r'<li class="iCIMS_JobCardItem">(.*?)</li>', re.S)
REGEX_ICIMS_TITLE = re.compile(r'<a href="([^"]+/jobs/[^" ]+)"[^>]*>.*?<h3[^>]*>(.*?)</h3>', re.S | re.I)
REGEX_ICIMS_LOCATION = re.compile(r'<dd class="iCIMS_JobHeaderData"[^>]*>.*?<span[^>]*>\s*(.*?)\s*</span>', re.S | re.I)
REGEX_ICIMS_JOB_ID = re.compile(r"/jobs/(\d+)")


def discord_is_configured():
    return bool(DISCORD_WEBHOOK_URL) and DISCORD_WEBHOOK_URL != "YOUR_DISCORD_WEBHOOK_URL_HERE"


def load_target_companies():
    with open(COMPANIES_FILE, "r", encoding="utf-8") as f:
        companies = json.load(f)

    if not isinstance(companies, dict):
        raise ValueError("companies.json must contain an object of company configurations")

    return companies


TARGET_COMPANIES = load_target_companies()

# ==========================================
# TARGETING PARAMETERS
# ==========================================

TITLE_INCLUDE = [
    "software engineer",
    "software engineering",
    "software development engineer",
    "software engineering intern",
    "software engineer intern",
    "software developer intern",
    "engineering intern",
    "sde",
    "sw engineer",
    "backend",
    "frontend",
    "full stack",
    "fullstack",
    "systems engineer",
    "platform engineer",
    "infrastructure engineer",
    "developer",
]

# Excludes high-level executive management
TITLE_EXCLUDE = [
    "principal",
    "distinguished",
    "director",
    "vp",
    "head of",
    "manager",
]

LOCATION_INCLUDE = [
    "research triangle",
    "rtp",
    "raleigh",
    "durham",
    "chapel hill",
    "morrisville",
    "cary",
    "nc",
    "north carolina",
    "boston",
    "massachusetts",
    "mass",
    "ma",
    "remote",
    "united states",
    "usa",
    "us -",
]

LOCATION_EXCLUDE = [
    # Canada
    "canada", "canadian", "toronto", "vancouver", "montreal", "montréal",
    "ottawa", "calgary", "edmonton", "quebec", "ontario", "alberta",
    "british columbia", "manitoba", "saskatchewan", "nova scotia",
    "new brunswick", "waterloo", "halifax", "victoria", "winnipeg",
    "mississauga", "brampton", "hamilton", "kitchener", "surrey", "burnaby",
    # UK & Europe
    "uk", "united kingdom", "london", "england", "scotland", "wales",
    "europe", "emea", "germany", "berlin", "munich", "frankfurt",
    "france", "paris", "ireland", "dublin", "poland", "warsaw",
    "krakow", "netherlands", "amsterdam", "spain", "madrid", "barcelona",
    "italy", "milan", "rome", "sweden", "stockholm", "switzerland",
    "zurich", "geneva", "austria", "vienna", "denmark", "copenhagen",
    "lithuania", "vilnius", "romania", "bucharest", "czech", "prague",
    "hungary", "budapest", "portugal", "lisbon", "norway", "oslo",
    "finland", "helsinki", "belgium", "brussels", "greece", "athens",
    # Asia & Pacific
    "india", "bengaluru", "bangalore", "hyderabad", "mumbai", "delhi",
    "pune", "gurgaon", "noida", "chennai", "apac", "australia", "sydney",
    "melbourne", "brisbane", "japan", "tokyo", "china", "beijing",
    "shanghai", "shenzhen", "singapore", "taiwan", "taipei", "korea",
    "seoul", "new zealand", "auckland", "philippines", "manila",
    "vietnam", "indonesia", "jakarta", "malaysia",
    # Middle East & Latin America
    "israel", "tel aviv", "latam", "mexico", "mexico city", "brazil",
    "sao paulo", "argentina", "buenos aires", "colombia", "bogota",
    "chile", "santiago", "costa rica", "dubai", "uae"
]

US_STATE_NAMES = [
    "alabama", "alaska", "arizona", "arkansas", "california", "colorado",
    "connecticut", "delaware", "florida", "georgia", "hawaii", "idaho",
    "illinois", "indiana", "iowa", "kansas", "kentucky", "louisiana",
    "maine", "maryland", "massachusetts", "michigan", "minnesota",
    "mississippi", "missouri", "montana", "nebraska", "nevada",
    "new hampshire", "new jersey", "new mexico", "new york",
    "north carolina", "north dakota", "ohio", "oklahoma", "oregon",
    "pennsylvania", "rhode island", "south carolina", "south dakota",
    "tennessee", "texas", "utah", "vermont", "virginia", "washington",
    "west virginia", "wisconsin", "wyoming", "district of columbia"
]

US_CITIES_AND_HUBS = [
    "san francisco", "sf", "bay area", "silicon valley", "san jose", "sunnyvale",
    "mountain view", "palo alto", "redwood city", "menlo park", "oakland",
    "seattle", "bellevue", "redmond", "austin", "dallas", "houston",
    "san antonio", "chicago", "new york city", "nyc", "manhattan",
    "brooklyn", "boston", "cambridge", "los angeles", "la", "san diego",
    "denver", "boulder", "atlanta", "philadelphia", "philly", "pittsburgh",
    "washington dc", "dc", "arlington", "reston", "mclean", "baltimore",
    "minneapolis", "salt lake city", "slc", "phoenix", "tempe", "portland",
    "miami", "orlando", "tampa", "nashville", "raleigh", "durham",
    "chapel hill", "cary", "morrisville", "charlotte", "rtp",
    "research triangle"
]

US_STATE_CODES = [
    "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA",
    "HI", "ID", "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD",
    "MA", "MI", "MN", "MS", "MO", "MT", "NE", "NV", "NH", "NJ",
    "NM", "NY", "NC", "ND", "OH", "OK", "OR", "PA", "RI", "SC",
    "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV", "WI", "WY", "DC"
]


# Pre-compile location regexes
_LOCATION_EXCLUDE_REGEX = [re.compile(REGEX_WORD_BOUNDARY.format(re.escape(term)), re.I) for term in LOCATION_EXCLUDE]
_US_STATE_NAMES_REGEX = [re.compile(REGEX_WORD_BOUNDARY.format(re.escape(term)), re.I) for term in US_STATE_NAMES]
_US_CITIES_REGEX = [re.compile(REGEX_WORD_BOUNDARY.format(re.escape(term)), re.I) for term in US_CITIES_AND_HUBS]

_STATE_CODE_PATTERN = rf"(?:,\s*|[-/]\s*|\(\s*|;\s*|\bUS\s*[-/]?\s*)({'|'.join(US_STATE_CODES)})(?:\s*[,;)]|\s+[-/]\s*|\s+(?:USA?|United States)\b|\s*$)"
_STATE_CODE_REGEX = re.compile(_STATE_CODE_PATTERN, re.I)

_US_EXPLICIT_REGEX = re.compile(
    r"(?<!\w)(?:united states|usa|u\.s\.a\.|u\.s\.|us - remote|remote - us|us remote|remote in us|remote in the us|remote, us|remote, united states)(?!\w)",
    re.I
)

_CANADIAN_PROVINCE_CODE_REGEX = re.compile(
    r"\b(?:on|bc|ab|qc|mb|sk|ns|nb|nl|pe)\b(?:\s*,\s*ca\b|\s+only\b)",
    re.I
)


def has_genuine_us_indicator(text):
    if _US_EXPLICIT_REGEX.search(text):
        return True
    if any(r.search(text) for r in _US_CITIES_REGEX):
        return True
    if any(r.search(text) for r in _US_STATE_NAMES_REGEX):
        return True
    match = _STATE_CODE_REGEX.search(text)
    if match:
        code = match.group(1).upper()
        if code == "CA":
            if not any(can_term in text.lower() for can_term in ["toronto", "vancouver", "ontario", "on,", "ottawa", "canada"]):
                return True
        else:
            return True
    if re.search(r"(?<!\w)(?:US|USA|United States)(?!\w)", text):
        return True
    return False


# ==========================================
# MATCHING LOGIC
# ==========================================
def is_us_location(location):
    raw_loc = str(location).strip()
    if not raw_loc:
        return False

    norm_loc = unicodedata.normalize('NFKD', raw_loc).encode('ascii', 'ignore').decode('utf-8')

    # Exclude any location containing foreign countries, cities, or provinces (e.g. Canada, UK, India)
    if any(r.search(norm_loc) for r in _LOCATION_EXCLUDE_REGEX):
        return False
    if _CANADIAN_PROVINCE_CODE_REGEX.search(norm_loc):
        return False

    # Must contain a verified US location indicator (US city, state name, or contextual state code)
    return has_genuine_us_indicator(norm_loc)



def is_matching_job(job):
    title = job["title"].lower()
    location = job["location"].lower()

    # Title check
    if not any(kw in title for kw in TITLE_INCLUDE):
        return False

    if any(kw in title for kw in TITLE_EXCLUDE):
        return False

    # Location check - must be US and in LOCATION_INCLUDE list
    if not is_us_location(location):
        return False
    
    # Must match at least one location in LOCATION_INCLUDE
    if not any(contains_term(location, term) for term in LOCATION_INCLUDE):
        return False

    return True


def contains_term(text, term):
    """Check if term appears as a word boundary match in text."""
    normalized_text = REGEX_NORMALIZE.sub(" ", str(text).lower()).strip()
    normalized_term = REGEX_NORMALIZE.sub(" ", str(term).lower()).strip()
    if not normalized_term:
        return False
    return re.search(rf"(?<!\w){re.escape(normalized_term)}(?!\w)", normalized_text) is not None


# ==========================================
# API FETCHERS
# ==========================================
def fetch_greenhouse_jobs(company_key, config):
    """Fetch public jobs from Greenhouse ATS."""
    slug = config["slug"]
    display_name = config.get("display_name", company_key.capitalize())
    url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs"
    try:
        res = requests.get(url, timeout=10)
        if res.status_code != 200:
            print(f"[{display_name}] Greenhouse error: status {res.status_code}")
            return []
        data = res.json()
        return [
            {
                "id": f"gh_{item['id']}",
                "company": display_name,
                "title": item.get("title", "Unknown Title"),
                "location": item.get("location", {}).get("name", "Remote/Unspecified"),
                "url": item.get("absolute_url", ""),
            }
            for item in data.get("jobs", [])
        ]
    except Exception as e:
        print(f"[{display_name}] Greenhouse exception: {e}")
        return []


def fetch_lever_jobs(company_key, config):
    """Fetch public jobs from Lever ATS."""
    slug = config["slug"]
    display_name = config.get("display_name", company_key.capitalize())
    url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    try:
        res = requests.get(url, timeout=10)
        if res.status_code != 200:
            print(f"[{display_name}] Lever error: status {res.status_code}")
            return []
        data = res.json()
        return [
            {
                "id": f"lever_{item['id']}",
                "company": display_name,
                "title": item.get("text", "Unknown Title"),
                "location": item.get("categories", {}).get("location", "Remote/Unspecified"),
                "url": item.get("hostedUrl", ""),
            }
            for item in data
        ]
    except Exception as e:
        print(f"[{display_name}] Lever exception: {e}")
        return []


def fetch_ashby_jobs(company_key, config):
    """Fetch public jobs from Ashby ATS."""
    slug = config["slug"]
    display_name = config.get("display_name", company_key.capitalize())
    url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
    headers = {"User-Agent": "Mozilla/5.0"}
    try:
        res = requests.get(
            url,
            params={"includeCompensation": "true"},
            headers=headers,
            timeout=10,
        )
        if res.status_code != 200:
            print(f"[{display_name}] Ashby error: status {res.status_code}")
            return []
        data = res.json()
        jobs = []
        for item in data.get("jobs", []):
            if not item.get("isListed", True):
                continue
            location = item.get("location")
            if not location and isinstance(item.get("address"), dict):
                postal = item["address"].get("postalAddress", {})
                loc_parts = [postal.get("addressLocality"), postal.get("addressRegion"), postal.get("addressCountry")]
                location = ", ".join(p for p in loc_parts if p)
            if not location:
                location = "Remote/Unspecified"
            
            job_url = item.get("jobUrl") or item.get("applyUrl") or f"https://jobs.ashbyhq.com/{slug}/{item.get('id', '')}"
            jobs.append({
                "id": f"ashby_{item['id']}",
                "company": display_name,
                "title": item.get("title", "Unknown Title"),
                "location": location,
                "url": job_url,
                "description": item.get("descriptionPlain", ""),
                "is_remote": item.get("isRemote"),
                "workplace_type": item.get("workplaceType"),
                "compensation": item.get("compensation")
                or item.get("compensationTierSummary"),
            })
        return jobs
    except Exception as e:
        print(f"[{display_name}] Ashby exception: {e}")
        return []


class TalentBrewSearchParser(HTMLParser):
    """Extract job cards and pagination details from TalentBrew search HTML."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.jobs = []
        self._results_section_depth = 0
        self._current_job = None
        self._capture_title = False
        self._capture_location = False
        self._capture_total_pages = False
        self._total_pages_parts = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        classes = attributes.get("class", "").split()

        if tag == "section":
            if self._results_section_depth:
                self._results_section_depth += 1
            elif attributes.get("id") == "search-results-list":
                self._results_section_depth = 1

        if "pagination-total-pages" in classes:
            self._capture_total_pages = True

        if self._results_section_depth and tag == "a" and attributes.get("data-job-id"):
            self._current_job = {
                "id": attributes["data-job-id"],
                "path": attributes.get("href", ""),
                "title_parts": [],
                "location_parts": [],
            }

        if self._current_job:
            if tag == "h3":
                self._capture_title = True
            elif tag == "span" and "job-location" in classes:
                self._capture_location = True

    def handle_data(self, data):
        if self._capture_total_pages:
            self._total_pages_parts.append(data)
        if self._current_job:
            if self._capture_title:
                self._current_job["title_parts"].append(data)
            if self._capture_location:
                self._current_job["location_parts"].append(data)

    def handle_endtag(self, tag):
        if tag == "h3":
            self._capture_title = False
        elif tag == "span":
            self._capture_location = False
            if self._capture_total_pages:
                self._capture_total_pages = False
        elif tag == "a" and self._current_job:
            title = " ".join(" ".join(self._current_job["title_parts"]).split())
            location = " ".join(" ".join(self._current_job["location_parts"]).split())
            if title and self._current_job["id"] and self._current_job["path"]:
                self.jobs.append({
                    "id": self._current_job["id"],
                    "title": title,
                    "location": location or "Remote/Unspecified",
                    "path": self._current_job["path"],
                })
            self._current_job = None
            self._capture_title = False
            self._capture_location = False
        elif tag == "section" and self._results_section_depth:
            self._results_section_depth -= 1

    @property
    def total_pages(self):
        match = re.search(r"(\d+)\s*$", "".join(self._total_pages_parts).strip())
        return int(match.group(1)) if match else None


def fetch_talentbrew_jobs(company_key, config):
    """Fetch public job postings from a TalentBrew search page."""
    display_name = config.get("display_name", company_key.capitalize())
    base_url = config.get("base_url", "https://careers.netapp.com").rstrip("/")
    org_id = str(config["org_id"])
    search_text = str(config.get("search_text", "")).strip()
    max_pages = config.get("max_pages", 50)
    if not isinstance(max_pages, int) or max_pages < 1:
        print(f"[{display_name}] TalentBrew max_pages must be a positive integer")
        return []

    url = f"{base_url}/search-jobs"
    headers = {
        "Accept": "text/html",
        "User-Agent": "Mozilla/5.0",
    }
    jobs = []
    seen_ids = set()
    total_pages = 1

    for page_number in range(1, max_pages + 1):
        params = {"orgIds": org_id, "p": page_number}
        if search_text:
            params["k"] = search_text

        try:
            response = requests.get(url, params=params, headers=headers, timeout=10)
        except requests.RequestException as error:
            print(f"[{display_name}] TalentBrew request failed: {error}")
            return []

        if response.status_code != 200:
            print(f"[{display_name}] TalentBrew error: status {response.status_code}")
            return []

        parser = TalentBrewSearchParser()
        parser.feed(response.text)
        if page_number == 1:
            total_pages = parser.total_pages or 1
            if total_pages > max_pages:
                print(f"[{display_name}] TalentBrew capped at {max_pages} of {total_pages} pages")

        new_jobs_on_page = 0
        for item in parser.jobs:
            job_id = str(item["id"])
            if job_id in seen_ids:
                continue
            seen_ids.add(job_id)
            new_jobs_on_page += 1
            jobs.append({
                "id": f"talentbrew_{org_id}_{job_id}",
                "company": display_name,
                "title": item["title"],
                "location": item["location"],
                "url": urljoin(f"{base_url}/", item["path"]),
            })

        if not parser.jobs or not new_jobs_on_page or page_number >= min(total_pages, max_pages):
            break

    return jobs


def fetch_smartrecruiters_jobs(company_key, config):
    """Fetch public jobs and their descriptions from SmartRecruiters."""
    slug = config["slug"]
    display_name = config.get("display_name", company_key.capitalize())
    base_url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings"
    headers = {"Accept": "application/json", "User-Agent": "Mozilla/5.0"}
    jobs = []

    try:
        response = requests.get(
            base_url,
            params={"limit": 100, "offset": 0},
            headers=headers,
            timeout=10,
        )
        if response.status_code != 200:
            print(f"[{display_name}] SmartRecruiters error: status {response.status_code}")
            return []

        data = response.json()
        postings = data.get("content", []) if isinstance(data, dict) else []
        for item in postings:
            if not isinstance(item, dict):
                continue
            posting_id = item.get("id")
            if not posting_id:
                continue
            detail_response = requests.get(
                f"{base_url}/{posting_id}",
                headers=headers,
                timeout=10,
            )
            if detail_response.status_code != 200:
                print(
                    f"[{display_name}] SmartRecruiters detail error for "
                    f"{posting_id}: status {detail_response.status_code}"
                )
                continue

            detail = detail_response.json()
            if not isinstance(detail, dict):
                print(f"[{display_name}] SmartRecruiters returned invalid detail for {posting_id}")
                continue
            location_data = item.get("location") or {}
            if isinstance(location_data, dict):
                location = ", ".join(
                    str(value).strip()
                    for value in (
                        location_data.get("city"),
                        location_data.get("region"),
                        location_data.get("country"),
                    )
                    if value
                )
            else:
                location = str(location_data).strip()
            job_ad = detail.get("jobAd", {})
            sections = job_ad.get("sections", {}) if isinstance(job_ad, dict) else {}
            description_sections = [
                section.get("text", "")
                for section in sections.values()
                if isinstance(section, dict) and section.get("text")
            ] if isinstance(sections, dict) else []
            jobs.append({
                "id": f"smartrecruiters_{posting_id}",
                "company": display_name,
                "title": item.get("name", detail.get("name", "Unknown Title")),
                "location": location or "Remote/Unspecified",
                "url": item.get("ref") or f"https://jobs.smartrecruiters.com/{slug}/{posting_id}",
                "description": "\n\n".join(description_sections),
            })
        return jobs
    except requests.RequestException as e:
        print(f"[{display_name}] SmartRecruiters request failed: {e}")
        return []
    except ValueError as e:
        print(f"[{display_name}] SmartRecruiters returned invalid JSON: {e}")
        return []


def fetch_workable_jobs(company_key, config):
    """Fetch public jobs, including descriptions, from Workable."""
    slug = config["slug"]
    display_name = config.get("display_name", company_key.capitalize())
    url = f"https://apply.workable.com/api/v1/widget/accounts/{slug}"
    try:
        response = requests.get(
            url,
            params={"details": "true"},
            headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"},
            timeout=10,
        )
        if response.status_code != 200:
            print(f"[{display_name}] Workable error: status {response.status_code}")
            return []

        data = response.json()
        postings = data.get("jobs", []) if isinstance(data, dict) else []
        jobs = []
        for item in postings:
            if not isinstance(item, dict):
                continue
            job_id = item.get("shortcode") or item.get("id")
            if not job_id:
                continue
            location_data = item.get("location") or {}
            if isinstance(location_data, dict):
                location = ", ".join(
                    str(value).strip()
                    for value in (
                        location_data.get("city"),
                        location_data.get("region"),
                        location_data.get("country"),
                    )
                    if value
                )
            else:
                location = str(location_data).strip()
            if not location:
                location = ", ".join(
                    str(item[key]).strip()
                    for key in ("city", "state", "country")
                    if item.get(key)
                )
            jobs.append({
                "id": f"workable_{job_id}",
                "company": display_name,
                "title": item.get("title", "Unknown Title"),
                "location": location or "Remote/Unspecified",
                "url": item.get("url") or item.get("application_url")
                or f"https://apply.workable.com/{slug}/j/{job_id}/",
                "description": item.get("description", ""),
            })
        return jobs
    except requests.RequestException as e:
        print(f"[{display_name}] Workable request failed: {e}")
        return []
    except ValueError as e:
        print(f"[{display_name}] Workable returned invalid JSON: {e}")
        return []


def fetch_rippling_jobs(company_key, config):
    """Fetch paginated public jobs and details from Rippling."""
    slug = config["slug"]
    display_name = config.get("display_name", company_key.capitalize())
    board_url = f"https://ats.rippling.com/api/v2/board/{slug}/jobs"
    headers = {"Accept": "application/json", "User-Agent": "Mozilla/5.0"}
    jobs = []
    page = 0

    try:
        while True:
            response = requests.get(
                board_url,
                params={"page": page},
                headers=headers,
                timeout=10,
            )
            if response.status_code != 200:
                print(f"[{display_name}] Rippling error: status {response.status_code}")
                return []
            data = response.json()
            postings = (
                data.get("jobs", data.get("data", []))
                if isinstance(data, dict)
                else []
            )
            if not postings:
                break

            for item in postings:
                if not isinstance(item, dict):
                    continue
                posting_id = item.get("id")
                if not posting_id:
                    continue
                detail_response = requests.get(
                    f"{board_url}/{posting_id}",
                    headers=headers,
                    timeout=10,
                )
                if detail_response.status_code != 200:
                    print(
                        f"[{display_name}] Rippling detail error for "
                        f"{posting_id}: status {detail_response.status_code}"
                    )
                    continue
                detail = detail_response.json()
                if not isinstance(detail, dict):
                    print(f"[{display_name}] Rippling returned invalid detail for {posting_id}")
                    continue
                location = item.get("location") or detail.get("location")
                if isinstance(location, dict):
                    location = ", ".join(
                        str(value).strip()
                        for value in (
                            location.get("city"),
                            location.get("region"),
                            location.get("country"),
                        )
                        if value
                    )
                jobs.append({
                    "id": f"rippling_{posting_id}",
                    "company": display_name,
                    "title": item.get("title") or detail.get("title", "Unknown Title"),
                    "location": location or "Remote/Unspecified",
                    "url": item.get("url") or item.get("jobUrl")
                    or detail.get("url") or detail.get("jobUrl")
                    or f"https://ats.rippling.com/{slug}/jobs/{posting_id}",
                    "description": detail.get("description", ""),
                })

            if len(postings) < 20:
                break
            page += 1
        return jobs
    except requests.RequestException as e:
        print(f"[{display_name}] Rippling request failed: {e}")
        return []
    except ValueError as e:
        print(f"[{display_name}] Rippling returned invalid JSON: {e}")
        return []


def fetch_recruitee_jobs(company_key, config):
    """Fetch public jobs from Recruitee."""
    slug = config["slug"]
    display_name = config.get("display_name", company_key.capitalize())
    url = f"https://{slug}.recruitee.com/api/offers/"
    try:
        response = requests.get(
            url,
            headers={"Accept": "application/json", "User-Agent": "Mozilla/5.0"},
            timeout=10,
        )
        if response.status_code != 200:
            print(f"[{display_name}] Recruitee error: status {response.status_code}")
            return []

        data = response.json()
        postings = data.get("offers", []) if isinstance(data, dict) else []
        jobs = []
        for item in postings:
            if not isinstance(item, dict):
                continue
            posting_id = item.get("id")
            if not posting_id:
                continue
            location = item.get("location") or item.get("city")
            if isinstance(location, dict):
                location = ", ".join(
                    str(value).strip()
                    for value in (
                        location.get("city"),
                        location.get("region"),
                        location.get("country"),
                    )
                    if value
                )
            jobs.append({
                "id": f"recruitee_{posting_id}",
                "company": display_name,
                "title": item.get("title", "Unknown Title"),
                "location": location or "Remote/Unspecified",
                "url": item.get("careers_url")
                or f"https://{slug}.recruitee.com/o/{item.get('slug', posting_id)}",
                "description": item.get("description", ""),
                "requirements": item.get("requirements", ""),
            })
        return jobs
    except requests.RequestException as e:
        print(f"[{display_name}] Recruitee request failed: {e}")
        return []
    except ValueError as e:
        print(f"[{display_name}] Recruitee returned invalid JSON: {e}")
        return []
def fetch_icims_jobs(company_key, config):
    """Fetch public jobs from an iCIMS search page."""
    display_name = config.get("display_name", company_key.capitalize())
    search_text = config.get("search_text", "software engineer")
    url = (
        f"{config['base_url'].rstrip('/')}/jobs/search?in_iframe=1"
        f"&searchRelation=keyword_all&ss=1&searchKeyword={quote_plus(search_text)}"
    )
    headers = {"User-Agent": "Mozilla/5.0"}

    try:
        res = requests.get(url, headers=headers, timeout=10)
        if res.status_code != 200:
            print(f"[{display_name}] iCIMS error: status {res.status_code}")
            return []

        jobs = []
        cards = REGEX_ICIMS_CARD.findall(res.text)
        for card in cards:
            title_match = REGEX_ICIMS_TITLE.search(card)
            if not title_match:
                continue

            title = REGEX_TAG_REMOVAL.sub(" ", unescape(title_match.group(2)))
            title = " ".join(title.split())
            location_values = REGEX_ICIMS_LOCATION.findall(card)
            location = ", ".join(
                " ".join(REGEX_TAG_REMOVAL.sub(" ", unescape(value)).split())
                for value in location_values
            )
            job_url = unescape(title_match.group(1)).replace("&amp;", "&")
            job_id = REGEX_ICIMS_JOB_ID.search(job_url)
            jobs.append({
                "id": f"icims_{company_key}_{job_id.group(1) if job_id else job_url}",
                "company": display_name,
                "title": title,
                "location": location or "Remote/Unspecified",
                "url": job_url,
            })
        return jobs
    except Exception as e:
        print(f"[{display_name}] iCIMS exception: {e}")
        return []


def fetch_workday_jobs(company_key, config):
    """Fetch public jobs from Workday ATS."""
    domain = config["domain"]
    tenant = config["tenant"]
    career_site = config["career_site"]
    display_name = config.get("display_name", company_key.capitalize())

    url = f"https://{domain}/wday/cxs/{tenant}/{career_site}/jobs"
    payload = {
        "appliedFacets": {},
        "limit": config.get("limit", 50),
        "offset": 0,
        "searchText": config.get("search_text", ""),
    }
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    }

    try:
        res = requests.post(url, json=payload, headers=headers, timeout=10)
        if res.status_code != 200:
            print(f"[{display_name}] Workday error: status {res.status_code}")
            return []
        data = res.json()
        jobs = []
        for item in data.get("jobPostings", []):
            external_path = item.get("externalPath", "")
            job_url = f"https://{domain}/en-US/{career_site}{external_path}" if external_path else f"https://{domain}"
            job_id_suffix = external_path.replace("/", "_") if external_path else item.get("title", "")
            
            jobs.append({
                "id": f"wd_{tenant}_{job_id_suffix}",
                "company": display_name,
                "title": item.get("title", "Unknown Title"),
                "location": item.get("locationsText", "Remote/Unspecified"),
                "url": job_url,
            })
        return jobs
    except Exception as e:
        print(f"[{display_name}] Workday exception: {e}")
        return []


def fetch_eightfold_jobs(company_key, config):
    """Fetch public jobs from Eightfold.ai ATS."""
    domain = config["domain"]
    subdomain = config.get("subdomain", company_key)
    display_name = config.get("display_name", company_key.capitalize())
    search_text = config.get("search_text", "")
    limit = config.get("limit", 50)

    base_url = config.get("base_url", f"https://{subdomain}.eightfold.ai").rstrip("/")
    url = f"{base_url}/api/apply/v2/jobs"

    params = {
        "domain": domain,
        "start": 0,
        "num": limit,
    }
    if search_text:
        params["query"] = search_text

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json",
    }

    try:
        res = requests.get(url, params=params, headers=headers, timeout=10)
        if res.status_code != 200:
            print(f"[{display_name}] Eightfold error: status {res.status_code}")
            return []
        data = res.json()
        jobs = []
        for item in data.get("positions", []):
            job_id = str(item.get("id") or item.get("display_job_id") or "")
            if not job_id:
                continue

            title = item.get("name", "Unknown Title")

            location = item.get("location")
            if not location and isinstance(item.get("locations"), list):
                location = ", ".join(loc for loc in item["locations"] if isinstance(loc, str))
            if not location:
                location = "Remote/Unspecified"

            job_url = item.get("canonical_url") or item.get("canonicalUrl") or item.get("url")
            if not job_url:
                career_portal = config.get("career_url", base_url)
                job_url = f"{career_portal.rstrip('/')}/careers/job/{job_id}?domain={domain}"

            jobs.append({
                "id": f"ef_{subdomain}_{job_id}",
                "company": display_name,
                "title": title,
                "location": location,
                "url": job_url,
            })
        return jobs
    except Exception as e:
        print(f"[{display_name}] Eightfold exception: {e}")
        return []


def _get_adp_string_field(item, field_name):
    custom_fields = item.get("customFieldGroup", {})
    if not isinstance(custom_fields, dict):
        return ""

    string_fields = custom_fields.get("stringFields", [])
    if not isinstance(string_fields, list):
        return ""

    for field in string_fields:
        if not isinstance(field, dict):
            continue
        name_code = field.get("nameCode", {})
        if isinstance(name_code, dict) and name_code.get("codeValue") == field_name:
            return str(field.get("stringValue") or "")
    return ""


def _get_adp_location(item):
    locations = item.get("requisitionLocations", [])
    if not isinstance(locations, list):
        return "Remote/Unspecified"

    formatted_locations = []
    for location in locations:
        if not isinstance(location, dict):
            continue

        name_code = location.get("nameCode", {})
        short_name = name_code.get("shortName") if isinstance(name_code, dict) else None
        if short_name:
            formatted_locations.append(" ".join(str(short_name).split()))
            continue

        address = location.get("address", {})
        if not isinstance(address, dict):
            continue
        subdivision = address.get("countrySubdivisionLevel1", {})
        region = subdivision.get("codeValue") if isinstance(subdivision, dict) else None
        parts = [address.get("cityName"), region]
        formatted = ", ".join(str(part).strip() for part in parts if part)
        if formatted:
            formatted_locations.append(formatted)

    unique_locations = list(dict.fromkeys(formatted_locations))
    return "; ".join(unique_locations) or "Remote/Unspecified"


def fetch_adp_jobs(company_key, config):
    """Fetch public job postings from an ADP Workforce Now career center."""
    display_name = config.get("display_name", company_key.capitalize())
    base_url = config.get("base_url", "https://workforcenow.adp.com").rstrip("/")
    cid = str(config["cid"])
    cc_id = str(config["cc_id"])
    locale = config.get("locale", "en_US")
    page_size = config.get("page_size", 20)
    if not isinstance(page_size, int) or not 1 <= page_size <= 20:
        raise ValueError(f"[{display_name}] ADP page_size must be between 1 and 20")

    api_url = (
        f"{base_url}/mascsr/default/careercenter/public/events/staffing/"
        "v1/job-requisitions"
    )
    recruitment_url = (
        f"{base_url}/mascsr/default/mdf/recruitment/recruitment.html"
    )
    search_text = config.get("search_text", "")
    headers = {
        "Accept": "application/json",
        "User-Agent": "Mozilla/5.0",
    }

    jobs = []
    skip = 0
    while True:
        params = {
            "cid": cid,
            "ccId": cc_id,
            "locale": locale,
            "lang": locale,
            "$top": page_size,
            "$skip": skip,
        }
        if search_text:
            params["userQuery"] = search_text

        try:
            response = requests.get(api_url, params=params, headers=headers, timeout=10)
        except requests.RequestException as error:
            print(f"[{display_name}] ADP request failed: {error}")
            return []

        if response.status_code != 200:
            print(f"[{display_name}] ADP error: status {response.status_code}")
            return []

        try:
            data = response.json()
        except ValueError as error:
            print(f"[{display_name}] ADP returned invalid JSON: {error}")
            return []

        records = data.get("jobRequisitions") if isinstance(data, dict) else None
        if not isinstance(records, list):
            print(f"[{display_name}] ADP response did not contain jobRequisitions")
            return []

        for item in records:
            if not isinstance(item, dict):
                continue

            external_job_id = _get_adp_string_field(item, "ExternalJobID")
            stable_job_id = (
                item.get("clientRequisitionID")
                or item.get("itemID")
                or external_job_id
            )
            if not stable_job_id:
                print(f"[{display_name}] Skipping ADP posting without a job ID")
                continue

            page_params = {
                "cid": cid,
                "ccId": cc_id,
                "type": "JS",
                "lang": locale,
                "selectedMenuKey": "CurrentOpenings",
            }
            if external_job_id:
                page_params["jobId"] = external_job_id

            jobs.append({
                "id": f"adp_{cid}_{stable_job_id}",
                "company": display_name,
                "title": item.get("requisitionTitle", "Unknown Title"),
                "location": _get_adp_location(item),
                "url": f"{recruitment_url}?{urlencode(page_params)}",
            })

        if not records:
            break

        skip += page_size
        meta = data.get("meta", {})
        total_records = meta.get("totalNumber") if isinstance(meta, dict) else None
        if (
            (search_text and len(records) < page_size)
            or (
                isinstance(total_records, int)
                and skip >= total_records
            )
            or (
                not isinstance(total_records, int)
                and len(records) < page_size
            )
        ):
            break

    return jobs


# ==========================================
# DISCORD NOTIFIER
# ==========================================
def send_discord_alert(job):
    """Sends a rich formatted embed message to Discord with rate-limit retry support."""
    if not discord_is_configured():
        print("❌ ERROR: DISCORD_WEBHOOK_URL is not configured!")
        return False

    payload = {
        "username": "Jobby Finda Bot",
        "embeds": [
            {
                "title": f"🚨 New Role: {job['title']}",
                "url": job["url"],
                "color": 3066993,  # Green
                "fields": [
                    {"name": "Company", "value": job["company"], "inline": True},
                    {"name": "Location", "value": job["location"], "inline": True},
                ],
                "footer": {"text": "Jobby Finda"},
            }
        ],
    }

    max_retries = 3
    for attempt in range(max_retries):
        try:
            res = requests.post(DISCORD_WEBHOOK_URL, json=payload, timeout=10)

            # Success
            if res.status_code in (200, 204):
                print(f"✅ Discord alert sent: [{job['company']}] {job['title']}")
                time.sleep(0.5)  # Short pause between posts to stay under 5 req/sec
                return True

            # Rate limited
            elif res.status_code == 429:
                data = res.json()
                wait_time = data.get("retry_after", 1.0) + 0.1
                print(f"⏳ Rate limited by Discord. Waiting {wait_time:.2f}s before retrying...")
                time.sleep(wait_time)

            else:
                print(f"❌ Discord error HTTP {res.status_code}: {res.text}")
                return False

        except Exception as e:
            print(f"❌ Discord exception: {e}")
            return False

    return False

# ==========================================
# STATE MANAGEMENT & MAIN LOOP
# ==========================================
def load_seen_jobs(file_path=None):
    target_file = file_path or HISTORY_FILE
    if os.path.exists(target_file):
        with open(target_file, "r", encoding="utf-8") as f:
            try:
                data = json.load(f)
                if isinstance(data, list):
                    return {job_id: {} for job_id in data}
                if isinstance(data, dict):
                    return data
                return {}
            except json.JSONDecodeError:
                return {}
    return {}


def save_seen_jobs(seen_ids, file_path=None):
    target_file = file_path or HISTORY_FILE
    with open(target_file, "w", encoding="utf-8") as f:
        json.dump(seen_ids, f, indent=2, sort_keys=True)


def clear_seen_jobs(file_path=None, older_than_days=None, backup=True):
    """
    Clears or prunes seen jobs history to reset alert tracking.
    
    Args:
        file_path (str, optional): Path to the history file. Defaults to HISTORY_FILE.
        older_than_days (int, optional): If specified, only removes entries older than N days (based on cached_at).
                                         If None, completely empties the file.
        backup (bool): If True, creates a .bak backup copy before clearing or pruning.
    
    Returns:
        dict: Summary containing counts of cleared and remaining records.
    """
    target_file = file_path or HISTORY_FILE

    if not os.path.exists(target_file):
        print(f"[INFO] No history file found at '{target_file}'. Initializing new empty file.")
        save_seen_jobs({}, target_file)
        return {"cleared": 0, "remaining": 0}

    # Backup existing file before modifications
    if backup:
        backup_file = f"{target_file}.bak"
        try:
            shutil.copy2(target_file, backup_file)
            print(f"[BACKUP] Backup created at '{backup_file}'")
        except Exception as e:
            print(f"[WARNING] Could not create backup: {e}")

    seen_jobs = load_seen_jobs(target_file)
    initial_count = len(seen_jobs)

    if older_than_days is None:
        save_seen_jobs({}, target_file)
        print(f"[RESET] Cleared all {initial_count} seen jobs from '{os.path.basename(target_file)}'.")
        return {"cleared": initial_count, "remaining": 0}
    else:
        cutoff_time = time.time() - (older_than_days * 86400)
        pruned_jobs = {}
        removed_count = 0

        for job_id, meta in seen_jobs.items():
            cached_at = meta.get("cached_at") if isinstance(meta, dict) else None
            if cached_at and cached_at < cutoff_time:
                removed_count += 1
            else:
                pruned_jobs[job_id] = meta

        save_seen_jobs(pruned_jobs, target_file)
        print(
            f"[PRUNE] Pruned {removed_count} jobs older than {older_than_days} days. "
            f"{len(pruned_jobs)} jobs remaining in '{os.path.basename(target_file)}'."
        )
        return {"cleared": removed_count, "remaining": len(pruned_jobs)}


def save_jobs_cache(jobs):
    with open(JOBS_CACHE_FILE, "w", encoding="utf-8") as f:
        json.dump(jobs, f, indent=2, sort_keys=True)


def get_job_metadata(job, source):
    return {
        "company": job["company"],
        "title": job["title"],
        "location": job["location"],
        "url": job["url"],
        "source": source,
        "cached_at": time.time(),
    }


def _fetch_company_jobs(company_key, config):
    """Fetch jobs from a single company. Used for parallel execution."""
    board_type = config.get("type")
    display_name = config.get("display_name", company_key)

    if board_type == "greenhouse":
        jobs = fetch_greenhouse_jobs(company_key, config)
    elif board_type == "lever":
        jobs = fetch_lever_jobs(company_key, config)
    elif board_type == "ashby":
        jobs = fetch_ashby_jobs(company_key, config)
    elif board_type == "talentbrew":
        jobs = fetch_talentbrew_jobs(company_key, config)
    elif board_type == "smartrecruiters":
        jobs = fetch_smartrecruiters_jobs(company_key, config)
    elif board_type == "workable":
        jobs = fetch_workable_jobs(company_key, config)
    elif board_type == "rippling":
        jobs = fetch_rippling_jobs(company_key, config)
    elif board_type == "recruitee":
        jobs = fetch_recruitee_jobs(company_key, config)
    elif board_type == "icims":
        jobs = fetch_icims_jobs(company_key, config)
    elif board_type == "workday":
        jobs = fetch_workday_jobs(company_key, config)
    elif board_type == "eightfold":
        jobs = fetch_eightfold_jobs(company_key, config)
    elif board_type == "adp":
        jobs = fetch_adp_jobs(company_key, config)
    else:
        return company_key, display_name, []

    current_time = time.time()
    for job in jobs:
        job["cached_at"] = current_time
    return company_key, display_name, jobs


def main():
    seen_ids = load_seen_jobs()
    print(f"Starting job search... (Loaded {len(seen_ids)} previously seen job IDs)")

    new_jobs_found = []
    pending_ids = set()
    cached_jobs = []

    # Fetch jobs from all companies in parallel
    with ThreadPoolExecutor(max_workers=5) as executor:
        futures = {
            executor.submit(_fetch_company_jobs, company_key, config): company_key
            for company_key, config in TARGET_COMPANIES.items()
        }
        
        for future in as_completed(futures):
            company_key, display_name, jobs = future.result()
            print(f"[{display_name}] Fetched {len(jobs)} total jobs.")
            cached_jobs.extend(jobs)

            # Process jobs from this company
            for job in jobs:
                if job["id"] in seen_ids:
                    if not seen_ids[job["id"]]:
                        seen_ids[job["id"]] = get_job_metadata(job, jobs[0].get("source", "unknown") if jobs else "unknown")
                    continue

                if not is_matching_job(job):
                    continue

                if job["id"] not in pending_ids:
                    new_jobs_found.append((job, company_key))
                    pending_ids.add(job["id"])

    print(f"\nFound {len(new_jobs_found)} new matching role(s). Processing results...")

    # Process new jobs and send alerts
    for job, company_key in new_jobs_found:
        alert_sent = not discord_is_configured() or send_discord_alert(job)
        if not discord_is_configured():
            print(f"ℹ️ Discord not configured; recorded [{job['company']}] {job['title']}")

        if alert_sent:
            config = TARGET_COMPANIES.get(company_key, {})
            board_type = config.get("type", "unknown")
            seen_ids[job["id"]] = get_job_metadata(job, board_type)
            save_seen_jobs(seen_ids)

    save_jobs_cache(cached_jobs)
    save_seen_jobs(seen_ids)
    print("Job check completed successfully!")


def parse_args():
    parser = argparse.ArgumentParser(description="Job board monitor and alert system.")
    parser.add_argument(
        "--clear", "--reset",
        action="store_true",
        dest="clear",
        help="Clear all seen jobs history to reset alerts.",
    )
    parser.add_argument(
        "--prune",
        type=int,
        metavar="DAYS",
        help="Prune seen jobs older than the specified number of days.",
    )
    parser.add_argument(
        "--file",
        type=str,
        default=None,
        help=f"Target seen jobs file path (default: {HISTORY_FILE}).",
    )
    parser.add_argument(
        "--no-backup",
        action="store_true",
        help="Do not create a .bak backup file when clearing or pruning.",
    )
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()
    if args.clear:
        target_file = args.file or HISTORY_FILE
        clear_seen_jobs(file_path=target_file, backup=not args.no_backup)
    elif args.prune is not None:
        target_file = args.file or HISTORY_FILE
        clear_seen_jobs(file_path=target_file, older_than_days=args.prune, backup=not args.no_backup)
    else:
        main()
