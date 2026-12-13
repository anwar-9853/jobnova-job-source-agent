
import asyncio

from app.browser.browser_manager import BrowserManager


async def main():
    async with BrowserManager() as browser:
        html = await browser.fetch_page(
            "https://example.com"
        )

        print("Browser navigation successful")
        print("HTML length:", len(html))
        print("Contains Example Domain:", "Example Domain" in html)


if __name__ == "__main__":
    asyncio.run(main())
