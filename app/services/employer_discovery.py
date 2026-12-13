
import asyncio
import json
import logging
import os
import re
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from rapidfuzz import fuzz

load_dotenv()

logger = logging.getLogger(__name__)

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
    "reed.co.uk",
    "totaljobs.com",
    "ziprecruiter.com",
}

STOP_WORDS = {
    "the", "and", "for", "with", "you", "your", "our",
    "are", "this", "that", "will", "from", "have",
    "has", "was", "were", "who", "what", "when",
    "where", "how", "about", "looking", "role",
    "job", "company", "work", "working", "experience",
    "skills", "strong", "ability", "successful",
    "candidate", "opportunity", "responsibilities",
    "including", "within", "across", "their",
    "they", "them", "into", "through", "which",
    "would", "should", "must", "also", "more",
}


def normalize_name(value: str) -> str:
    value = (value or "").lower()

    value = re.sub(
        r"\b(limited|ltd|incorporated|inc|llc|plc|gmbh)\b",
        "",
        value,
    )

    return re.sub(r"[^a-z0-9]", "", value)


def same_company(first: str, second: str) -> bool:
    first_normalized = normalize_name(first)
    second_normalized = normalize_name(second)

    if not first_normalized or not second_normalized:
        return False

    return (
        first_normalized == second_normalized
        or fuzz.ratio(first_normalized, second_normalized) >= 90
    )


def get_hostname(url: str) -> str:
    return (urlparse(url).hostname or "").lower().removeprefix("www.")


def is_excluded_url(url: str) -> bool:
    hostname = get_hostname(url)

    return any(
        hostname == domain or hostname.endswith("." + domain)
        for domain in EXCLUDED_DOMAINS
    )


def iter_jsonld_objects(data):
    if isinstance(data, list):
        for item in data:
            yield from iter_jsonld_objects(item)

    elif isinstance(data, dict):
        yield data

        for value in data.values():
            if isinstance(value, (dict, list)):
                yield from iter_jsonld_objects(value)


def has_type(data: dict, expected: str) -> bool:
    item_type = data.get("@type", [])

    if isinstance(item_type, str):
        item_type = [item_type]

    return expected in item_type


def extract_jsonld_objects(html: str) -> list[dict]:
    soup = BeautifulSoup(html, "html.parser")
    objects = []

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

        objects.extend(iter_jsonld_objects(data))

    return objects


def extract_job_postings(html: str) -> list[dict]:
    return [
        item
        for item in extract_jsonld_objects(html)
        if has_type(item, "JobPosting")
    ]


def organization_name(value) -> str | None:
    if isinstance(value, dict):
        name = value.get("name")
        return (
            name.strip()
            if isinstance(name, str) and name.strip()
            else None
        )

    if isinstance(value, str) and value.strip():
        return value.strip()

    return None


def extract_location(posting: dict) -> str:
    locations = posting.get("jobLocation", [])

    if isinstance(locations, dict):
        locations = [locations]

    parts = []

    for location in locations:
        if not isinstance(location, dict):
            continue

        address = location.get("address", {})

        if isinstance(address, dict):
            for key in (
                "addressLocality",
                "addressRegion",
                "addressCountry",
            ):
                value = address.get(key)

                if isinstance(value, dict):
                    value = value.get("name")

                if value:
                    parts.append(str(value))

    return ", ".join(dict.fromkeys(parts))


def extract_description_text(value) -> str:
    if not isinstance(value, str):
        return ""

    return BeautifulSoup(
        value,
        "html.parser",
    ).get_text(" ", strip=True)



def get_distinctive_phrase(description: str) -> str:
    """
    Extract a useful, distinctive sentence from a job description.
    Preserve technical terms and remove generic recruitment language.
    """

    text = extract_description_text(description)
    text = re.sub(r"\s+", " ", text).strip()

    if not text:
        return ""

    generic_phrases = [
        "we are looking for",
        "we're looking for",
        "we are seeking",
        "we're seeking",
        "the ideal candidate",
        "strong communication skills",
        "ability to work",
        "join our team",
        "growing organisation",
        "growing organization",
        "exciting opportunity",
    ]

    sentences = re.split(r"(?<=[.!?])\s+", text)

    candidates = []

    for sentence in sentences:
        sentence = sentence.strip()

        if len(sentence) < 40:
            continue

        lowered = sentence.lower()

        for phrase in generic_phrases:
            lowered = lowered.replace(phrase, " ")

        words = re.findall(
            r"[A-Za-z][A-Za-z0-9+#./-]*",
            lowered,
        )

        meaningful = [
            word for word in words
            if word not in STOP_WORDS
        ]

        if len(meaningful) < 5:
            continue

        technical_terms = {
            "python", "java", "aws", "azure", "docker",
            "kubernetes", "soc", "mdr", "siem", "edr",
            "penetration", "testing", "cyber", "security",
            "incident", "response", "vulnerability",
            "machine", "learning", "pytorch", "tensorflow",
            "fastapi", "react", "sql", "nlp",
        }

        technical_count = sum(
            word.lower() in technical_terms
            for word in meaningful
        )

        score = (
            len(set(word.lower() for word in meaningful))
            + technical_count * 3
        )

        candidates.append((score, sentence))

    if not candidates:
        return ""

    best_sentence = max(
        candidates,
        key=lambda item: item[0],
    )[1]

    words = best_sentence.split()

    return " ".join(words[:25])

def build_search_queries(
    job: dict,
    source_company: str,
) -> list[str]:
    title = (job.get("job_title") or "").strip()
    location = (job.get("location") or "").strip()
    description = extract_description_text(
        job.get("description") or ""
    )

    phrase = get_distinctive_phrase(description)

    technical_terms = [
        "SOC/MDR",
        "penetration testing",
        "security consulting",
        "incident response",
        "vulnerability management",
        "SIEM",
        "cyber security",
    ]

    description_lower = description.lower()

    matched_terms = [
        term for term in technical_terms
        if term.lower() in description_lower
    ]

    keywords = " ".join(matched_terms[:5])

    queries = []

    if title and phrase:
        queries.append(
            f'"{title}" "{phrase}"'
        )

    if title and location and keywords:
        queries.append(
            f'"{title}" "{location}" {keywords}'
        )

    if phrase:
        queries.append(
            f'"{phrase}"'
        )

    if title and keywords:
        queries.append(
            f'"{title}" {keywords} employer careers'
        )

    return list(dict.fromkeys(queries))



async def search_employer_candidates(
    job: dict,
    source_company: str,
    max_results: int = 8,
) -> list[dict]:
    api_key = os.getenv("TAVILY_API_KEY")

    if not api_key:
        raise ValueError("TAVILY_API_KEY is missing.")

    queries = build_search_queries(job, source_company)

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    async def run_search(client, query):
        response = await client.post(
            TAVILY_SEARCH_URL,
            headers=headers,
            json={
                "query": query,
                "search_depth": "advanced",
                "max_results": max_results,
                "include_answer": False,
            },
        )

        response.raise_for_status()
        return response.json().get("results", [])

    async with httpx.AsyncClient(timeout=40) as client:
        search_results = await asyncio.gather(
            *[
                run_search(client, query)
                for query in queries
            ],
            return_exceptions=True,
        )

    candidates = []
    seen_urls = set()

    for result in search_results:
        if isinstance(result, Exception):
            logger.warning(
                "One employer search query failed: %s",
                result,
            )
            continue

        for item in result:
            url = item.get("url")

            if not url or is_excluded_url(url):
                continue

            normalized_url = url.rstrip("/")

            if normalized_url in seen_urls:
                continue

            seen_urls.add(normalized_url)

            candidates.append({
                "url": url,
                "title": item.get("title", ""),
                "content": item.get("content", ""),
                "search_score": item.get("score", 0),
            })

            if len(candidates) >= max_results:
                return candidates

    return candidates


def extract_official_organization(
    objects: list[dict],
    page_url: str,
) -> str | None:
    """
    Accept an Organization only when its declared URL
    belongs to the same domain as the inspected page.
    """
    page_host = get_hostname(page_url)

    for item in objects:
        if not has_type(item, "Organization"):
            continue

        name = organization_name(item.get("name"))
        organization_url = item.get("url")

        if isinstance(organization_url, dict):
            organization_url = organization_url.get("@id")

        if not name or not isinstance(organization_url, str):
            continue

        organization_host = get_hostname(organization_url)

        if (
            organization_host
            and organization_host == page_host
        ):
            return name

    return None

def score_job_match(
    requested_title: str,
    requested_description: str,
    requested_location: str,
    candidate_title: str,
    candidate_description: str,
    candidate_location: str,
) -> dict | None:

    requested_title = (requested_title or "").strip()
    candidate_title = (candidate_title or "").strip()

    requested_description = (
        requested_description or ""
    ).strip()

    candidate_description = (
        candidate_description or ""
    ).strip()

    requested_location = (
        requested_location or ""
    ).strip()

    candidate_location = (
        candidate_location or ""
    ).strip()

    # A title is essential for identifying the same vacancy.
    if not requested_title or not candidate_title:
        return None

    title_score = fuzz.token_set_ratio(
        requested_title.lower(),
        candidate_title.lower(),
    )

    if title_score < 85:
        return None

    # Both descriptions must contain enough information to compare.
    if not requested_description or not candidate_description:
        return None

    description_score = fuzz.token_set_ratio(
        requested_description[:3000].lower(),
        candidate_description[:3000].lower(),
    )

    if description_score < 55:
        return None

    # If the original job has a location, the candidate must
    # explicitly provide a compatible location.
    if requested_location and not candidate_location:
        return None

    location_score = (
        fuzz.token_set_ratio(
            requested_location.lower(),
            candidate_location.lower(),
        )
        if requested_location and candidate_location
        else 0
    )

    if requested_location and location_score < 50:
        return None

    score = (
        title_score * 0.50
        + description_score * 0.35
        + location_score * 0.15
    )

    return {
        "title_match_score": round(title_score, 2),
        "description_match_score": round(
            description_score, 2
        ),
        "location_match_score": round(location_score, 2),
        "match_score": round(score, 2),
    }
async def inspect_employer_candidate(
    candidate: dict,
    job: dict,
    source_company: str,
) -> dict | None:
    """
    Identify an employer only from an independently published
    JobPosting that explicitly names a different hiringOrganization.

    A matching company website or Organization schema alone
    is not sufficient evidence.
    """

    url = candidate["url"]

    try:
        async with httpx.AsyncClient(
            timeout=20,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        ) as client:
            response = await client.get(url)
            response.raise_for_status()

            if "text/html" not in response.headers.get(
                "content-type", ""
            ):
                return None

            html = response.text

    except httpx.HTTPError as exc:
        logger.debug(
            "Could not inspect candidate %s: %s",
            url,
            exc,
        )
        return None

    page_url = str(response.url)

    # Do not accept the recruitment agency's own website
    # as independent employer evidence.
    if same_company(
        get_hostname(page_url),
        get_hostname(job.get("source_company_url") or ""),
    ):
        return None

    postings = extract_job_postings(html)

    requested_title = job.get("job_title") or ""
    requested_description = extract_description_text(
        job.get("description") or ""
    )
    requested_location = job.get("location") or ""

    matches = []

    for posting in postings:
        employer = organization_name(
            posting.get("hiringOrganization")
        )

        if not employer:
            continue

        if same_company(employer, source_company):
            continue

        candidate_description = extract_description_text(
            posting.get("description")
        )

        scores = score_job_match(
            requested_title,
            requested_description,
            requested_location,
            posting.get("title") or "",
            candidate_description,
            extract_location(posting),
        )

        if not scores:
            continue

        matches.append({
            "employer": employer,
            "evidence_type": (
                "Independent JobPosting hiringOrganization"
            ),
            "evidence_url": page_url,
            "job_title": posting.get("title"),
            **scores,
        })

    if not matches:
        return None

    return max(
        matches,
        key=lambda item: item["match_score"],
    )

async def discover_employer(
    job: dict,
    source_company: str,
) -> dict:
    current_status = job.get(
        "employer_identification_status"
    )

    if current_status == "identified_from_listing":
        return {
            "success": True,
            "identified": True,
            "hiring_company": job.get("hiring_company"),
            "status": current_status,
            "method": job.get("employer_extraction_method"),
            "evidence_url": job.get("employer_evidence_url"),
            "message": "Employer was already identified from the listing.",
        }

    if not job.get("job_title") or not source_company:
        return {
            "success": False,
            "identified": False,
            "hiring_company": None,
            "status": current_status or "unknown",
            "method": None,
            "evidence_url": None,
            "message": "Job title or source company is missing.",
        }

    try:
        candidates = await search_employer_candidates(
            job,
            source_company,
        )

    except Exception as exc:
        logger.exception("Employer search failed")

        return {
            "success": False,
            "identified": False,
            "hiring_company": None,
            "status": current_status or "unknown",
            "method": None,
            "evidence_url": None,
            "message": f"Employer search failed: {type(exc).__name__}",
        }

    semaphore = asyncio.Semaphore(5)

    async def inspect(candidate):
        async with semaphore:
            try:
                return await inspect_employer_candidate(
                    candidate,
                    job,
                    source_company,
                )
            except Exception:
                logger.exception(
                    "Unexpected candidate inspection error"
                )
                return None

    results = await asyncio.gather(
        *[inspect(candidate) for candidate in candidates]
    )

    matches = [
        result for result in results
        if result is not None
    ]

    matches.sort(
        key=lambda item: item["match_score"],
        reverse=True,
    )

    if not matches:
        return {
            "success": True,
            "identified": False,
            "hiring_company": None,
            "status": current_status or "undisclosed",
            "method": "Multi-query search; no verified matching employer",
            "evidence_url": None,
            "candidates_inspected": len(candidates),
            "message": "No sufficiently verified employer was found.",
        }

    best = matches[0]

    if best["match_score"] < 78:
        return {
            "success": True,
            "identified": False,
            "hiring_company": None,
            "status": current_status or "undisclosed",
            "method": "Candidate evidence below acceptance threshold",
            "evidence_url": best["evidence_url"],
            "best_candidate": best,
            "candidates_inspected": len(candidates),
            "message": "Candidate found, but evidence was insufficient.",
        }

    return {
        "success": True,
        "identified": True,
        "hiring_company": best["employer"],
        "status": "identified_externally",
        "method": best["evidence_type"],
        "evidence_url": best["evidence_url"],
        "confidence_score": best["match_score"],
        "best_candidate": best,
        "candidates_inspected": len(candidates),
        "message": "Employer identified from matching external evidence.",
    }
