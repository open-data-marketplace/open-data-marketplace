"""Draft remediation tasks without disclosing issue narratives or person names."""

from datetime import date, timedelta

from fastapi import HTTPException
from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    APITimeoutError,
    RateLimitError,
)
from pydantic import ValidationError
from sqlalchemy.orm import Session

from app.agent.admission import synchronous_generation
from app.agent.providers import IncompleteGenerationError, generation_provider
from app.agent.settings import agent_settings
from app.data_issues import service
from app.data_issues.authorization import DataIssuePermission
from app.data_issues.schemas import (
    RemediationActionDraft,
    RemediationOwnerOption,
    RemediationSuggestionContext,
    RemediationSuggestions,
    RemediationSuggestionsDraft,
    Versioned,
)
from app.users.model import User

INSTRUCTIONS = (
    "Suggest between 2 and 4 distinct remediation actions for a Data Issue. "
    "The input contains controlled classifications, today's UTC date and eligible "
    "assignee IDs with roles, not person names, records or issue details. "
    "Tailor the tasks to the category, relevant quality dimension or non-quality subtype, "
    "and affected entity type. Cover investigation, an appropriate correction, and "
    "validation or prevention where useful. Use concise, actionable plain text, "
    "with each title at most 255 characters. For each task choose assigned_to_id only "
    "from assignee_options, using the role most relevant to the work. Return null if "
    "no offered owner is suitable; never invent an ID. Prefer stewards for investigation "
    "and validation, lead stewards for coordination, and domain owners for governance "
    "decisions. These roles do not imply undocumented technical implementation skills. "
    "Provide estimated_working_days as an integer from 1 to 365 for the elapsed working "
    "days from today until that task could be completed. Count Monday through Friday "
    "only; exclude weekends but do not assume public holidays or actual availability. "
    "Allow more time for correction than a simple review where appropriate; estimate "
    "each task from today rather than adding durations across tasks. The server computes "
    "target dates. These are uncertain planning suggestions for human review, "
    "not an executed plan. Do not invent a root cause, failed check, specific field, "
    "record, system, business domain, person, team, committed deadline or successful outcome. "
    "Do not request credentials or sensitive records and do not propose destructive "
    "changes without review. Return only the requested structured actions."
)


def working_day_target(today: date, days: int) -> date:
    # Planning estimates advance beyond today over weekdays, without inventing a holiday calendar.
    target = today
    remaining = days
    while remaining:
        target += timedelta(days=1)
        if target.weekday() < 5:
            remaining -= 1
    return target


def suggest_remediation(
    db: Session, actor: User, issue_id: int, data: Versioned
) -> RemediationSuggestionsDraft:
    # Use the same visibility, planning authority and reviewed-version checks as plan completion.
    issue = service.checked_issue(db, actor, issue_id)
    service.require(db, actor, issue, DataIssuePermission.MANAGE)
    service.check_version(issue, data.expected_version)
    if issue.status not in {"TRIAGE", "PLANNED"}:
        raise HTTPException(409, "Action suggestions require Triage or Planned status")
    primary = next((row for row in issue.subjects if row.role == "PRIMARY"), None)
    today = service.now_utc().date()
    candidates = service.assignment_candidates(db, actor, issue.data_domain_id, None)
    candidates = sorted(candidates, key=lambda row: (row.id, row.role))[:20]
    try:
        # Never serialize the issue: even configurable domain and team names stay local.
        context = RemediationSuggestionContext.model_validate(
            {
                "category": issue.category,
                "quality_dimension": issue.quality_dimension
                if issue.category == "QUALITY"
                else None,
                "non_quality_issue_type": issue.non_quality_issue_type
                if issue.category != "QUALITY"
                else None,
                "subject_type": service._subject_pair(primary)[0] if primary else None,
                "today": today,
                "assignee_options": [
                    RemediationOwnerOption.model_validate(
                        {"id": row.id, "role": row.role}
                    )
                    for row in candidates
                ],
            }
        )
    except ValidationError:
        raise HTTPException(
            422,
            "Review the issue classification and owner roles before generating actions.",
        ) from None
    settings = agent_settings()
    if not settings.ready or settings.api_key is None:
        raise HTTPException(503, "AI action suggestions are unavailable.")
    try:
        with synchronous_generation(actor.id, settings):
            suggestions = generation_provider(
                settings
            ).generate_structured_with_timeout(
                timeout_seconds=settings.timeout_seconds,
                instructions=INSTRUCTIONS,
                input=context.model_dump_json(),
                text_format=RemediationSuggestions,
                max_output_tokens=2048,
            )
        suggestions = RemediationSuggestions.model_validate(suggestions.model_dump())
        eligible = {row.id: row for row in candidates}
        if any(
            action.assigned_to_id is not None and action.assigned_to_id not in eligible
            for action in suggestions.actions
        ):
            raise HTTPException(
                502, "AI returned an ineligible action owner. Please try again."
            )
        # Names stay on Marketplace: only validated IDs are resolved into local display labels.
        return RemediationSuggestionsDraft(
            actions=[
                RemediationActionDraft(
                    **action.model_dump(),
                    assigned_to_name=eligible[action.assigned_to_id].name
                    if action.assigned_to_id is not None
                    else None,
                    target_date=working_day_target(
                        today, action.estimated_working_days
                    ),
                )
                for action in suggestions.actions
            ]
        )
    except (APITimeoutError, TimeoutError):
        raise HTTPException(
            504, "Action generation timed out. Please try again."
        ) from None
    except RateLimitError:
        raise HTTPException(
            503, "Action generation is busy. Please try again later."
        ) from None
    except APIConnectionError:
        raise HTTPException(
            502, "Could not connect to the AI service. Please try again."
        ) from None
    except APIStatusError as exc:
        if exc.status_code in {401, 403}:
            detail = "The AI service denied access. Please contact an administrator."
        elif exc.status_code >= 500:
            detail = (
                "The AI service encountered a server error. Please try again later."
            )
        else:
            detail = "The AI service rejected the request. Please try again or contact an administrator."
        raise HTTPException(502, detail) from None
    except APIError:
        raise HTTPException(
            502, "The AI service could not process the request. Please try again."
        ) from None
    except (IncompleteGenerationError, ValueError):
        raise HTTPException(
            502, "AI did not return 2-4 valid, distinct actions. Please try again."
        ) from None
