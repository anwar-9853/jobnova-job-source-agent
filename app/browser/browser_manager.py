
from playwright.async_api import (
    async_playwright,
    Browser,
    BrowserContext,
    Page,
    TimeoutError as PlaywrightTimeoutError,
)


class LinkedInAccessError(Exception):
    def __init__(self, status_code, url):
        self.status_code = status_code
        self.url = url
        super().__init__(
            f"LinkedIn returned HTTP {status_code} for {url}"
        )


class BrowserManager:
    def __init__(self):
        self.playwright = None
        self.browser: Browser | None = None
        self.context: BrowserContext | None = None

    async def start(self):
        self.playwright = await async_playwright().start()

        self.browser = await self.playwright.chromium.launch(
            headless=True
        )

        self.context = await self.browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            )
        )

        return self

    async def fetch_page(self, url: str) -> str:
        if self.context is None:
            raise RuntimeError("BrowserManager has not been started.")

        page: Page = await self.context.new_page()

        try:
            response = await page.goto(
                url,
                wait_until="domcontentloaded",
                timeout=30000,
            )

            if response and response.status >= 400:
                if "linkedin.com" in page.url.lower():
                    raise LinkedInAccessError(
                        response.status,
                        page.url,
                    )

                raise RuntimeError(
                    f"Page returned HTTP {response.status}: {page.url}"
                )

            html = await page.content()

            if not html.strip():
                raise RuntimeError("The page returned empty HTML.")

            return html

        except PlaywrightTimeoutError as exc:
            raise RuntimeError(
                f"Navigation timed out: {url}"
            ) from exc

        finally:
            await page.close()

    async def close(self):
        if self.context:
            await self.context.close()

        if self.browser:
            await self.browser.close()

        if self.playwright:
            await self.playwright.stop()

    async def __aenter__(self):
        return await self.start()

    async def __aexit__(self, exc_type, exc_value, traceback):
        await self.close()
