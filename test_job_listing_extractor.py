
import asyncio
import json

from app.services.job_listing_extractor import (
    extract_job_listings,
)


async def main():
    page_url = input(
        "Enter company jobs page URL: "
    ).strip()

    company_name = input(
        "Enter company name: "
    ).strip()

    ats_provider = input(
        "Enter ATS provider (or press Enter if unknown): "
    ).strip() or None

    try:
        result = await extract_job_listings(
            page_url=page_url,
            company_name=company_name or None,
            ats_provider=ats_provider,
            max_jobs=50,
            enrich_details=True,
        )

        print("\nJob Listing Extraction Result:")
        print(
            json.dumps(
                result,
                indent=4,
                ensure_ascii=False,
            )
        )

        print("\nSummary:")
        print("Success:", result["success"])
        print("Total jobs:", result["total_jobs"])
        print("Extraction method:", result.get("extraction_method"))

    except Exception as exc:
        print(f"\nExtraction failed: {exc}")


if __name__ == "__main__":
    asyncio.run(main())
