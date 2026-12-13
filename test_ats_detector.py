
import asyncio
import json

from app.services.ats_detector import detect_ats


async def main():
    page_url = input(
        "Enter company careers/jobs page URL: "
    ).strip()

    try:
        result = await detect_ats(page_url)

        print("\nATS Detection Result:")
        print(
            json.dumps(
                result,
                indent=4,
                ensure_ascii=False,
            )
        )

    except Exception as exc:
        print(f"Detection failed: {exc}")


if __name__ == "__main__":
    asyncio.run(main())
