import asyncio
import os
import re
from urllib.parse import urlparse, urlunparse, urljoin

import httpx
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from rapidfuzz import fuzz
from app.services.ats_detector import ATS_PROVIDERS, extract_page_urls
load_dotenv()

TAVILY_SEARCH_URL = "https://api.tavily.com/search"

EXCLUDED_DOMAINS = {
    "linkedin.com",
    "facebook.com",
    "instagram.com",
    "twitter.com",
    "x.com",
    "youtube.com",
    "glassdoor.com",
    "indeed.com",
    "wikipedia.org",
}

CAREER_PATHS = [
    "/careers",
    "/careers/search",
    "/career",
    "/career/search",
    "/join-us",
    "/work-with-us",
    "/work-for-us",
    "/about/careers",
]

JOB_PATHS = [
    "/jobs",
    "/vacancies",
    "/openings",
    "/positions",
    "/opportunities",
]

GENERAL_JOB_PATHS = set(JOB_PATHS) | {
    "/careers/search",
    "/career/search",
    "/careers/jobs",
    "/career/jobs",
}


def normalize_domain(url: str) -> str:
    return (
        (urlparse(url).hostname or "")
        .lower()
        .removeprefix("www.")
    )


def normalize_url(url: str) -> str:
    parsed = urlparse(url)

    return urlunparse((
        parsed.scheme.lower(),
        parsed.netloc.lower(),
        parsed.path.rstrip("/") or "/",
        "",
        parsed.query,
        "",
    ))


def is_excluded_domain(url: str) -> bool:
    hostname = normalize_domain(url)

    return any(
        hostname == domain or hostname.endswith("." + domain)
        for domain in EXCLUDED_DOMAINS
    )


def is_same_company_domain(
    candidate_url: str,
    company_website: str,
) -> bool:
    candidate_domain = normalize_domain(candidate_url)
    company_domain = normalize_domain(company_website)

    return bool(
        candidate_domain
        and company_domain
        and (
            candidate_domain == company_domain
            or candidate_domain.endswith("." + company_domain)
        )
    )


def classify_career_page(url: str, title: str, page_text: str = ""):
    path = urlparse(url).path.lower().rstrip("/")
    segments = set(path.split("/"))

    title_lower = title.lower()
    text_lower = page_text.lower()

    career_indicators = (
        bool(segments & {"career", "careers"})
        or "career opportunities" in title_lower
        or "careers at " in title_lower
        or "join our team" in title_lower
    )

    jobs_indicators = (
        bool(segments & {
            "jobs",
            "job",
            "vacancies",
            "openings",
            "positions",
            "opportunities",
        })
        or "job listings" in title_lower
        or "current vacancies" in title_lower
        or "browse jobs" in title_lower
        or "latest jobs" in text_lower
        or "view all jobs" in text_lower
    )

    # These pages recruit employees for the company itself.
    # They are not automatically the company's customer-facing job board.
    if segments & {"join-us", "work-with-us", "work-for-us"}:
        return True, False

    return career_indicators, jobs_indicators


async def inspect_career_page(
    company_name: str,
    company_website: str,
    candidate: dict,
) -> dict | None:

    try:
        async with httpx.AsyncClient(
            timeout=15,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        ) as client:

            response = await client.get(candidate["url"])
            response.raise_for_status()

            if "text/html" not in response.headers.get(
                "content-type", ""
            ):
                return None

            soup = BeautifulSoup(response.text, "html.parser")

    except httpx.HTTPError:
        return None

    final_url = str(response.url)

    if not is_same_company_domain(final_url, company_website):
        return None

    title = (
        soup.title.get_text(" ", strip=True)
        if soup.title else ""
    )

    page_text = soup.get_text(" ", strip=True)

    # Detect real job-detail links on first-party career search pages.
    job_listing_links = []

    for link in soup.find_all("a", href=True):
        href = urljoin(final_url, link["href"])
        parsed_href = urlparse(href)
        path_lower = parsed_href.path.lower()

        if (
            is_same_company_domain(href, company_website)
            and (
                "/careers/listing/" in path_lower
                or "/jobs/" in path_lower
                or "/job/" in path_lower
            )
        ):
            job_listing_links.append(href)

    has_job_listings = bool(job_listing_links)

    company_score = max(
        fuzz.token_set_ratio(
            company_name.lower(),
            title.lower(),
        ),
        fuzz.token_set_ratio(
            company_name.lower(),
            page_text[:2000].lower(),
        ),
    )

    career_page, jobs_page = classify_career_page(
        final_url,
        title,
        page_text,
    )

    path = urlparse(final_url).path.lower().rstrip("/")

    is_general_jobs_page = path in GENERAL_JOB_PATHS

    # A career-search route is a job board only when it exposes
    # actual individual job listings.
    if is_general_jobs_page and has_job_listings:
        jobs_page = True

    # A canonical jobs URL on the verified company domain
    # is acceptable even if the company name is absent from its title.
    relevant = (
        company_score >= 40
        or (is_general_jobs_page and jobs_page)
    )

    if not relevant or not (career_page or jobs_page):
        return None

    return {
        "url": final_url,
        "page_title": title,
        "company_match_score": company_score,
        "search_score": candidate.get("search_score", 0),
        "same_company_domain": True,
        "is_career_page": career_page,
        "is_jobs_page": jobs_page,
        "is_general_jobs_page": is_general_jobs_page,
        "has_job_listings": has_job_listings,
        "job_listing_count": len(job_listing_links),
        "verification_method": (
            "first_party_job_listing_links"
            if is_general_jobs_page and has_job_listings
            else "company_domain_and_page_content"
        ),
        "accessible": True,
    }


async def search_career_pages(
    company_name: str,
    company_website: str,
) -> list[dict]:

    api_key = os.getenv("TAVILY_API_KEY")

    if not api_key:
        return []

    domain = normalize_domain(company_website)

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    payload = {
        "query": (
            f'"{company_name}" official careers page '
            f'jobs vacancies site:{domain}'
        ),
        "search_depth": "advanced",
        "max_results": 10,
    }

    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.post(
                TAVILY_SEARCH_URL,
                headers=headers,
                json=payload,
            )

            response.raise_for_status()
            data = response.json()

    except (httpx.HTTPError, ValueError):
        return []

    candidates = []
    seen_urls = set()

    for item in data.get("results", []):
        url = item.get("url")

        if not url or is_excluded_domain(url):
            continue

        if urlparse(url).scheme not in {"http", "https"}:
            continue

        if not is_same_company_domain(url, company_website):
            continue

        normalized_url = normalize_url(url)

        if normalized_url in seen_urls:
            continue

        seen_urls.add(normalized_url)

        candidates.append({
            "url": url,
            "title": item.get("title", ""),
            "content": item.get("content", ""),
            "search_score": item.get("score", 0),
        })

    return candidates



def get_ats_provider(url: str) -> str | None:
    hostname = (urlparse(url).hostname or "").lower()

    for provider, config in ATS_PROVIDERS.items():
        if any(
            hostname == domain or hostname.endswith("." + domain)
            for domain in config["domains"]
        ):
            return provider

    return None


async def inspect_external_ats_board(
    company_name: str,
    candidate_url: str,
    provider: str,
    source_url: str,
) -> dict | None:
    """Verify an ATS board linked directly from an official company page."""

    try:
        async with httpx.AsyncClient(
            timeout=20,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        ) as client:
            response = await client.get(candidate_url)
            response.raise_for_status()

            if "text/html" not in response.headers.get("content-type", ""):
                return None

            final_url = str(response.url)
            final_provider = get_ats_provider(final_url)

            if not final_provider:
                return None

            soup = BeautifulSoup(response.text, "html.parser")

            title = (
                soup.title.get_text(" ", strip=True)
                if soup.title else ""
            )

            page_text = soup.get_text(" ", strip=True)

    except (httpx.HTTPError, ValueError):
        return None

    url_text = (
        (urlparse(final_url).hostname or "")
        + " "
        + urlparse(final_url).path.replace("/", " ")
    ).replace("-", " ").replace("_", " ")

    title_score = fuzz.token_set_ratio(
        company_name.lower(),
        title.lower(),
    )

    url_score = fuzz.token_set_ratio(
        company_name.lower(),
        url_text.lower(),
    )

    text_score = fuzz.token_set_ratio(
        company_name.lower(),
        page_text[:4000].lower(),
    )

    company_score = max(
        title_score,
        url_score,
        text_score,
    )

    if company_score < 65:
        return None

    return {
        "url": final_url,
        "page_title": title,
        "company_match_score": company_score,
        "search_score": 1.0,
        "same_company_domain": False,
        "is_career_page": False,
        "is_jobs_page": True,
        "is_general_jobs_page": False,
        "accessible": True,
        "ats_provider": final_provider,
        "verified": True,
        "verification_method": (
            "official_company_link_and_company_match"
        ),
        "source_url": source_url,
    }



def extract_job_board_urls(data, limit=100):
    """Extract external ATS job URLs from nested JSON responses."""
    found = []

    def walk(value):
        if len(found) >= limit:
            return

        if isinstance(value, dict):
            for key, item in value.items():
                if (
                    isinstance(item, str)
                    and key.lower() in {
                        "joburl", "applyurl", "job_url",
                        "apply_url", "hostedurl",
                    }
                    and item.startswith(("https://", "http://"))
                ):
                    found.append(item)

                elif isinstance(item, (dict, list)):
                    walk(item)

        elif isinstance(value, list):
            for item in value:
                walk(item)

    walk(data)
    return list(dict.fromkeys(found))


def derive_ats_board_url(job_url, provider):
    """Derive a company-level board URL from an individual ATS job URL."""
    parsed = urlparse(job_url)
    parts = [part for part in parsed.path.split("/") if part]

    if not parts:
        return None

    if provider in {
        "Ashby", "Greenhouse", "Lever",
        "SmartRecruiters", "Workable",
    }:
        return f"{parsed.scheme}://{parsed.netloc}/{parts[0]}"

    return None


async def discover_external_ats_board(
    company_name: str,
    company_website: str,
    source_pages: list[str],
) -> dict | None:
    """
    Discover external ATS boards through:
    1. Direct links in official company HTML.
    2. Recruitment endpoints referenced by official JavaScript bundles.
    3. Job URLs returned by those endpoints.
    """

    source_urls = []
    seen_sources = set()

    for source_url in [company_website, *source_pages]:
        normalized = normalize_url(source_url)

        if normalized and normalized not in seen_sources:
            seen_sources.add(normalized)
            source_urls.append(source_url)

    candidates = []
    seen_candidates = set()
    api_candidates = set()

    async with httpx.AsyncClient(
        timeout=20,
        follow_redirects=True,
        headers={"User-Agent": "Mozilla/5.0"},
    ) as client:

        for source_url in source_urls:
            try:
                response = await client.get(source_url)
                response.raise_for_status()

                if "text/html" not in response.headers.get(
                    "content-type", ""
                ):
                    continue

                soup = BeautifulSoup(response.text, "html.parser")
                base_url = str(response.url)

            except httpx.HTTPError:
                continue

            # 1. Preserve direct ATS link discovery.
            for raw_url in extract_page_urls(soup):
                candidate_url = urljoin(base_url, raw_url.strip())

                if urlparse(candidate_url).scheme not in {
                    "http", "https"
                }:
                    continue

                provider = get_ats_provider(candidate_url)

                if provider:
                    normalized = normalize_url(candidate_url)

                    if normalized not in seen_candidates:
                        seen_candidates.add(normalized)
                        candidates.append({
                            "url": candidate_url,
                            "provider": provider,
                            "source_url": base_url,
                        })

            # 2. Collect JavaScript bundle URLs.
            script_urls = []

            for script in soup.find_all("script", src=True):
                script_url = urljoin(
                    base_url,
                    script.get("src", ""),
                )

                if urlparse(script_url).netloc == urlparse(base_url).netloc:
                    script_urls.append(script_url)

            script_urls = list(dict.fromkeys(script_urls))[:60]

            # 3. Inspect bundle contents for recruitment API routes.
            for script_url in script_urls:
                try:
                    js_response = await client.get(script_url)
                    js_response.raise_for_status()

                    if len(js_response.content) > 3_000_000:
                        continue

                    js_text = js_response.text

                except (httpx.HTTPError, UnicodeError):
                    continue

                # Discover API paths containing recruitment-related terms.
                patterns = [
                    r"""["']([^"']*/api/[^"']*)["']""",
                    r"""["']([^"']*(?:jobs|openings|careers|positions)[^"']*)["']""",
                ]

                for pattern in patterns:
                    for match in re.findall(pattern, js_text, re.I):
                        route = match.replace("\\/", "/")

                        if not any(
                            word in route.lower()
                            for word in (
                                "job", "career", "opening",
                                "position", "ashby", "greenhouse",
                                "lever", "recruit",
                            )
                        ):
                            continue

                        if route.startswith(("http://", "https://")):
                            api_url = route
                        elif route.startswith("/"):
                            api_url = urljoin(base_url, route)
                        else:
                            continue

                        parsed_api = urlparse(api_url)

                        # Only test endpoints on the official company domain.
                        if parsed_api.netloc != urlparse(base_url).netloc:
                            continue

                        api_candidates.add(api_url)

        # 4. Request discovered API endpoints and extract job URLs.
        for api_url in list(api_candidates)[:30]:
            try:
                api_response = await client.get(api_url)
                api_response.raise_for_status()

                if "json" not in api_response.headers.get(
                    "content-type", ""
                ).lower():
                    continue

                data = api_response.json()

            except (httpx.HTTPError, ValueError):
                continue

            job_urls = extract_job_board_urls(data)

            for job_url in job_urls:
                provider = get_ats_provider(job_url)

                if not provider:
                    continue

                board_url = derive_ats_board_url(
                    job_url,
                    provider,
                )

                if not board_url:
                    continue

                normalized = normalize_url(board_url)

                if normalized in seen_candidates:
                    continue

                seen_candidates.add(normalized)

                # Confirm company identity using the ATS company slug.
                slug = urlparse(board_url).path.strip("/").split("/")[0]
                company_score = fuzz.token_set_ratio(
                    company_name.lower(),
                    slug.replace("-", " ").replace("_", " ").lower(),
                )

                if company_score < 65:
                    continue

                candidates.append({
                    "url": board_url,
                    "provider": provider,
                    "source_url": api_url,
                    "company_match_score": company_score,
                    "verification_method": "official_company_api_job_urls",
                })

    if not candidates:
        return None

    # 5. Verify direct ATS pages using the existing verifier.
    direct_candidates = [
        item for item in candidates
        if item.get("verification_method") is None
    ]

    results = await asyncio.gather(
        *[
            inspect_external_ats_board(
                company_name,
                item["url"],
                item["provider"],
                item["source_url"],
            )
            for item in direct_candidates[:30]
        ],
        return_exceptions=True,
    )

    verified = [
        item for item in results
        if isinstance(item, dict) and item.get("verified")
    ]

    # API-derived candidates have evidence from multiple actual job URLs.
    for item in candidates:
        if item.get("verification_method") == "official_company_api_job_urls":
            verified.append({
                "url": item["url"],
                "page_title": company_name + " Jobs",
                "company_match_score": item["company_match_score"],
                "search_score": 1.0,
                "same_company_domain": False,
                "is_career_page": False,
                "is_jobs_page": True,
                "is_general_jobs_page": True,
                "accessible": True,
                "ats_provider": item["provider"],
                "verified": True,
                "verification_method": item["verification_method"],
                "source_url": item["source_url"],
            })

    verified.sort(
        key=lambda item: item["company_match_score"],
        reverse=True,
    )

    return verified[0] if verified else None


async def discover_career_page(
    company_name: str,
    company_website: str,
) -> dict:

    if not company_name or not company_name.strip():
        raise ValueError("Company name is required.")

    if not company_website or not normalize_domain(company_website):
        raise ValueError("A valid company website is required.")

    company_name = company_name.strip()

    # First: check common career and jobs paths directly.
    direct_candidates = []

    for path in CAREER_PATHS + JOB_PATHS:
        direct_candidates.append({
            "url": urljoin(
                company_website.rstrip("/") + "/",
                path.lstrip("/"),
            ),
            "search_score": 1.0,
        })

    # Inspect direct candidates concurrently.
    direct_results = await asyncio.gather(
        *[
            inspect_career_page(
                company_name,
                company_website,
                candidate,
            )
            for candidate in direct_candidates
        ],
        return_exceptions=True,
    )

    inspected = [
        result
        for result in direct_results
        if isinstance(result, dict)
    ]

    # If a jobs page was found, there is no need to depend on Tavily.
    # Otherwise, search for less conventional career page URLs.
    if not any(item["is_jobs_page"] for item in inspected):
        search_candidates = await search_career_pages(
            company_name,
            company_website,
        )

        direct_urls = {
            normalize_url(item["url"])
            for item in direct_candidates
        }

        search_candidates = [
            candidate
            for candidate in search_candidates
            if normalize_url(candidate["url"]) not in direct_urls
        ]

        search_results = await asyncio.gather(
            *[
                inspect_career_page(
                    company_name,
                    company_website,
                    candidate,
                )
                for candidate in search_candidates
            ],
            return_exceptions=True,
        )

        inspected.extend(
            result
            for result in search_results
            if isinstance(result, dict)
        )

    # Follow recruitment links from official company pages.
    external_ats_board = await discover_external_ats_board(
        company_name,
        company_website,
        [item["url"] for item in inspected],
    )

    if external_ats_board:
        inspected.append(external_ats_board)

    # Remove duplicate final URLs.
    unique_pages = {}

    for item in inspected:
        unique_pages[normalize_url(item["url"])] = item

    inspected = list(unique_pages.values())

    career_pages = [
        item for item in inspected
        if item["is_career_page"]
    ]

    jobs_pages = [
        item for item in inspected
        if item["is_jobs_page"]
    ]

    career_pages.sort(
        key=lambda item: (
            item["company_match_score"],
            item["search_score"],
        ),
        reverse=True,
    )

    jobs_pages.sort(
        key=lambda item: (
            item["is_general_jobs_page"],
            item["company_match_score"],
            item["search_score"],
        ),
        reverse=True,
    )

    careers_url = (
        career_pages[0]["url"]
        if career_pages else None
    )

    selected_jobs_page = jobs_pages[0] if jobs_pages else None

    jobs_page_url = (
        selected_jobs_page["url"]
        if selected_jobs_page else None
    )

    jobs_page_verified = bool(
        selected_jobs_page
        and (
            selected_jobs_page.get("verified") is True
            or (
                selected_jobs_page.get("same_company_domain") is True
                and selected_jobs_page.get("is_general_jobs_page") is True
                and selected_jobs_page.get("has_job_listings") is True
                and selected_jobs_page.get("job_listing_count", 0) > 0
            )
        )
    )

    success = bool(careers_url or jobs_page_url)

    return {
        "success": success,
        "company_name": company_name,
        "company_website": company_website,
        "careers_url": careers_url,
        "jobs_page_url": jobs_page_url,
        "jobs_page_verified": jobs_page_verified,
        "jobs_page_verification_method": (
            selected_jobs_page.get("verification_method")
            if selected_jobs_page else None
        ),
        "ats_provider": (
            external_ats_board.get("ats_provider")
            if external_ats_board else None
        ),
        "ats_board_verified": bool(external_ats_board),
        "candidates": inspected,
        "message": (
            "Career and/or job listing pages discovered."
            if success
            else "No accessible career or job listing pages identified."
        ),
    }
