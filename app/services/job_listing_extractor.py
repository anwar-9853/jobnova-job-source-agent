import asyncio
import json
import re
from html import unescape
from datetime import datetime, timezone
from collections import Counter
from urllib.parse import urljoin, urlparse, urldefrag

import httpx
from bs4 import BeautifulSoup


USER_AGENT = "Mozilla/5.0 (compatible; JobnovaBot/1.0)"

EXCLUDED_TITLES = {
    "submit your vacancy",
    "find your next role",
    "career advice",
    "job description examples",
    "view all jobs",
    "view all vacancies",
    "search jobs",
    "browse jobs",
    "all jobs",
}

EXCLUDED_URL_KEYWORDS = (
    "privacy", "terms", "cookie", "login", "sign-in",
    "register", "benefits", "about-us", "contact",
    "career-advice", "job-descriptions", "submit-a-vacancy",
    "facebook", "linkedin.com", "instagram", "twitter",
)

ATS_JOB_DOMAINS = (
    "jobs.lever.co",
    "boards.greenhouse.io",
    "job-boards.greenhouse.io",
    "jobs.ashbyhq.com",
    "jobs.smartrecruiters.com",
    "myworkdayjobs.com",
    "apply.workable.com",
)

LEGAL_SUFFIXES = {
    "limited", "ltd", "plc", "inc", "incorporated",
    "llc", "corp", "corporation", "company", "co",
}


def clean_text(value):
    if value is None:
        return None

    if isinstance(value, list):
        values = [clean_text(item) for item in value]
        return "; ".join(item for item in values if item)

    if isinstance(value, dict):
        if "name" in value:
            return clean_text(value["name"])
        return None

    if not isinstance(value, str):
        return str(value)

    soup = BeautifulSoup(value, "html.parser")
    text = soup.get_text(" ", strip=True)
    return re.sub(r"\s+", " ", text).strip() or None


def normalize_company_name(name):
    if not name:
        return ""

    words = re.sub(
        r"[^a-z0-9\s]", " ", name.lower()
    ).split()

    words = [
        word for word in words
        if word not in LEGAL_SUFFIXES
    ]

    return " ".join(words)


def is_same_company_name(first, second):
    first_normalized = normalize_company_name(first)
    second_normalized = normalize_company_name(second)

    if not first_normalized or not second_normalized:
        return False

    return first_normalized == second_normalized


def identify_hiring_company(hiring_organization, source_company):
    """
    Identify the actual employer only when the listing provides
    an organization different from the publishing/source company.

    A source company's Schema.org hiringOrganization declaration
    is not sufficient evidence that it is the actual employer.
    """

    if isinstance(hiring_organization, dict):
        hiring_company = clean_text(
            hiring_organization.get("name")
        )
    else:
        hiring_company = clean_text(hiring_organization)

    if not hiring_company:
        return (
            None,
            "unknown",
            "No hiring organization provided",
        )

    if is_same_company_name(hiring_company, source_company):
        return (
            None,
            "undisclosed",
            "Source company listed as hiringOrganization; "
            "actual employer not independently identified",
        )

    return (
        hiring_company,
        "identified_from_listing",
        "Schema.org hiringOrganization differs from source company",
    )

def employer_metadata(
    hiring_company=None,
    status="unknown",
    method="Not available",
    evidence_url=None,
):
    """
    Standard employer fields shared by every extraction method.

    External discovery fields remain empty until the separate
    employer discovery stage is implemented.
    """

    return {
        "hiring_company": hiring_company,
        "discovered_hiring_company": None,
        "employer_identification_status": status,
        "employer_extraction_method": method,
        "employer_evidence_url": evidence_url,
    }


def extract_salary(value):
    if value is None:
        return None

    if not isinstance(value, dict):
        return clean_text(value)

    currency = value.get("currency")
    salary_value = value.get("value", {})

    if isinstance(salary_value, dict):
        minimum = salary_value.get("minValue")
        maximum = salary_value.get("maxValue")
        amount = salary_value.get("value")
        unit = salary_value.get("unitText")

        if minimum is not None and maximum is not None:
            result = f"{minimum} - {maximum}"
        elif amount is not None:
            result = str(amount)
        elif minimum is not None:
            result = str(minimum)
        else:
            result = None

        if result and currency:
            result = f"{currency} {result}"

        if result and unit:
            result = f"{result} per {unit}"

        return result

    if salary_value is not None:
        return str(salary_value)

    return None


def extract_location(job):
    locations = job.get("jobLocation")

    if not locations:
        if job.get("jobLocationType") == "TELECOMMUTE":
            return "Remote"
        return None

    if not isinstance(locations, list):
        locations = [locations]

    results = []

    for location in locations:
        if not isinstance(location, dict):
            continue

        address = location.get("address", {})

        if isinstance(address, str):
            results.append(address)
            continue

        if not isinstance(address, dict):
            continue

        parts = [
            address.get("addressLocality"),
            address.get("addressRegion"),
            address.get("addressCountry"),
        ]

        formatted = ", ".join(
            str(part) for part in parts if part
        )

        if formatted:
            results.append(formatted)

    return "; ".join(dict.fromkeys(results)) or None


def is_job_posting(data):
    if not isinstance(data, dict):
        return False

    item_type = data.get("@type")

    if isinstance(item_type, list):
        return "JobPosting" in item_type

    return item_type == "JobPosting"


def find_job_postings(data):
    results = []

    if isinstance(data, list):
        for item in data:
            results.extend(find_job_postings(item))

    elif isinstance(data, dict):
        if is_job_posting(data):
            results.append(data)

        for key in (
            "@graph",
            "mainEntity",
            "itemListElement",
        ):
            if key in data:
                results.extend(
                    find_job_postings(data[key])
                )

    return results


def normalize_job(
    data,
    source_url,
    source_company=None,
    ats_provider=None,
    detail_extraction_method="JSON-LD",
):
    hiring_company, employer_status, employer_method = (
        identify_hiring_company(
            data.get("hiringOrganization"),
            source_company,
        )
    )

    identifier = data.get("identifier")

    if isinstance(identifier, dict):
        identifier = identifier.get("value")

    job_url = (
        data.get("url")
        or data.get("mainEntityOfPage")
    )

    if isinstance(job_url, dict):
        job_url = job_url.get("url")

    job_url = (
        urljoin(source_url, job_url)
        if job_url
        else source_url
    )

    job = {
        "job_title": clean_text(
            data.get("title") or data.get("name")
        ),
        # Keep this field for backward compatibility.
        "company_name": hiring_company,
        "source_company": source_company,
        "location": extract_location(data),
        "employment_type": clean_text(
            data.get("employmentType")
        ),
        "description": clean_text(
            data.get("description")
        ),
        "application_url": job_url,
        "date_posted": data.get("datePosted"),
        "valid_through": data.get("validThrough"),
        "salary": extract_salary(
            data.get("baseSalary")
        ),
        "job_id": identifier,
        "ats_provider": ats_provider,
        "source_url": source_url,
        "detail_extraction_method": detail_extraction_method,
    }

    job.update(
        employer_metadata(
            hiring_company=hiring_company,
            status=employer_status,
            method=employer_method,
            evidence_url=source_url,
        )
    )

    return job


def extract_jsonld_jobs(
    soup,
    page_url,
    source_company=None,
    ats_provider=None,
    detail_extraction_method="JSON-LD listing data",
):
    jobs = []

    for script in soup.find_all(
        "script",
        type="application/ld+json",
    ):
        raw_json = script.string or script.get_text()

        if not raw_json:
            continue

        try:
            data = json.loads(raw_json)
        except (json.JSONDecodeError, TypeError):
            continue

        for posting in find_job_postings(data):
            job = normalize_job(
                posting,
                page_url,
                source_company,
                ats_provider,
                detail_extraction_method,
            )

            if job["job_title"]:
                jobs.append(job)

    return jobs


def is_excluded_link(url, title):
    normalized_title = re.sub(
        r"[^a-z0-9 ]",
        "",
        title.lower(),
    ).strip()

    if normalized_title in EXCLUDED_TITLES:
        return True

    url_lower = url.lower()

    return any(
        keyword in url_lower
        for keyword in EXCLUDED_URL_KEYWORDS
    )


def is_ats_job_url(url):
    hostname = (
        urlparse(url).hostname or ""
    ).lower()

    return any(
        hostname == domain
        or hostname.endswith("." + domain)
        for domain in ATS_JOB_DOMAINS
    )


def is_job_detail_url(url, title):
    if is_excluded_link(url, title):
        return False

    parsed = urlparse(url)
    path = parsed.path.lower().rstrip("/")

    if not path:
        return False

    if is_ats_job_url(url):
        return len([
            segment for segment in path.split("/")
            if segment
        ]) >= 2

    segments = [
        segment for segment in path.split("/")
        if segment
    ]

    if not segments:
        return False

    if path in {
        "/jobs", "/job", "/careers", "/career",
        "/vacancies", "/openings", "/positions",
    }:
        return False

    job_segment_index = None

    for index, segment in enumerate(segments):
        if segment in {
            "jobs", "job", "careers", "career",
            "vacancies", "openings", "positions",
        }:
            job_segment_index = index

    if job_segment_index is None:
        return False

    following_segments = segments[job_segment_index + 1:]

    if not following_segments:
        return False

    candidate = following_segments[-1]

    if candidate in {
        "search", "all", "categories",
        "departments", "locations", "teams",
    }:
        return False

    has_identifier = bool(
        re.search(r"\d{4,}", candidate)
    )

    has_descriptive_slug = (
        len(candidate) >= 8
        and "-" in candidate
        and len(candidate.split("-")) >= 2
    )

    return has_identifier or has_descriptive_slug





def extract_card_details(
    soup,
    page_url,
    source_company=None,
    ats_provider=None,
):
    results = []
    seen = set()

    selectors = [
        "[class*='job-card']",
        "[class*='job-listing']",
        "[class*='job-item']",
        "[class*='position-card']",
        "[class*='vacancy']",
        "article",
    ]

    for selector in selectors:
        for card in soup.select(selector):
            anchor = card.find("a", href=True)

            if not anchor:
                continue

            title = clean_text(
                anchor.get_text(" ", strip=True)
            )

            if not title:
                continue

            url = urljoin(page_url, anchor["href"])

            if not is_job_detail_url(url, title):
                continue

            if url in seen:
                continue

            seen.add(url)

            job = {
                "job_title": title,
                "company_name": None,
                "source_company": source_company,
                "location": None,
                "employment_type": None,
                "description": clean_text(
                    card.get_text(" ", strip=True)
                ),
                "application_url": url,
                "date_posted": None,
                "valid_through": None,
                "salary": None,
                "job_id": None,
                "ats_provider": ats_provider,
                "source_url": page_url,
                "detail_extraction_method": "HTML listing card",
            }

            job.update(
                employer_metadata(
                    status="unknown",
                    method="Not available",
                    evidence_url=None,
                )
            )

            results.append(job)

    return results


async def fetch_html(url, client):
    response = await client.get(url)
    response.raise_for_status()

    content_type = response.headers.get(
        "content-type", ""
    ).lower()

    if "text/html" not in content_type:
        return None, str(response.url)

    return response.text, str(response.url)


async def extract_job_detail(
    url,
    client,
    source_company=None,
    ats_provider=None,
):
    try:
        html, final_url = await fetch_html(
            url,
            client,
        )

        if not html:
            return None

        soup = BeautifulSoup(html, "html.parser")

        structured_jobs = extract_jsonld_jobs(
            soup,
            final_url,
            source_company,
            ats_provider,
            detail_extraction_method="JSON-LD detail page",
        )

        if structured_jobs:
            return structured_jobs[0]

        title = None

        for selector in [
            "h1",
            "[class*='job-title']",
            "[class*='position-title']",
        ]:
            element = soup.select_one(selector)

            if element:
                title = clean_text(
                    element.get_text(" ", strip=True)
                )

                if title:
                    break

        description = None

        for selector in [
            "[class*='job-description']",
            "[class*='description']",
            "main",
            "article",
        ]:
            element = soup.select_one(selector)

            if element:
                candidate = clean_text(
                    element.get_text(" ", strip=True)
                )

                if candidate and len(candidate) > 100:
                    description = candidate
                    break

        if not title:
            return None

        job = {
            "job_title": title,
            "company_name": None,
            "source_company": source_company,
            "location": None,
            "employment_type": None,
            "description": description,
            "application_url": final_url,
            "date_posted": None,
            "valid_through": None,
            "salary": None,
            "job_id": None,
            "ats_provider": ats_provider,
            "source_url": final_url,
            "detail_extraction_method": "HTML detail page",
        }

        job.update(
            employer_metadata(
                status="unknown",
                method="Not available",
                evidence_url=None,
            )
        )

        return job

    except (httpx.HTTPError, ValueError):
        return None




async def extract_sourceflow_jobs(
    page_url,
    client,
    company_name=None,
    ats_provider=None,
    max_jobs=50,
):
    parsed = urlparse(page_url)
    base_url = f"{parsed.scheme}://{parsed.netloc}"
    api_url = f"{base_url}/_sf/api/v1/jobs/search.json"

    headers = {
        "User-Agent": USER_AGENT,
        "Referer": page_url,
        "Origin": base_url,
    }

    all_jobs = {}
    offset = 0
    page_size = 50
    total_available = None

    while True:
        payload = {
            "job_search": {
                "query": "",
                "location": {},
                "filters": {},
                "commute_filter": {},
                "offset": offset,
                "jobs_per_page": page_size,
            }
        }

        response = await client.post(
            api_url,
            json=payload,
            headers=headers,
        )
        response.raise_for_status()

        data = response.json()
        total_available = data.get("total_size", 0)
        results = data.get("results", [])

        if not results:
            break

        for item in results:
            raw = item.get("job", {})
            job_id = raw.get("id")

            if not job_id:
                continue

            description_html = raw.get("description") or ""
            description = BeautifulSoup(
                description_html,
                "html.parser",
            ).get_text(" ", strip=True)

            slug = raw.get("url_slug")
            application_url = (
                urljoin(base_url, f"/jobs/{slug}")
                if slug else None
            )

            job = {
                "job_title": raw.get("title"),
                "company_name": company_name,
                "source_company": company_name,
                "location": raw.get("original_location"),
                "employment_type": None,
                "description": description or None,
                "application_url": application_url,
                "date_posted": raw.get("created_at"),
                "valid_through": raw.get("expires_at"),
                "salary": raw.get("salary_package"),
                "job_id": str(job_id),
                "ats_provider": ats_provider or "Sourceflow",
                "source_url": page_url,
                "detail_extraction_method": "Sourceflow API",
                "extraction_method": "Sourceflow API",
                "external_reference": raw.get("external_reference"),
                "url_slug": slug,
            }

            job.update(
                employer_metadata(
                    status="unknown",
                    method="Not independently verified",
                )
            )

            all_jobs[str(job_id)] = job

        offset += len(results)

        if offset >= total_available or len(results) < page_size:
            break

    jobs = list(all_jobs.values())

    return {
        "jobs": jobs[:max_jobs],
        "total_available": total_available,
        "total_extracted": len(jobs),
        "extraction_complete": (
            len(jobs) >= total_available
            if total_available is not None else False
        ),
        "api_url": api_url,
    }

def extract_job_links(soup, page_url):
    links = []
    seen = set()

    for anchor in soup.find_all("a", href=True):
        href = anchor["href"].strip()

        title = clean_text(
            anchor.get_text(" ", strip=True)
        )

        if not href or not title or len(title) < 3:
            continue

        absolute_url = urljoin(page_url, href)
        absolute_url, _ = urldefrag(absolute_url)

        parsed = urlparse(absolute_url)

        if parsed.scheme not in {"http", "https"}:
            continue

        if not is_job_detail_url(absolute_url, title):
            continue

        if absolute_url in seen:
            continue

        seen.add(absolute_url)

        links.append({
            "job_title": title,
            "application_url": absolute_url,
        })

    return links

async def extract_ashby_jobs(
    page_url,
    client,
    company_name=None,
    max_jobs=50,
):
    """Extract vacancies from the public Ashby job-board API."""

    parsed = urlparse(page_url)

    if parsed.hostname != "jobs.ashbyhq.com":
        return []

    board_name = parsed.path.strip("/").split("/")[0]

    if not board_name:
        return []

    api_url = (
        "https://api.ashbyhq.com/posting-api/job-board/"
        f"{board_name}"
    )

    response = await client.get(api_url)
    response.raise_for_status()

    payload = response.json()
    ashby_jobs = payload.get("jobs", [])

    normalized_jobs = []

    for item in ashby_jobs:
        if not item.get("isListed", True):
            continue
        address_data = item.get("address") or {}

        postal_address = (
            address_data.get("postalAddress")
            if isinstance(address_data, dict)
            else None
        )

        if postal_address:
            job_location = [{"address": postal_address}]
        elif item.get("location"):
            job_location = [{"address": item["location"]}]
        else:
            job_location = None

        normalized = normalize_job(
            {
                "title": item.get("title"),
                "identifier": item.get("id"),
                "url": item.get("jobUrl"),
                "employmentType": item.get("employmentType"),
                "description": (
                    item.get("descriptionPlain")
                    or item.get("descriptionHtml")
                ),
                "datePosted": item.get("publishedAt"),
                "jobLocation": job_location,
                "jobLocationType": (
                    "TELECOMMUTE"
                    if item.get("isRemote") and not job_location
                    else None
                ),
            },
            source_url=page_url,
            source_company=company_name,
            ats_provider="Ashby",
            detail_extraction_method="Ashby Posting API",
        )
        normalized["company_name"] = company_name

        normalized["application_url"] = (
            item.get("jobUrl")
            or item.get("applyUrl")
        )

        normalized["apply_url"] = item.get("applyUrl")
        normalized["workplace_type"] = item.get("workplaceType")

        workplace_type = item.get("workplaceType")

        normalized["workplace_category"] = {
            "Hybrid": "Hybrid",
            "Remote": "Remote",
            "OnSite": "On-site",
        }.get(workplace_type, "Unknown")

        normalized["department"] = item.get("department")
        normalized["team"] = item.get("team")
        normalized["is_remote"] = item.get("isRemote")
        

        normalized_jobs.append(normalized)

        if len(normalized_jobs) >= max_jobs:
            break

    return normalized_jobs

async def extract_greenhouse_jobs(
    page_url,
    client,
    company_name=None,
    max_jobs=50,
):
    """Extract vacancies from the public Greenhouse Job Board API."""

    parsed = urlparse(page_url)

    if parsed.hostname not in {
        "boards.greenhouse.io",
        "job-boards.greenhouse.io",
    }:
        return []

    board_token = parsed.path.strip("/").split("/")[0]

    if not board_token:
        return []

    api_url = (
        "https://boards-api.greenhouse.io/v1/boards/"
        f"{board_token}/jobs"
    )

    response = await client.get(
        api_url,
        params={"content": "true"},
    )
    response.raise_for_status()

    payload = response.json()
    greenhouse_jobs = payload.get("jobs", [])

    normalized_jobs = []

    for item in greenhouse_jobs:
        location_data = item.get("location") or {}

        if isinstance(location_data, dict):
            location_name = location_data.get("name")
        elif isinstance(location_data, str):
            location_name = location_data
        else:
            location_name = None

        job_location = (
            [{"address": location_name}]
            if location_name
            else None
        )

        normalized = normalize_job(
            {
                "title": item.get("title"),
                "identifier": item.get("id"),
                "url": item.get("absolute_url"),
                "description": unescape(
                    item.get("content") or ""
                ),
                "datePosted": item.get("first_published"),
                "validThrough": item.get("application_deadline"),
                "jobLocation": job_location,
            },
            source_url=page_url,
            source_company=company_name,
            ats_provider="Greenhouse",
            detail_extraction_method="Greenhouse Job Board API",
        )

        normalized["company_name"] = company_name

        normalized["department"] = [
            department.get("name")
            for department in item.get("departments") or []
            if department.get("name")
        ]

        normalized["offices"] = [
            office.get("name")
            for office in item.get("offices") or []
            if office.get("name")
        ]

        normalized_jobs.append(normalized)

        if len(normalized_jobs) >= max_jobs:
            break

    return normalized_jobs
async def extract_lever_jobs(
    page_url,
    client,
    company_name=None,
    max_jobs=50,
):
    """Extract vacancies from the public Lever Postings API."""

    parsed = urlparse(page_url)

    if parsed.hostname not in {
        "jobs.lever.co",
        "jobs.eu.lever.co",
    }:
        return []

    path_parts = [
        part for part in parsed.path.strip("/").split("/")
        if part
    ]

    if not path_parts:
        return []

    board_slug = path_parts[0]

    api_url = (
        f"https://api.lever.co/v0/postings/{board_slug}"
    )

    response = await client.get(
        api_url,
        params={"mode": "json"},
    )
    response.raise_for_status()

    lever_jobs = response.json()

    if not isinstance(lever_jobs, list):
        raise ValueError("Unexpected Lever API response format.")

    normalized_jobs = []

    for item in lever_jobs:
        categories = item.get("categories") or {}

        if not isinstance(categories, dict):
            categories = {}

        # Extract locations.
        all_locations = categories.get("allLocations") or []

        if isinstance(all_locations, str):
            all_locations = [all_locations]

        if not all_locations and categories.get("location"):
            all_locations = [categories["location"]]

        job_location = [
            {"address": location}
            for location in all_locations
            if isinstance(location, str) and location.strip()
        ]

        # Convert Lever salary data into the existing
        # Schema.org salary structure.
        salary = item.get("salaryRange") or {}
        salary_data = None

        if isinstance(salary, dict) and salary:
            interval = salary.get("interval")

            unit_mapping = {
                "per-year-salary": "year",
                "per-month-salary": "month",
                "per-week-salary": "week",
                "per-hour-wage": "hour",
            }

            salary_data = {
                "currency": salary.get("currency"),
                "value": {
                    "minValue": salary.get("min"),
                    "maxValue": salary.get("max"),
                    "unitText": unit_mapping.get(interval),
                },
            }

        # Convert Lever's Unix timestamp (milliseconds)
        # into an ISO 8601 date.
        created_at = item.get("createdAt")
        date_posted = None

        if created_at is not None:
            date_posted = datetime.fromtimestamp(
                float(created_at) / 1000,
                tz=timezone.utc,
            ).isoformat()

        # Prefer plain-text descriptions.
                # Prefer the main plain-text description.
        description = (
            item.get("descriptionPlain")
            or item.get("descriptionBodyPlain")
            or item.get("description")
            or ""
        )

        # Some Lever postings store their content in lists
        # instead of the main description fields.
        if not description:
            description_sections = []

            for section in item.get("lists") or []:
                if not isinstance(section, dict):
                    continue

                heading = clean_text(section.get("text"))
                content = clean_text(section.get("content"))

                section_text = "\n".join(
                    part for part in [heading, content] if part
                )

                if section_text:
                    description_sections.append(section_text)

            description = "\n\n".join(description_sections)
        

        hosted_url = item.get("hostedUrl")
        apply_url = item.get("applyUrl") or hosted_url

        normalized = normalize_job(
            {
                "title": item.get("text"),
                "identifier": item.get("id"),
                "url": apply_url,
                "description": description,
                "datePosted": date_posted,
                "jobLocation": job_location,
                "employmentType": categories.get("commitment"),
                "baseSalary": salary_data,
            },
            source_url=page_url,
            source_company=company_name,
            ats_provider="Lever",
            detail_extraction_method="Lever Postings API",
        )

        normalized["company_name"] = company_name

        # Preserve additional Lever-specific information.
        normalized["hosted_url"] = hosted_url
        normalized["apply_url"] = apply_url
        normalized["workplace_type"] = item.get("workplaceType")
        normalized["department"] = categories.get("department")
        normalized["team"] = categories.get("team")
        normalized["all_locations"] = all_locations

        workplace_mapping = {
            "remote": "Remote",
            "hybrid": "Hybrid",
            "onsite": "On-site",
            "on-site": "On-site",
        }

        workplace_type = item.get("workplaceType")

        normalized["workplace_category"] = (
            workplace_mapping.get(
                str(workplace_type).lower(),
                "Unknown",
            )
            if workplace_type
            else "Unknown"
        )

        normalized_jobs.append(normalized)

        if len(normalized_jobs) >= max_jobs:
            break

    return normalized_jobs






async def extract_job_listings(
    page_url: str,
    company_name: str | None = None,
    ats_provider: str | None = None,
    max_jobs: int = 50,
    enrich_details: bool = True,
) -> dict:

    if not page_url or not page_url.strip():
        raise ValueError("A jobs page URL is required.")

    parsed = urlparse(page_url)

    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Invalid jobs page URL.")

    if max_jobs < 1:
        raise ValueError("max_jobs must be at least 1.")

    async with httpx.AsyncClient(
        timeout=30,
        follow_redirects=True,
        headers={"User-Agent": USER_AGENT},
    ) as client:

        try:
            html, final_url = await fetch_html(page_url, client)
        except httpx.HTTPError as exc:
            return {
                "success": False,
                "page_url": page_url,
                "total_jobs": 0,
                "jobs": [],
                "message": f"Could not access jobs page: {exc}",
            }

        if not html:
            return {
                "success": False,
                "page_url": page_url,
                "total_jobs": 0,
                "jobs": [],
                "message": "The page did not return HTML.",
            }
        
        # Try the official Ashby Posting API first.
        if (
            urlparse(final_url).hostname == "jobs.ashbyhq.com"
            or (ats_provider and ats_provider.lower() == "ashby")
        ):
            try:
                ashby_jobs = await extract_ashby_jobs(
                    page_url=final_url,
                    client=client,
                    company_name=company_name,
                    max_jobs=max_jobs,
                )

                if ashby_jobs:
                    return {
                        "success": True,
                        "page_url": final_url,
                        "source_company": company_name,
                        "ats_provider": "Ashby",
                        "extraction_method": "Ashby Posting API",
                        "listing_discovery_method": "Ashby Posting API",
                        "total_jobs": len(ashby_jobs),
                        "jobs": ashby_jobs,
                        "detail_extraction_summary": {
                            "Ashby Posting API": len(ashby_jobs)
                        },
                        "message": "Ashby listings retrieved successfully.",
                    }

            except (
                httpx.HTTPError,
                ValueError,
                KeyError,
                TypeError,
            ) as exc:
                print(
                    f"Ashby extraction failed: "
                    f"{type(exc).__name__}: {exc}"
                )
        
        # Try the official Greenhouse Job Board API.
        if (
            urlparse(final_url).hostname in {
                "boards.greenhouse.io",
                "job-boards.greenhouse.io",
            }
            or (ats_provider and ats_provider.lower() == "greenhouse")
        ):
            try:
                greenhouse_jobs = await extract_greenhouse_jobs(
                    page_url=page_url,
                    client=client,
                    company_name=company_name,
                    max_jobs=max_jobs,
                )

                if greenhouse_jobs:
                    return {
                        "success": True,
                        "page_url": final_url,
                        "source_company": company_name,
                        "ats_provider": "Greenhouse",
                        "extraction_method": "Greenhouse Job Board API",
                        "listing_discovery_method": "Greenhouse Job Board API",
                        "total_jobs": len(greenhouse_jobs),
                        "jobs": greenhouse_jobs,
                        "detail_extraction_summary": {
                            "Greenhouse Job Board API": len(
                                greenhouse_jobs
                            )
                        },
                        "message": (
                            "Greenhouse listings retrieved successfully."
                        ),
                    }

            except (
                httpx.HTTPError,
                ValueError,
                KeyError,
                TypeError,
            ) as exc:
                print(
                    f"Greenhouse extraction failed: "
                    f"{type(exc).__name__}: {exc}"
                )


        # Try Sourceflow first.
                # Try the official Lever Postings API.
        if (
            urlparse(page_url).hostname in {
                "jobs.lever.co",
                "jobs.eu.lever.co",
            }
            or (ats_provider and ats_provider.lower() == "lever")
        ):
            try:
                lever_jobs = await extract_lever_jobs(
                    page_url=page_url,
                    client=client,
                    company_name=company_name,
                    max_jobs=max_jobs,
                )

                if lever_jobs:
                    return {
                        "success": True,
                        "page_url": final_url,
                        "source_company": company_name,
                        "ats_provider": "Lever",
                        "extraction_method": "Lever Postings API",
                        "listing_discovery_method": "Lever Postings API",
                        "total_jobs": len(lever_jobs),
                        "jobs": lever_jobs,
                        "detail_extraction_summary": {
                            "Lever Postings API": len(lever_jobs)
                        },
                        "message": (
                            "Lever listings retrieved successfully."
                        ),
                    }

            except (
                httpx.HTTPError,
                ValueError,
                KeyError,
                TypeError,
                OverflowError,
            ) as exc:
                print(
                    f"Lever extraction failed: "
                    f"{type(exc).__name__}: {exc}"
                )
        try:
            sourceflow = await extract_sourceflow_jobs(
                page_url=final_url,
                client=client,
                company_name=company_name,
                ats_provider=ats_provider,
                max_jobs=1000,
            )

            jobs = sourceflow.get("jobs", [])

            if jobs:
                jobs = jobs[:max_jobs]

                return {
                    "success": True,
                    "page_url": final_url,
                    "source_company": company_name,
                    "ats_provider": ats_provider or "Sourceflow",
                    "extraction_method": "Sourceflow API",
                    "listing_discovery_method": "Sourceflow API",
                    "pagination": {
                        "supported": True,
                        "total_available": sourceflow.get("total_available"),
                        "total_extracted": sourceflow.get("total_extracted"),
                        "extraction_complete": sourceflow.get(
                            "extraction_complete"
                        ),
                        "api_url": sourceflow.get("api_url"),
                    },
                    "detail_extraction_summary": dict(
                        Counter(
                            j.get("detail_extraction_method", "Sourceflow API")
                            for j in jobs
                        )
                    ),
                    "employer_identification_summary": dict(
                        Counter(
                            j.get("employer_identification_status", "unknown")
                            for j in jobs
                        )
                    ),
                    "total_jobs": len(jobs),
                    "jobs": jobs,
                    "message": "Sourceflow listings retrieved.",
                }

        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            print(
                f"Sourceflow extraction failed: "
                f"{type(exc).__name__}: {exc}"
            )

        # Existing fallback extraction methods.
        soup = BeautifulSoup(html, "html.parser")

        jobs = extract_jsonld_jobs(
            soup, final_url, company_name, ats_provider
        )
        method = "JSON-LD"

        if not jobs:
            jobs = extract_card_details(
                soup, final_url, company_name, ats_provider
            )
            method = "HTML listing cards"

        if not jobs:
            jobs = []

            for item in extract_job_links(soup, final_url):
                job = {
                    "job_title": item["job_title"],
                    "company_name": None,
                    "source_company": company_name,
                    "location": None,
                    "employment_type": None,
                    "description": None,
                    "application_url": item["application_url"],
                    "date_posted": None,
                    "valid_through": None,
                    "salary": None,
                    "job_id": None,
                    "ats_provider": ats_provider,
                    "source_url": final_url,
                    "detail_extraction_method": "Not enriched",
                }
                job.update(
                    employer_metadata(
                        status="unknown",
                        method="Not available",
                    )
                )
                jobs.append(job)

            method = "Job links"

        unique_jobs = []
        seen_urls = set()

        for job in jobs:
            url = job.get("application_url")
            if url and url not in seen_urls:
                seen_urls.add(url)
                unique_jobs.append(job)

        unique_jobs = unique_jobs[:max_jobs]

        if enrich_details and unique_jobs:
            semaphore = asyncio.Semaphore(5)

            async def enrich(job):
                description = job.get("description")
                if description and len(description) > 150:
                    return job

                url = job.get("application_url")
                if not url:
                    return job

                async with semaphore:
                    detail = await extract_job_detail(
                        url, client, company_name, ats_provider
                    )

                if detail:
                    job.update({
                        k: v for k, v in detail.items()
                        if v is not None
                    })

                return job

            unique_jobs = await asyncio.gather(
                *(enrich(job) for job in unique_jobs)
            )

    return {
        "success": True,
        "page_url": final_url,
        "source_company": company_name,
        "ats_provider": ats_provider,
        "extraction_method": method,
        "listing_discovery_method": method,
        "pagination": {
            "supported": False,
            "total_extracted": len(unique_jobs),
            "extraction_complete": None,
        },
        "detail_extraction_summary": dict(
            Counter(
                j.get("detail_extraction_method", "Unknown")
                for j in unique_jobs
            )
        ),
        "employer_identification_summary": dict(
            Counter(
                j.get("employer_identification_status", "unknown")
                for j in unique_jobs
            )
        ),
        "total_jobs": len(unique_jobs),
        "jobs": unique_jobs,
        "message": (
            "Job listings extracted successfully."
            if unique_jobs else "No job listings were identified."
        ),
    }
