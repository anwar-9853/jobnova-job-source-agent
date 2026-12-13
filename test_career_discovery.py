
import asyncio
import json

from app.services.career_discovery import discover_career_page


async def main():
    company_name = input("Enter company name: ").strip()
    company_website = input("Enter company website: ").strip()

    try:
        result = await discover_career_page(
            company_name,
            company_website,
        )

        print("\nCareer Discovery Result:")
        print(json.dumps(result, indent=4, ensure_ascii=False))

    except Exception as exc:
        print(f"Discovery failed: {exc}")


if __name__ == "__main__":
    asyncio.run(main())
