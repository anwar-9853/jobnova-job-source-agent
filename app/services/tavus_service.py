
import os

import httpx
from dotenv import load_dotenv

load_dotenv()

TAVUS_BASE_URL = "https://tavusapi.com/v2"


async def create_conversation():
    api_key = os.getenv("TAVUS_API_KEY")
    face_id = os.getenv("TAVUS_FACE_ID")
    pal_id = os.getenv("TAVUS_PAL_ID")

    test_mode = os.getenv(
        "TAVUS_TEST_MODE", "true"
    ).lower() == "true"

    print(f"DEBUG: Tavus test_mode = {test_mode}")

    if not all([api_key, face_id, pal_id]):
        raise ValueError(
            "Missing Tavus configuration in .env"
        )

    headers = {
        "x-api-key": api_key,
        "Content-Type": "application/json",
    }

    payload = {
        "face_id": face_id,
        "pal_id": pal_id,
        "conversation_name": "Jobnova Recruitment Assistant",
        "conversational_context": (
            "You are Andrea, Jobnova's AI recruitment assistant. "
            "Help candidates discover job opportunities and "
            "understand job requirements."
        ),
        "custom_greeting": (
            "Hello! I'm Andrea, your Jobnova recruitment assistant. "
            "How can I help you find your next opportunity?"
        ),
        "test_mode": test_mode,
    }

    async with httpx.AsyncClient(timeout=60) as client:
        response = await client.post(
            f"{TAVUS_BASE_URL}/conversations",
            headers=headers,
            json=payload,
        )

        response.raise_for_status()
        return response.json()

