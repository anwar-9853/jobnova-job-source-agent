
import os

import httpx
from dotenv import load_dotenv

load_dotenv()

api_key = os.getenv("TAVILY_API_KEY")

if not api_key:
    raise ValueError("TAVILY_API_KEY is missing.")

response = httpx.post(
    "https://api.tavily.com/search",
    headers={
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    },
    json={
        "query": "Digital Waffle official company website",
        "search_depth": "basic",
        "max_results": 5,
    },
    timeout=30,
)

print("HTTP Status:", response.status_code)

if response.is_success:
    data = response.json()

    print("\nTavily API connection successful!")

    for result in data.get("results", []):
        print("\nTitle:", result.get("title"))
        print("URL:", result.get("url"))
        print("Score:", result.get("score"))
else:
    print("API Error:", response.text)
