"""Map a ranked opening onto the posting shape jev-job-router already reads.

`job_gate.normalize_job` accepts id, url / applicationUrl, title / jobTitle,
company (string or {name}), location, description / jobDescription,
yearsOfExperienceMin, seniorityLevel, and workplaceType. Extra keys are
ignored. A list, a `jobs` array, or a `postings` array all load.

The description is the post text only. Short posts often come back UNSURE
from the gate (`thin_desc`); that is the gate doing its job on a lead that
is not a full requisition.
"""

from __future__ import annotations

from x_job_radar.models import RankedJob, ScanReport

_SENIORITY = {
    "intern": "intern",
    "junior": "junior",
    "mid": "mid",
    "senior": "senior",
    "staff": "staff",
    "principal": "principal",
    "lead": "lead",
    "manager": "manager",
    "director": "director",
    "unknown": None,
}


def to_jev_posting(job: RankedJob) -> dict[str, object]:
    title = job.role_title or "Role not stated"
    company = job.company or (f"@{job.author_handle}" if job.author_handle else "Unknown")
    years = job.required_years
    years_min = int(years) if years is not None and years == int(years) else years
    workplace = None
    if job.remote is True:
        workplace = "remote"
    elif job.remote is False:
        workplace = "onsite"
    return {
        "id": f"x-{job.post_id}",
        "url": job.apply_link or job.post_url,
        "applicationUrl": job.apply_link,
        "title": title,
        "company": company,
        "location": job.location or "",
        "locations": [job.location] if job.location else [],
        "description": job.text,
        "yearsOfExperienceMin": years_min,
        "yearsOfExperienceMax": None,
        "seniorityLevel": _SENIORITY.get(job.seniority),
        "workplaceType": workplace,
        "employmentType": None,
        "jobType": None,
        "source": "x",
        "postUrl": job.post_url,
        "contactHandle": job.contact_handle,
        "visaSponsorship": job.visa_sponsorship,
        "fitScore": job.fit_score,
        "authorHandle": job.author_handle,
    }


def jev_document(report: ScanReport) -> dict[str, object]:
    return {
        "source": "x-job-radar",
        "generated_at": report.generated_at.isoformat(),
        "postings": [to_jev_posting(job) for job in report.jobs],
    }
