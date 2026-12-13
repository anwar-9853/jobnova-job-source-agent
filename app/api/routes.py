
import httpx

from fastapi import APIRouter, HTTPException

from app.services.tavus_service import create_conversation
from app.services.job_source_pipeline import process_linkedin_job

from app.models.schemas import (
    JobSourceRequest,
    JobSourceResponse,
)


router = APIRouter()


@router.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "service": "Jobnova Job Source Agent",
        "version": "1.0.0",
    }


@router.post(
    "/api/v1/jobs/source",
    response_model=JobSourceResponse,
)
async def source_job(request: JobSourceRequest):
    result = await process_linkedin_job(
        str(request.linkedin_url),
        original_job_data=request.original_job_data,
    )

    return JobSourceResponse(**result)


@router.post("/api/v1/tavus/conversation")
async def start_tavus_conversation():
    try:
        result = await create_conversation()

        return {
            "success": True,
            "message": "Tavus conversation created",
            "conversation": result,
        }

    except ValueError as exc:
        raise HTTPException(
            status_code=500,
            detail=str(exc),
        )

    except httpx.HTTPStatusError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Tavus API error: {exc.response.text}",
        )

    except httpx.RequestError:
        raise HTTPException(
            status_code=502,
            detail="Could not connect to Tavus API",
        )
