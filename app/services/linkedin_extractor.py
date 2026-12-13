
import re

from bs4 import BeautifulSoup

from app.browser.browser_manager import BrowserManager


def clean_job_title(raw_title: str | None) -> str | None:
    if not raw_title:
        return None

    title = raw_title.strip()

    title = re.sub(
        r"\s*\|\s*LinkedIn Jobs.*$",
        "",
        title,
        flags=re.IGNORECASE,
    )

    title = re.split(
        r"\s+at\s+",
        title,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]

    return title.strip(" -|—") or None


async def extract_linkedin_job(linkedin_url: str) -> dict:

    async with BrowserManager() as browser:
        html = await browser.fetch_page(linkedin_url)

    soup = BeautifulSoup(html, "html.parser")

    # Temporary diagnostics
    print("\n========== LINKEDIN PAGE DIAGNOSTICS ==========")

    print(
        "Page title:",
        soup.title.get_text(strip=True) if soup.title else None,
    )

    print(
        "Page text:",
        soup.get_text(" ", strip=True)[:1500],
    )

    print("\nMETA TAGS:")

    for tag in soup.find_all("meta"):
        if (
            tag.get("property") in (
                "og:title",
                "og:description",
            )
            or tag.get("name") in (
                "title",
                "description",
            )
        ):
            print(tag)

    print("\nCOMPANY ELEMENTS:")

    for element in soup.select(
        'a[data-tracking-control-name="public_jobs_topcard-org-name"], '
        ".topcard__org-name-link"
    ):
        print(element)

    print("===============================================\n")

    def get_meta_content(*selectors):
        for selector in selectors:
            element = soup.select_one(selector)

            if element:
                content = element.get("content")

                if content:
                    return content.strip()

        return None

    raw_title = get_meta_content(
        'meta[property="og:title"]',
        'meta[name="title"]',
    )

    job_title = clean_job_title(raw_title)

    description = get_meta_content(
        'meta[property="og:description"]',
        'meta[name="description"]',
    )

    company_element = soup.select_one(
        'a[data-tracking-control-name="public_jobs_topcard-org-name"]'
    )

    if not company_element:
        company_element = soup.select_one(
            ".topcard__org-name-link"
        )

    company_name = (
        company_element.get_text(" ", strip=True)
        if company_element
        else None
    )

    company_linkedin_url = (
        company_element.get("href")
        if company_element
        else None
    )

    if not company_name and raw_title:
        match = re.search(
            r"\bat\s+(.+?)(?:\s*[|—–-]\s*|$)",
            raw_title,
            re.IGNORECASE,
        )

        if match:
            company_name = match.group(1).strip()

    location_element = soup.select_one(
        ".topcard__flavor--bullet"
    )

    location = (
        location_element.get_text(" ", strip=True)
        if location_element
        else None
    )

    return {
        "linkedin_url": linkedin_url,
        "job_title": job_title,
        "company_name": company_name,
        "company_linkedin_url": company_linkedin_url,
        "company_website": None,
        "location": location,
        "description": description,
    }
