
import re
from difflib import SequenceMatcher


def normalize_text(value):
    if not value:
        return ""

    value = str(value).lower()
    value = re.sub(r"[^a-z0-9\s]", " ", value)
    return " ".join(value.split())


def similarity(first, second):
    first = normalize_text(first)
    second = normalize_text(second)

    if not first or not second:
        return 0.0

    sequence_score = SequenceMatcher(
        None, first, second
    ).ratio()

    first_words = set(first.split())
    second_words = set(second.split())

    overlap_score = (
        len(first_words & second_words)
        / max(len(first_words), len(second_words))
    )

    return round(
        max(sequence_score, overlap_score) * 100,
        2,
    )


def compare_original_job(original_job, candidate):
    title_score = similarity(
        original_job.get("job_title"),
        candidate.get("job_title"),
    )

    original_description = original_job.get("description")
    candidate_description = candidate.get("description")

    description_available = (
        original_description
        and candidate_description
        and len(original_description.strip()) >= 80
        and len(candidate_description.strip()) >= 80
    )

    description_score = None

    if description_available:
        description_score = similarity(
            original_description,
            candidate_description,
        )

    original_location = original_job.get("location")
    candidate_location = candidate.get("location")

    location_score = None

    if original_location and candidate_location:
        location_score = similarity(
            original_location,
            candidate_location,
        )

    # A title mismatch is sufficient to reject a candidate.
    if title_score < 65:
        return {
            "score": title_score,
            "title_similarity": title_score,
            "description_similarity": description_score,
            "location_similarity": location_score,
            "eligible": False,
            "reason": "Job titles are substantially different.",
        }

    # Strong title similarity alone is not proof.
    if not description_available:
        return {
            "score": title_score,
            "title_similarity": title_score,
            "description_similarity": None,
            "location_similarity": location_score,
            "eligible": False,
            "reason": "Insufficient description data to verify the vacancy.",
        }

    # Reject incompatible locations when both are available.
    if location_score is not None and location_score < 40:
        return {
            "score": title_score,
            "title_similarity": title_score,
            "description_similarity": description_score,
            "location_similarity": location_score,
            "eligible": False,
            "reason": "The vacancy locations appear incompatible.",
        }

    weights = {
        "title": 0.55,
        "description": 0.35,
        "location": 0.10,
    }

    weighted_score = (
        title_score * weights["title"]
        + description_score * weights["description"]
    )

    total_weight = (
        weights["title"] + weights["description"]
    )

    if location_score is not None:
        weighted_score += (
            location_score * weights["location"]
        )
        total_weight += weights["location"]

    final_score = round(
        weighted_score / total_weight,
        2,
    )

    eligible = (
        title_score >= 85
        and description_score >= 45
        and final_score >= 75
    )

    return {
        "score": final_score,
        "title_similarity": title_score,
        "description_similarity": description_score,
        "location_similarity": location_score,
        "eligible": eligible,
        "reason": (
            "Strong title and description similarity."
            if eligible
            else "The available evidence is insufficient for a confirmed match."
        ),
    }


def match_original_job(original_job, discovered_jobs):
    """
    Compare the original LinkedIn vacancy against discovered
    company careers-page vacancies.

    Returns matched, not_matched, or inconclusive.
    """

    if not original_job.get("job_title"):
        return {
            "status": "inconclusive",
            "matched": False,
            "candidate": None,
            "confidence_score": None,
            "message": "The original job title is unavailable.",
            "comparisons": [],
        }

    if not discovered_jobs:
        return {
            "status": "inconclusive",
            "matched": False,
            "candidate": None,
            "confidence_score": None,
            "message": "No discovered vacancies were available for comparison.",
            "comparisons": [],
        }

    comparisons = []

    for index, candidate in enumerate(discovered_jobs):
        comparison = compare_original_job(
            original_job,
            candidate,
        )

        comparisons.append({
            "candidate_index": index,
            "job_title": candidate.get("job_title"),
            "application_url": candidate.get("application_url"),
            **comparison,
        })

    comparisons.sort(
        key=lambda item: item["score"],
        reverse=True,
    )

    best = comparisons[0]

    if best["eligible"]:
        candidate = discovered_jobs[best["candidate_index"]]

        return {
            "status": "matched",
            "matched": True,
            "candidate": {
                "job_title": candidate.get("job_title"),
                "application_url": candidate.get("application_url"),
            },
            "confidence_score": best["score"],
            "message": "A likely matching vacancy was found.",
            "comparisons": comparisons,
        }

    if all(
        item["title_similarity"] < 65
        for item in comparisons
    ):
        return {
            "status": "not_matched",
            "matched": False,
            "candidate": None,
            "confidence_score": best["score"],
            "message": "No discovered vacancy has a sufficiently similar job title.",
            "comparisons": comparisons,
        }

    return {
        "status": "inconclusive",
        "matched": False,
        "candidate": None,
        "confidence_score": best["score"],
        "message": "Potentially similar vacancies exist, but the available evidence cannot confirm a match.",
        "comparisons": comparisons,
    }
