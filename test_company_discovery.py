
import asyncio
import json

from app.services.company_discovery import (
    discover_company_website,
)


async def main():
    company_name = input("Enter company name: ").strip()

    try:
        result = await discover_company_website(
            company_name
        )

        print("\nCompany Discovery Result:")
        print(
            json.dumps(
                result,
                indent=4,
                ensure_ascii=False,
            )
        )

    except Exception as exc:
        print(f"Discovery failed: {exc}")


if __name__ == "__main__":
    asyncio.run(main())
