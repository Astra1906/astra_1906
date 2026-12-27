from typing import Any, TypedDict
from uuid import UUID

from backend.schemas.intent import IntentResult


class TraceStep(TypedDict):
    node: str
    status: str
    detail: str


class AgentState(TypedDict, total=False):
    actor_id: UUID
    family_id: UUID
    user_text: str
    intent_result: IntentResult
    response_text: str
    pending_action: dict[str, Any] | None
    schedule_draft: dict[str, Any] | None
    commitment_draft: dict[str, Any] | None
    commitment_items: list[dict[str, Any]]
    completion_candidates: list[dict[str, Any]]
    classification: dict[str, Any] | None
    trace: list[TraceStep]
    error: str | None
