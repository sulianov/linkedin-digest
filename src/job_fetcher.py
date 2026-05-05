"""Fetch full job descriptions from LinkedIn job URLs."""

import logging
import re
import time
from typing import Optional

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

# LinkedIn serves some job data without auth via their public job view
# We use a realistic browser UA to avoid blocks
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
}


def fetch_job_description(url: str, timeout: float = 15.0) -> Optional[dict]:
    """
    Fetch job details from a LinkedIn job URL.

    LinkedIn public job pages expose structured data in a <script type="application/ld+json">
    tag and also have the description in a specific div.

    Returns dict with: title, company, location, description, employment_type
    or None if fetch fails.
    """
    try:
        with httpx.Client(
            headers=HEADERS,
            follow_redirects=True,
            timeout=timeout,
        ) as client:
            resp = client.get(url)
            resp.raise_for_status()
            return _parse_job_page(resp.text)
    except httpx.HTTPStatusError as e:
        if e.response.status_code == 429:
            logger.warning(f"Rate limited fetching {url}")
        elif e.response.status_code in (401, 403):
            logger.warning(f"Auth required for {url}")
        else:
            logger.warning(f"HTTP {e.response.status_code} fetching {url}")
        return None
    except Exception as e:
        logger.warning(f"Failed to fetch {url}: {e}")
        return None


def _parse_job_page(html: str) -> Optional[dict]:
    """Parse job details from LinkedIn public job page HTML."""
    soup = BeautifulSoup(html, "html.parser")
    result = {}

    # Try JSON-LD structured data first (most reliable)
    import json

    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string)
            if isinstance(data, dict) and data.get("@type") == "JobPosting":
                result["title"] = data.get("title", "")
                result["description"] = _clean_html(data.get("description", ""))
                result["employment_type"] = data.get("employmentType", "")
                result["date_posted"] = data.get("datePosted", "")

                org = data.get("hiringOrganization", {})
                if isinstance(org, dict):
                    result["company"] = org.get("name", "")

                loc = data.get("jobLocation", {})
                if isinstance(loc, dict):
                    addr = loc.get("address", {})
                    if isinstance(addr, dict):
                        parts = [
                            addr.get("addressLocality", ""),
                            addr.get("addressRegion", ""),
                            addr.get("addressCountry", ""),
                        ]
                        result["location"] = ", ".join(p for p in parts if p)

                return result if result.get("description") else None
        except (json.JSONDecodeError, AttributeError):
            continue

    # Fallback: scrape from page elements
    # Title
    title_el = soup.find("h1", class_=re.compile(r"top-card-layout__title"))
    if title_el:
        result["title"] = title_el.get_text(strip=True)

    # Company
    company_el = soup.find("a", class_=re.compile(r"topcard__org-name-link"))
    if company_el:
        result["company"] = company_el.get_text(strip=True)

    # Location
    loc_el = soup.find("span", class_=re.compile(r"topcard__flavor--bullet"))
    if loc_el:
        result["location"] = loc_el.get_text(strip=True)

    # Description
    desc_el = soup.find("div", class_=re.compile(r"description__text"))
    if desc_el:
        result["description"] = _clean_html(str(desc_el))

    return result if result.get("description") or result.get("title") else None


def _clean_html(html_text: str) -> str:
    """Strip HTML tags and clean up whitespace."""
    soup = BeautifulSoup(html_text, "html.parser")
    text = soup.get_text(separator="\n")
    # Collapse multiple blank lines
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def enrich_jobs(jobs: list[dict], delay: float = 2.0) -> list[dict]:
    """
    Enrich job list with full descriptions from LinkedIn.

    Adds a 'description' field and fills in company/location if missing.
    Respects rate limits with a delay between requests.
    """
    enriched = []
    for i, job in enumerate(jobs):
        logger.info(
            f"Fetching job {i+1}/{len(jobs)}: {job.get('title', 'Unknown')}"
        )

        details = fetch_job_description(job["url"])

        enriched_job = {**job}
        if details:
            enriched_job["description"] = details.get("description", "")
            if not enriched_job.get("company") and details.get("company"):
                enriched_job["company"] = details["company"]
            if not enriched_job.get("location") and details.get("location"):
                enriched_job["location"] = details["location"]
            if details.get("title") and len(details["title"]) > len(
                enriched_job.get("title", "")
            ):
                enriched_job["title"] = details["title"]
            enriched_job["employment_type"] = details.get("employment_type", "")
        else:
            enriched_job["description"] = ""
            logger.warning(
                f"Could not fetch description for: {job.get('title', job['url'])}"
            )

        enriched.append(enriched_job)

        # Rate limit: don't hammer LinkedIn
        if i < len(jobs) - 1:
            time.sleep(delay)

    return enriched
