
import os
from urllib.parse import urlparse, parse_qs

import httpx
from dotenv import load_dotenv
from rapidfuzz import fuzz
from app.browser.browser_manager import BrowserManager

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


def is_excluded_domain(url: str) -> bool:
    hostname = (urlparse(url).hostname or "").lower()

    return any(
        hostname == domain or hostname.endswith("." + domain)
        for domain in EXCLUDED_DOMAINS
    )


async def search_company_website(company_name: str) -> list[dict]:
    """Search Google Custom Search first, then fall back to Tavily."""
    errors = []

    # Primary provider: Google Custom Search JSON API.
    try:
        api_key = os.getenv("GOOGLE_API_KEY")
        search_engine_id = os.getenv("GOOGLE_CSE_ID")

        if not api_key:
            raise ValueError("GOOGLE_API_KEY is missing.")
        if not search_engine_id:
            raise ValueError("GOOGLE_CSE_ID is missing.")

        params = {
            "key": api_key,
            "cx": search_engine_id,
            "q": f'"{company_name}" official company website',
            "num": 10,
        }

        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.get(
                "https://www.googleapis.com/customsearch/v1",
                params=params,
            )
            response.raise_for_status()
            data = response.json()

        candidates = []
        seen = set()

        for item in data.get("items", []):
            url = item.get("link")
            if not url or is_excluded_domain(url):
                continue

            hostname = urlparse(url).hostname
            if not hostname:
                continue

            hostname = hostname.lower().removeprefix("www.")
            if hostname in seen:
                continue
            seen.add(hostname)

            candidates.append({
                "url": f"https://{hostname}",
                "title": item.get("title", ""),
                "content": item.get("snippet", ""),
                "search_score": 0.9,
                "discovery_method": "google_custom_search",
            })

        if candidates:
            return candidates

        errors.append("Google Custom Search: no usable results.")

    except Exception as exc:
        errors.append(f"Google Custom Search: {exc}")

    # Secondary provider: Tavily.
    try:
        api_key = os.getenv("TAVILY_API_KEY")
        if not api_key:
            raise ValueError("TAVILY_API_KEY is missing.")

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "query": f'"{company_name}" official company website',
            "search_depth": "advanced",
            "max_results": 8,
        }

        async with httpx.AsyncClient(timeout=20) as client:
            response = await client.post(
                TAVILY_SEARCH_URL,
                headers=headers,
                json=payload,
            )
            response.raise_for_status()
            data = response.json()

        candidates = []
        seen = set()

        for item in data.get("results", []):
            url = item.get("url")
            if not url or is_excluded_domain(url):
                continue

            hostname = urlparse(url).hostname
            if not hostname:
                continue

            hostname = hostname.lower().removeprefix("www.")
            if hostname in seen:
                continue
            seen.add(hostname)

            candidates.append({
                "url": f"https://{hostname}",
                "title": item.get("title", ""),
                "content": item.get("content", ""),
                "search_score": item.get("score", 0.8),
                "discovery_method": "tavily_search",
            })

        if candidates:
            return candidates

        errors.append("Tavily: no usable results.")

    except Exception as exc:
        errors.append(f"Tavily: {exc}")

    raise RuntimeError("Company website search failed. " + " | ".join(errors))

async def inspect_company_website(
    company_name: str,
    candidate: dict,
) -> dict | None:
    website = candidate["url"]

    try:
        async with httpx.AsyncClient(
            timeout=20,
            follow_redirects=True,
            headers={"User-Agent": "Mozilla/5.0"},
        ) as client:
            response = await client.get(website)
            response.raise_for_status()

            if "text/html" not in response.headers.get(
                "content-type", ""
            ):
                return None

            from bs4 import BeautifulSoup
            soup = BeautifulSoup(response.text, "html.parser")

    except httpx.HTTPError:
        return None

    title = (
        soup.title.get_text(" ", strip=True)
        if soup.title else ""
    )

    hostname = urlparse(str(response.url)).hostname or ""

    company_normalized = company_name.lower()

    title_score = fuzz.token_set_ratio(
        company_normalized, title.lower()
    )

    domain_score = fuzz.token_set_ratio(
        company_normalized,
        hostname.split(".")[0].replace("-", " ").lower(),
    )

    score = max(title_score, domain_score)

    return {
        "company_name": company_name,
        "website": str(response.url).rstrip("/"),
        "page_title": title,
        "match_score": score,
        "search_score": candidate["search_score"],
        "verified": score >= 70,
    }



async def get_linkedin_company_website(
    company_linkedin_url: str,
) -> str | None:
    """Extract an explicitly labelled external website from a public LinkedIn company page."""
    try:
        async with BrowserManager() as browser:
            html = await browser.fetch_page(company_linkedin_url)

        from bs4 import BeautifulSoup
        soup = BeautifulSoup(html, "html.parser")

        for link in soup.find_all("a", href=True):
            href = link.get("href", "").strip()
            text = link.get_text(" ", strip=True).lower()
            tracking = link.get("data-tracking-control-name", "").lower()
            aria_label = link.get("aria-label", "").lower()

            # Avoid treating unrelated external links as the company website.
            if not (
                "website" in text
                or "website" in tracking
                or "website" in aria_label
            ):
                continue

            parsed = urlparse(href)

            # LinkedIn sometimes wraps external links in a redirect URL.
            if parsed.hostname and "linkedin.com" in parsed.hostname.lower():
                redirected_url = parse_qs(parsed.query).get("url", [])
                if redirected_url:
                    href = redirected_url[0]
                    parsed = urlparse(href)

            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                continue

            if is_excluded_domain(href):
                continue

            return href

    except Exception:
        # LinkedIn may block automated access; discovery must continue.
        return None

    return None

async def discover_company_website(
    company_name: str,
    linkedin_website: str | None = None,
    company_linkedin_url: str | None = None,
) -> dict:
    if not company_name or not company_name.strip():
        raise ValueError("Company name is required.")

    company_name = company_name.strip()

    # Try the public LinkedIn company profile before external search.
    if company_linkedin_url:
        profile_website = await get_linkedin_company_website(
            company_linkedin_url
        )

        if profile_website:
            try:
                profile_result = await inspect_company_website(
                    company_name,
                    {
                        "url": profile_website,
                        "title": "",
                        "content": "",
                        "search_score": 1.0,
                    },
                )

                if profile_result and profile_result["verified"]:
                    return {
                        "success": True,
                        "company_name": company_name,
                        "company_website": profile_result["website"],
                        "verified": True,
                        "match_score": profile_result["match_score"],
                        "discovery_method": "linkedin_company_profile",
                        "candidates": [profile_result],
                    }
            except Exception:
                pass

    # First verify the website already supplied by LinkedIn or the caller.
    if linkedin_website:
        supplied_url = linkedin_website.strip()

        if supplied_url and not supplied_url.startswith(("http://", "https://")):
            supplied_url = "https://" + supplied_url

        if supplied_url and not is_excluded_domain(supplied_url):
            supplied_candidate = {
                "url": supplied_url,
                "title": "",
                "content": "",
                "search_score": 1.0,
            }

            supplied_result = await inspect_company_website(
                company_name,
                supplied_candidate,
            )

            if supplied_result and supplied_result["verified"]:
                return {
                    "success": True,
                    "company_name": company_name,
                    "company_website": supplied_result["website"],
                    "verified": True,
                    "match_score": supplied_result["match_score"],
                    "discovery_method": "supplied_company_website",
                    "candidates": [supplied_result],
                }

    # Search is optional. A provider outage must not crash the pipeline.
    try:
        candidates = await search_company_website(company_name)
    except (httpx.HTTPError, ValueError) as exc:
        return {
            "success": False,
            "company_name": company_name,
            "company_website": None,
            "verified": False,
            "message": f"Website search unavailable: {exc}",
            "candidates": [],
        }

    inspected = []

    for candidate in candidates:
        result = await inspect_company_website(
            company_name.strip(), candidate
        )

        if result:
            inspected.append(result)

    inspected.sort(
        key=lambda item: (
            item["verified"],
            item["match_score"],
            item["search_score"],
        ),
        reverse=True,
    )

    if not inspected:
        return {
            "success": False,
            "company_name": company_name,
            "company_website": None,
            "verified": False,
            "message": "No accessible company websites found.",
        }

    best = inspected[0]

    return {
        "success": best["verified"],
        "company_name": company_name,
        "company_website": (
            best["website"] if best["verified"] else None
        ),
        "verified": best["verified"],
        "match_score": best["match_score"],
        "candidates": inspected,
    }
