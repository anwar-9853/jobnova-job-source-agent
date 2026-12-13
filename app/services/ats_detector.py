
import re
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup


ATS_PROVIDERS = {
    "Greenhouse": {
        "domains": ["greenhouse.io"],
        "markers": ["greenhouse-embed", "greenhouse.io/embed"],
    },
    "Lever": {
        "domains": ["lever.co", "eu.lever.co"],
        "markers": ["lever-jobs", "api.lever.co"],
    
    },
    "Workday": {
        "domains": ["myworkdayjobs.com", "myworkday.com", "workday.com"],
        "markers": ["workday-cxs", "wd1.myworkdaysite.com", "wd5.myworkdaysite.com"],
    },
    "Ashby": {
        "domains": ["ashbyhq.com"],
        "markers": ["ashby-embed", "jobs.ashbyhq.com"],
    },
    "SmartRecruiters": {
        "domains": ["smartrecruiters.com"],
        "markers": ["smartrecruiters", "careersection"],
    },
    "Workable": {
        "domains": ["workable.com"],
        "markers": ["apply.workable.com", "workable-job-board"],
    },
    "iCIMS": {
        "domains": ["icims.com"],
        "markers": ["icims.com/jobs", "icims-portal"],
    },
    "Taleo": {
        "domains": ["taleo.net"],
        "markers": ["taleo.net/careersection"],
    },
    "BambooHR": {
        "domains": ["bamboohr.com"],
        "markers": ["bamboohr.com/careers"],
    },
    "Jobvite": {
        "domains": ["jobvite.com"],
        "markers": ["jobs.jobvite.com"],
    },
}


def extract_page_urls(soup: BeautifulSoup) -> list[str]:
    """Collect URLs embedded in links, scripts and forms."""

    urls = []

    for tag in soup.find_all(["a", "iframe", "script", "form"]):
        for attribute in [
            "href",
            "src",
            "action",
            "data-url",
            "data-href",
        ]:
            value = tag.get(attribute)

            if value:
                urls.append(value)

    return urls


def domain_matches(hostname: str, domain: str) -> bool:
    hostname = hostname.lower().removeprefix("www.")
    domain = domain.lower().removeprefix("www.")

    return hostname == domain or hostname.endswith("." + domain)


def detect_provider(page_url: str, html: str) -> dict:
    """Identify an ATS using its domains and embedded HTML evidence."""

    soup = BeautifulSoup(html, "html.parser")
    embedded_urls = extract_page_urls(soup)

    searchable_content = (
        html.lower()
        + " "
        + " ".join(embedded_urls).lower()
    )

    evidence = {}
    all_urls = [page_url] + embedded_urls

    for provider, config in ATS_PROVIDERS.items():
        matched_domains = []
        matched_markers = []

        for url in all_urls:
            parsed = urlparse(url)

            if not parsed.hostname:
                continue

            for domain in config["domains"]:
                if domain_matches(parsed.hostname, domain):
                    matched_domains.append(url)
                    break

        for marker in config["markers"]:
            if marker.lower() in searchable_content:
                matched_markers.append(marker)

        if matched_domains or matched_markers:
            evidence[provider] = {
                "domain_matches": list(set(matched_domains)),
                "html_markers": list(set(matched_markers)),
            }

    if not evidence:
        return {
            "ats_detected": False,
            "ats_provider": None,
            "ats_status": "unsupported_or_not_detected",
            "confidence": "low",
            "evidence": [],
        }

    ranked = sorted(
        evidence.items(),
        key=lambda item: (
            bool(item[1]["domain_matches"]),
            len(item[1]["domain_matches"]),
            len(item[1]["html_markers"]),
        ),
        reverse=True,
    )

    provider, provider_evidence = ranked[0]

    has_domain_match = bool(provider_evidence["domain_matches"])

    return {
        "ats_detected": True,
        "ats_provider": provider,
        "ats_status": "identified",
        "confidence": "high" if has_domain_match else "medium",
        "evidence": (
            provider_evidence["domain_matches"]
            + provider_evidence["html_markers"]
        ),
        "other_detected_providers": [
            name for name, _ in ranked[1:]
        ],
    }


async def detect_ats(page_url: str) -> dict:
    """Fetch a careers/jobs page and identify its ATS provider."""

    if not page_url or not page_url.strip():
        raise ValueError("A careers or jobs page URL is required.")

    parsed = urlparse(page_url)

    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("Invalid page URL.")

    try:
        async with httpx.AsyncClient(
            timeout=30,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        ) as client:
            response = await client.get(page_url)
            response.raise_for_status()

            if "text/html" not in response.headers.get("content-type", ""):
                return {
                    "success": False,
                    "page_url": page_url,
                    "ats_detected": False,
                    "ats_provider": None,
                    "ats_status": "detection_unavailable",
                    "confidence": "unknown",
                    "evidence": [],
                    "message": "The page did not return HTML.",
                }

            html = response.text

    except httpx.HTTPError as exc:
        return {
            "success": False,
            "page_url": page_url,
            "ats_detected": False,
            "ats_provider": None,
            "ats_status": "detection_unavailable",
            "confidence": "unknown",
            "evidence": [],
            "message": f"Could not access careers page: {exc}",
        }

    detection = detect_provider(str(response.url), html)

    return {
        "success": True,
        "page_url": str(response.url),
        **detection,
        "message": (
            "ATS provider identified."
            if detection["ats_detected"]
            else "No supported ATS provider detected."
        ),
    }
