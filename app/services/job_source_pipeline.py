

import logging
import time
import traceback
from app.browser.browser_manager import LinkedInAccessError
from app.services.original_job_matcher import match_original_job
from app.services.linkedin_extractor import extract_linkedin_job
from app.services.company_discovery import discover_company_website
from app.services.career_discovery import discover_career_page
from app.services.ats_detector import detect_ats
from app.services.job_listing_extractor import extract_job_listings
from app.services.employer_discovery import discover_employer


logger = logging.getLogger(__name__)

# Initially limit external employer searches to control cost and latency.
MAX_EMPLOYER_DISCOVERY_JOBS = 5


async def process_linkedin_job(
    linkedin_url: str,
    original_job_data: dict | None = None,
) -> dict:
    
    """
    Run the complete Jobnova job-source pipeline.

    LinkedIn URL
        -> LinkedIn extraction
        -> Official company website discovery
        -> Career page discovery
        -> ATS detection
        -> Job listing extraction
        -> External employer discovery
    """

    start_time = time.perf_counter()

    result ={
        "success": False,
        "linkedin_url": linkedin_url,
        "job_title": None,
        "company_name": None,
        "company_linkedin_url": None,
        "company_website": None,
        "careers_url": None,
        "jobs_page_url": None,
        "jobs_page_verified": False,
        "jobs_page_verification_method": None,
        "ats_detected": None,
        "ats_provider": None,
        "ats_status": None,
        "ats_confidence": None,
        "original_job": None,
        "original_job_match": None,
        "total_jobs": 0,
        "jobs": [],
        "listing_discovery_method": None,
        "detail_extraction_summary": {},
        "employer_discovery_summary": {
            "enabled": True,
            "max_jobs_per_run": MAX_EMPLOYER_DISCOVERY_JOBS,
            "attempted": 0,
            "identified": 0,
            "not_identified": 0,
            "failed": 0,
            "skipped": 0,
        },

    "processing_time_seconds": None,
    "failed_stage": None,
    "error": None,
    "message": None,
}

    def finish():
        result["processing_time_seconds"] = round(
            time.perf_counter() - start_time,
            2,
        )
        return result

    def record_error(stage: str, exc: Exception):
        logger.exception(
            "Jobnova pipeline failed at stage: %s",
            stage,
        )

        result["failed_stage"] = stage
        result["error"] = (
            f"{type(exc).__name__}: {exc!r}"
        )
        result["debug_traceback"] = traceback.format_exc()

    # STAGE 1: LinkedIn extraction with supplied-data fallback
    # --------------------------------------------------

    linkedin_access_blocked = False

    try:
        linkedin_data = await extract_linkedin_job(linkedin_url)

        print("\n========== JOBNOVA DEBUG ==========")
        print("LinkedIn URL:", linkedin_url)
        print("Extractor result:", repr(linkedin_data))
        print("===================================\n")

    except LinkedInAccessError as exc:
        linkedin_access_blocked = True

        if not original_job_data:
            record_error("linkedin_extraction", exc)
            result["linkedin_extraction_status"] = (
                f"blocked_http_{exc.status_code}"
            )
            result["message"] = (
                "LinkedIn access failed. "
                "Supply the original job details to continue."
            )
            return finish()

        linkedin_data = {
            **original_job_data,
            "linkedin_url": linkedin_url,
        }

        result["linkedin_extraction_status"] = (
            f"blocked_http_{exc.status_code}"
        )
        result["linkedin_extraction_source"] = "supplied_job_data"

    except Exception as exc:
        record_error("linkedin_extraction", exc)
        result["message"] = "LinkedIn extraction failed."
        return finish()

    result["job_title"] = linkedin_data.get("job_title")
    result["company_name"] = linkedin_data.get("company_name")

    result["original_job"] = {
        "linkedin_url": linkedin_url,
        "job_title": linkedin_data.get("job_title"),
        "company_name": linkedin_data.get("company_name"),
        "location": linkedin_data.get("location"),
        "description": linkedin_data.get("description"),
    }

    result["company_linkedin_url"] = (
        linkedin_data.get("company_linkedin_url")
    )

    result["company_website"] = (
        linkedin_data.get("company_website")
    )

    if not result["company_name"] or not result["job_title"]:
        result["failed_stage"] = "linkedin_extraction"
        result["error"] = (
            "A verified company name and job title are required."
        )
        result["message"] = (
            "Insufficient original job information to continue."
        )
        return finish()

    # --------------------------------------------------
    # STAGE 2: Official company website discovery
    # --------------------------------------------------

    try:
        company_data = await discover_company_website(
            result["company_name"],
            linkedin_website=result["company_website"],
            company_linkedin_url=result["company_linkedin_url"],
        )

    except Exception as exc:
        record_error("company_discovery", exc)
        result["message"] = "Company website discovery failed."
        return finish()

    if not company_data.get("success"):
        result["failed_stage"] = "company_discovery"
        result["error"] = company_data.get(
            "message",
            "No verified official company website was found.",
        )
        result["message"] = (
            "Could not verify the company's official website."
        )
        return finish()

    result["company_website"] = (
        company_data.get("company_website")
    )

    if not result["company_website"]:
        result["failed_stage"] = "company_discovery"
        result["error"] = (
            "Company discovery returned no verified website."
        )
        result["message"] = (
            "The official company website is unavailable."
        )
        return finish()

    # --------------------------------------------------
    # STAGE 3: Career page discovery
    # --------------------------------------------------

    try:
        career_data = await discover_career_page(
            result["company_name"],
            result["company_website"],
        )

    except Exception as exc:
        record_error("career_discovery", exc)
        result["message"] = (
            "Career page discovery failed."
        )
        return finish()

    result["careers_url"] = career_data.get("careers_url")
    result["jobs_page_url"] = career_data.get("jobs_page_url")
    result["jobs_page_verified"] = career_data.get(
        "jobs_page_verified", False
    )
    result["jobs_page_verification_method"] = career_data.get(
        "jobs_page_verification_method"
    )

    # A careers landing page is not automatically a verified job board.
    jobs_page_url = result["jobs_page_url"]

    # Preserve ATS evidence discovered from official company pages.
    result["ats_provider"] = career_data.get("ats_provider")
    result["ats_detected"] = bool(result["ats_provider"])
    result["ats_status"] = (
        "verified_from_official_company_source"
        if career_data.get("ats_board_verified")
        else "pending_detection"
    )
    if not jobs_page_url:
        result["failed_stage"] = "career_discovery"
        result["error"] = career_data.get(
            "message",
            "No career or jobs page was identified.",
        )
        result["message"] = (
            "Could not find a page from which to extract job listings."
        )
        return finish()

    # --------------------------------------------------
    # STAGE 4: ATS detection
    # --------------------------------------------------

    # --------------------------------------------------
    # STAGE 4: ATS detection
    # --------------------------------------------------

    try:
        ats_data = await detect_ats(jobs_page_url)

        # Do not overwrite stronger evidence from official API discovery
        # with an inconclusive ATS page inspection.
        if ats_data.get("ats_detected"):
            result["ats_detected"] = True
            result["ats_provider"] = (
                ats_data.get("ats_provider")
                or result.get("ats_provider")
            )
            result["ats_confidence"] = ats_data.get("confidence")
            result["ats_status"] = ats_data.get(
                "ats_status",
                "detected",
            )
        elif not result.get("ats_provider"):
            result["ats_detected"] = False
            result["ats_confidence"] = ats_data.get(
                "confidence",
                "unknown",
            )
            result["ats_status"] = ats_data.get(
                "ats_status",
                "detection_unavailable",
            )

    except Exception:
        logger.exception("ATS detection failed")

        if not result.get("ats_provider"):
            result["ats_detected"] = False
            result["ats_confidence"] = "unknown"
            result["ats_status"] = "detection_unavailable"



    # --------------------------------------------------
    # STAGE 5: Job listing extraction
    # --------------------------------------------------

    result["listing_extraction_status"] = "not_started"
    result["listing_extraction_error"] = None

    try:
        listing_data = await extract_job_listings(
            page_url=jobs_page_url,
            company_name=result["company_name"],
            ats_provider=result["ats_provider"],
            max_jobs=1000,
            enrich_details=True,
        )

        result["total_jobs"] = listing_data.get("total_jobs", 0)
        result["jobs"] = listing_data.get("jobs", [])

        result["listing_discovery_method"] = (
            listing_data.get("listing_discovery_method")
            or listing_data.get("extraction_method")
        )

        result["detail_extraction_summary"] = (
            listing_data.get("detail_extraction_summary", {})
        )

        if not listing_data.get("success"):
            result["listing_extraction_status"] = "failed"
            result["listing_extraction_error"] = listing_data.get(
                "message",
                "Job listings could not be extracted.",
            )
        elif result["total_jobs"] == 0:
            result["listing_extraction_status"] = "no_jobs_found"
        else:
            result["listing_extraction_status"] = "success"

    except Exception as exc:
        logger.exception("Job listing extraction failed")
        result["listing_extraction_status"] = "failed"
        result["listing_extraction_error"] = str(exc)

    # Job-board discovery remains successful even if vacancy extraction fails.
    # The verified board URL is the primary Part 2 deliverable.

    # --------------------------------------------------
    # STAGE 6: Original LinkedIn job matching
    # --------------------------------------------------

    result["original_job"] = {
        "linkedin_url": linkedin_url,
        "job_title": linkedin_data.get("job_title"),
        "company_name": linkedin_data.get("company_name"),
        "location": linkedin_data.get("location"),
        "description": linkedin_data.get("description"),
    }

    try:
        result["original_job_match"] = match_original_job(
            original_job=result["original_job"],
            discovered_jobs=result["jobs"],
        )

        logger.info(
            "Original job matching completed: %s",
            result["original_job_match"].get("status"),
        )

    except Exception:
        logger.exception("Original job matching failed")

        result["original_job_match"] = {
            "status": "inconclusive",
            "matched": False,
            "candidate": None,
            "confidence_score": None,
            "message": "Original job matching could not be completed.",
            "comparisons": [],
        }
        # --------------------------------------------------
    # # STAGE 7: External employer discovery
    # --------------------------------------------------

    # --------------------------------------------------
    #STAGE 7: External employer discovery.
    # --------------------------------------------------

    employer_summary = result["employer_discovery_summary"]

    eligible_jobs = []

    for job in result["jobs"]:
        status = job.get("employer_identification_status")

        if status in ("identified_from_listing", "identified_externally"):
            employer_summary["skipped"] += 1
            continue

        if status in ("undisclosed", "unknown", None):
            eligible_jobs.append(job)
        else:
            employer_summary["skipped"] += 1

    jobs_to_process = eligible_jobs[
        :MAX_EMPLOYER_DISCOVERY_JOBS
    ]

    employer_summary["skipped"] += max(
        0,
        len(eligible_jobs) - len(jobs_to_process),
    )

    for job in jobs_to_process:
        employer_summary["attempted"] += 1

        try:
            discovery_data = await discover_employer(
                job=job,
                source_company=job.get("source_company")
                or result["company_name"],
            )

            if discovery_data.get("identified"):
                verified_employer = discovery_data.get(
                    "hiring_company"
                )

                if verified_employer:
                    job["hiring_company"] = verified_employer
                    job["discovered_hiring_company"] = (
                        verified_employer
                    )

                    # Maintain backward compatibility.
                    job["company_name"] = verified_employer

                    job["employer_identification_status"] = (
                        "identified_externally"
                    )
                    job["employer_extraction_method"] = (
                        discovery_data.get("method")
                    )
                    job["employer_evidence_url"] = (
                        discovery_data.get("evidence_url")
                    )
                    job["employer_confidence_score"] = (
                        discovery_data.get("confidence_score")
                    )

                    employer_summary["identified"] += 1
                    continue

            # No verified employer was found.
            # Preserve the original identification status.
            if not job.get("employer_identification_status"):
                job["employer_identification_status"] = (
                    discovery_data.get("status") or "unknown"
                )

            job["employer_discovery_method"] = (
                discovery_data.get("method")
            )
            job["employer_discovery_message"] = (
                discovery_data.get("message")
            )

            employer_summary["not_identified"] += 1

        except Exception:
            logger.exception(
                "Employer discovery failed for job: %s",
                job.get("job_title"),
            )

            employer_summary["failed"] += 1

            # Employer discovery is optional.
            # Do not fail the main job-source pipeline.
            job["employer_discovery_error"] = (
                "External employer discovery failed."
            )

    # --------------------------------------------------
    # PIPELINE COMPLETED
    # --------------------------------------------------

    result["success"] = True
    result["message"] = (
        "Job source pipeline completed successfully."
    )

    return finish()

