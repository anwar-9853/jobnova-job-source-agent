
import asyncio
import json

from app.services.linkedin_extractor import extract_linkedin_job


async def main():
    url = input("Enter LinkedIn job URL: ").strip()

    try:
        result = await extract_linkedin_job(url)

        print("\nLinkedIn Extraction Result:")
        print(json.dumps(result, indent=4, ensure_ascii=False))

    except Exception as exc:
        print(f"\nExtraction failed: {exc}")


if __name__ == "__main__":
    asyncio.run(main())
