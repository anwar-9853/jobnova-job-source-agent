import asyncio
import csv
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from app.services.job_source_pipeline import process_linkedin_job

URL_FILE = PROJECT_ROOT / "evaluation" / "test_urls.csv"
RESULT_FILE = PROJECT_ROOT / "evaluation" / "results.csv"

FIELDS = [
    "linkedin_url",
    "linkedin_extraction_success",
    "linkedin_extraction_status",
    "company_name",
    "company_website",
    "company_website_found",
    "careers_url",
    "careers_page_found",
    "jobs_page_url",
    "jobs_page_verified",
    "jobs_page_verification_method",
    "ats_provider",
    "listing_extraction_status",
    "total_jobs",
    "failed_stage",
    "error",
    "processing_time_seconds",
]


def percentage(successes, total):
    return round(successes / total * 100, 2) if total else 0.0


async def main():
    with URL_FILE.open("r", encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        if not reader.fieldnames or "linkedin_url" not in reader.fieldnames:
            raise ValueError("CSV must contain a linkedin_url column.")

        urls = [
            (row.get("linkedin_url") or "").strip()
            for row in reader
            if (row.get("linkedin_url") or "").strip()
        ]

    if not urls:
        print("No test URLs found.")
        print(f"Add LinkedIn job URLs to: {URL_FILE}")
        return

    results = []

    for index, url in enumerate(urls, start=1):
        print(f"\n[{index}/{len(urls)}] Testing: {url}")

        try:
            # No original_job_data: tests genuine LinkedIn extraction.
            data = await process_linkedin_job(url)

            linkedin_ok = bool(
                data.get("company_name")
                and data.get("job_title")
                and data.get("failed_stage") != "linkedin_extraction"
            )

            row = {
                "linkedin_url": url,
                "linkedin_extraction_success": linkedin_ok,
                "linkedin_extraction_status": (
                    data.get("linkedin_extraction_status")
                    or ("extracted" if linkedin_ok else "failed")
                ),
                "company_name": data.get("company_name"),
                "company_website": data.get("company_website"),
                "company_website_found": bool(data.get("company_website")),
                "careers_url": data.get("careers_url"),
                "careers_page_found": bool(data.get("careers_url")),
                "jobs_page_url": data.get("jobs_page_url"),
                "jobs_page_verified": bool(
                    data.get("jobs_page_url")
                    and data.get("jobs_page_verified")
                ),
                "jobs_page_verification_method": data.get(
                    "jobs_page_verification_method"
                ),
                "ats_provider": data.get("ats_provider"),
                "listing_extraction_status": data.get(
                    "listing_extraction_status"
                ),
                "total_jobs": data.get("total_jobs", 0),
                "failed_stage": data.get("failed_stage"),
                "error": data.get("error"),
                "processing_time_seconds": data.get(
                    "processing_time_seconds"
                ),
            }

        except Exception as exc:
            row = {
                "linkedin_url": url,
                "linkedin_extraction_success": False,
                "linkedin_extraction_status": "evaluation_exception",
                "error": f"{type(exc).__name__}: {exc}",
            }

        results.append(row)

        print(
            f"LinkedIn: {row.get('linkedin_extraction_success')} | "
            f"Company website: {row.get('company_website_found')} | "
            f"Careers: {row.get('careers_page_found')} | "
            f"Verified jobs board: {row.get('jobs_page_verified')}"
        )

    with RESULT_FILE.open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(results)

    total = len(results)

    metrics = [
        ("LinkedIn extraction", "linkedin_extraction_success"),
        ("Company website discovery", "company_website_found"),
        ("Careers page discovery", "careers_page_found"),
        ("Verified jobs-board discovery", "jobs_page_verified"),
    ]

    print("\n========== JOBNOVA EVALUATION ==========")
    print(f"URLs tested: {total}")

    for label, field in metrics:
        passed = sum(bool(row.get(field)) for row in results)
        print(
            f"{label}: {passed}/{total} "
            f"({percentage(passed, total)}%)"
        )

    listing_success = sum(
        row.get("listing_extraction_status") == "success"
        for row in results
    )
    print(
        f"Job listing extraction: {listing_success}/{total} "
        f"({percentage(listing_success, total)}%)"
    )

    print(f"\nDetailed results saved to: {RESULT_FILE}")
    print("========================================")


if __name__ == "__main__":
    asyncio.run(main())
