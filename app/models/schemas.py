
from pydantic import BaseModel, HttpUrl, Field, field_validator


class JobSourceRequest(BaseModel):
    linkedin_url: HttpUrl
    original_job_data: dict | None = None

    @field_validator("linkedin_url")
    @classmethod
    def validate_linkedin_url(cls, value):
        if value.host not in {
            "linkedin.com",
            "www.linkedin.com",
        }:
            raise ValueError(
                "Only LinkedIn URLs are supported."
            )

        if "/jobs/view/" not in value.path:
            raise ValueError(
                "Expected a LinkedIn job listing URL."
            )

        return value


class JobSourceResponse(BaseModel):
    success: bool
    linkedin_url: str

    job_title: str | None = None

    company_name: str | None = None
    company_linkedin_url: str | None = None
    company_website: str | None = None
    linkedin_extraction_status: str | None = None
    linkedin_extraction_source: str | None = None

    careers_url: str | None = None
    jobs_page_url: str | None = None
    jobs_page_verified: bool = False
    jobs_page_verification_method: str | None = None

    ats_detected: bool | None = None
    ats_provider: str | None = None
    ats_confidence: str | None = None
    ats_status: str | None = None

    # Original LinkedIn job information
    original_job: dict | None = None

    # Comparison between original job and discovered listings
    original_job_match: dict | None = None

    total_jobs: int = 0
    jobs: list[dict] = Field(default_factory=list)

    listing_discovery_method: str | None = None
    listing_extraction_status: str | None = None
    listing_extraction_error: str | None = None

    detail_extraction_summary: dict[str, int] = Field(
        default_factory=dict
    )

    processing_time_seconds: float | None = None

    failed_stage: str | None = None
    error: str | None = None
    message: str | None = None
