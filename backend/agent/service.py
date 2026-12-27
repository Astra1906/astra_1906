import hashlib
import json
import logging
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from langgraph.graph import END, START, StateGraph
from pydantic import ValidationError
from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from backend.agent.state import AgentState, TraceStep
from backend.agent.tools import FamilyToolbox, ReadMemoryArgs
from backend.models import AgentActionStatus, AvailabilitySlot, CallProposal, FamilyEvent, FamilyUpdate, Member, Notification, NotificationStatus, PendingAgentAction, ProposalStatus, UpdateStatus
from backend.config import FAMILY_TIMEZONE, SARVAM_API_KEY, SARVAM_LLM_MODEL
from backend.schemas.intent import Intent, IntentResult
from backend.services.intent_service import IntentService
from backend.services.llm_service import LLMService
from backend.services.busy_parser import parse_busy_request
from backend.models import MemberSchedulingPreference
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

STARTER_PROMPT = """Write one short, warm conversation starter for a family call, grounded only in the supplied approved family updates and upcoming events. Do not invent facts. Do not mention or quote any user transcript. Return only the starter text; return an empty string if there is no suitable fact."""


class ReadToolFailure(RuntimeError):
    def __init__(self, stage: str, detail: str, *, status_code: int | None = None, cause: Exception | None = None):
        super().__init__(detail)
        self.stage = stage
        self.status_code = status_code
        self.cause = cause


def _exception_status(exc: Exception) -> int | None:
    status = getattr(exc, "status_code", None)
    if status is None:
        status = getattr(getattr(exc, "response", None), "status_code", None)
    return status if isinstance(status, int) else None


def _safe_error_message(exc: Exception) -> str:
    message = " ".join(str(exc).split())
    if SARVAM_API_KEY:
        message = message.replace(SARVAM_API_KEY, "[redacted]")
    message = re.sub(r"(?i)(api[_ -]?subscription[_ -]?key|authorization|bearer)\s*[:=]?\s*[^ ,;]+", r"\1=[redacted]", message)
    message = re.sub(r"sk-[A-Za-z0-9_-]{8,}", "[redacted]", message)
    message = re.sub(r"https?://\S+", "[provider-url]", message)
    return message[:500] or "<empty error message>"


def _local_tool_diagnostics_enabled() -> bool:
    return os.getenv("GHARCONNECT_TOOL_DIAGNOSTICS") == "1" and os.getenv("APP_ENV", "development").lower() == "development"


def action_digest(*, family_id: uuid.UUID, requester_id: uuid.UUID, target_id: uuid.UUID, starts_at: datetime, duration_minutes: int, starter: str | None, reschedule_of_id: uuid.UUID | None = None) -> str:
    if starts_at.tzinfo is None or starts_at.utcoffset() is None:
        starts_at = starts_at.replace(tzinfo=timezone.utc)
    body = {
        "family_id": str(family_id), "requester_id": str(requester_id), "target_id": str(target_id),
        "starts_at": starts_at.astimezone(timezone.utc).isoformat(), "duration_minutes": duration_minutes,
        "conversation_starter": starter,
    }
    if reschedule_of_id is not None:
        body["reschedule_of_id"] = str(reschedule_of_id)
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class AgentService:
    """One bounded LangGraph turn; durable pending actions survive process restarts."""

    def __init__(self, db: Session, actor: Member, *, intent_service=None, llm_service=None, now: datetime | None = None, reschedule_of_id: uuid.UUID | None = None):
        self.db = db
        self.actor = actor
        self.intent_service = intent_service or IntentService()
        self.llm = llm_service or LLMService()
        self.now = now or datetime.now(timezone.utc)
        self.reschedule_of_id = reschedule_of_id
        self.tools = FamilyToolbox(db, actor=actor, family_timezone=FAMILY_TIMEZONE)
        graph = StateGraph(AgentState)
        graph.add_node("classify", self._classify)
        graph.add_node("coordinate_call", self._coordinate_call)
        graph.add_node("answer_family_query", self._answer_family_query)
        graph.add_node("draft_busy_schedule", self._draft_busy_schedule)
        graph.add_node("unsupported", self._unsupported)
        graph.add_conditional_edges("classify", self._route, {"call": "coordinate_call", "query": "answer_family_query", "schedule": "draft_busy_schedule", "other": "unsupported"})
        graph.add_edge(START, "classify")
        graph.add_edge("coordinate_call", END)
        graph.add_edge("answer_family_query", END)
        graph.add_edge("draft_busy_schedule", END)
        graph.add_edge("unsupported", END)
        self.graph = graph.compile()

    def run(self, message: str) -> dict[str, Any]:
        if not message.strip():
            raise ValueError("message cannot be empty")
        state = self.graph.invoke({"actor_id": self.actor.id, "family_id": self.actor.family_id, "user_text": message.strip(), "trace": []})
        result = state.get("intent_result")
        return {
            "response_text": state.get("response_text", "I could not complete that request."),
            "intents": result.model_dump(mode="json") if result else None,
            "pending_action": state.get("pending_action"),
            "schedule_draft": state.get("schedule_draft"),
            "trace": state.get("trace", []),
        }

    def _classify(self, state: AgentState) -> dict:
        try:
            result = self.intent_service.extract(state["user_text"])
            route = "call" if Intent.REQUEST_CALL in result.intents else "query" if any(item in result.intents for item in (Intent.REQUEST_BRIEFING, Intent.ASK_FAMILY_INFO)) else "schedule" if Intent.UPDATE_AVAILABILITY in result.intents else "other"
            return {"intent_result": result, "trace": state.get("trace", []) + [{"node": "classify", "status": "ok", "detail": f"intents={','.join(item.value for item in result.intents)}; route={route}"}]}
        except Exception as exc:
            logger.exception("Agent intent classification failed")
            return {"error": "intent_service_unavailable", "response_text": "I could not understand that request just now. Please try again.", "trace": state.get("trace", []) + [{"node": "classify", "status": "error", "detail": "intent service unavailable"}]}

    @staticmethod
    def _route(state: AgentState) -> str:
        if state.get("error"):
            return "other"
        intents = state["intent_result"].intents
        if Intent.REQUEST_CALL in intents:
            return "call"
        if Intent.REQUEST_BRIEFING in intents or Intent.ASK_FAMILY_INFO in intents:
            return "query"
        if Intent.UPDATE_AVAILABILITY in intents:
            return "schedule"
        return "other"

    def _draft_busy_schedule(self, state: AgentState) -> dict:
        pref = self.db.get(MemberSchedulingPreference, self.actor.id)
        zone = ZoneInfo(pref.timezone if pref else FAMILY_TIMEZONE)
        today = self.now.astimezone(zone).date()
        draft = parse_busy_request(state["user_text"], today=today)
        if draft is None:
            result = state.get("intent_result")
            extracted = result.availability[0] if result and len(result.availability) == 1 else None
            if extracted and extracted.start_time and extracted.end_time:
                draft = {
                    "time_reference": extracted.time_reference,
                    "start_date": (extracted.start_date or today).isoformat(),
                    "start_time": extracted.start_time.isoformat(),
                    "end_time": extracted.end_time.isoformat(),
                    "recurrence_weekdays": extracted.recurrence_weekdays,
                    "all_day": extracted.all_day,
                }
        trace = state.get("trace", []) + [{"node": "draft_busy_schedule", "status": "review_required" if draft else "clarification", "detail": "schedule proposal only; no database write"}]
        if draft is None:
            return {"response_text": "I can help block that time. Please give a date and a start and end time, then review it in Your weekly rhythm. Nothing has changed yet.", "schedule_draft": None, "trace": trace}
        draft["timezone"] = zone.key
        return {"response_text": "I prepared a busy-time draft. Review it in Your weekly rhythm and explicitly add it to update your schedule. Nothing has been saved yet.", "schedule_draft": draft, "trace": trace}

    def _coordinate_call(self, state: AgentState) -> dict:
        result: IntentResult = state["intent_result"]
        calls = result.call_requests
        if not calls or not calls[0].target:
            return self._out(state, "Who would you like to call? Please tell me their name.", "target clarification")
        if len(calls) > 1:
            return self._out(state, "I found more than one call request. Please tell me which family member you want to contact first.", "multiple requests need clarification")
        target_name = calls[0].target.strip()
        found = self.tools.invoke("resolve_family_member", {"query": target_name})["matches"]
        if len(found) != 1:
            if found:
                options = ", ".join(item["display_name"] for item in found)
                return self._out(state, f"I found more than one family member matching that name: {options}. Which one do you mean?", "ambiguous member")
            return self._out(state, "I could not find that person in your family circle. Please check the name or ask a family admin to add them.", "member not found")

        target = self.db.get(Member, uuid.UUID(found[0]["id"]))
        if target.id == self.actor.id:
            return self._out(state, "You are already here. Tell me which family member you would like to call.", "self-call rejected")
        if self.reschedule_of_id is not None:
            source = self.db.get(CallProposal, self.reschedule_of_id)
            if source is None or self.actor.id not in (source.requester_id, source.target_id):
                return self._out(state, "I could not verify the invitation you want to reschedule.", "reschedule source validation failed")
            expected_target = source.requester_id if self.actor.id == source.target_id else source.target_id
            if target.id != expected_target:
                return self._out(state, f"For this reschedule, please choose {target.display_name}.", "reschedule target validation failed")
        slots_result = self.tools.invoke("find_common_availability", {"target_name": target.display_name, "preferred_time": calls[0].preferred_time})
        if slots_result.get("clarification"):
            return self._out(state, slots_result["clarification"], "availability clarification")
        slots = slots_result["slots"]
        if not slots:
            return self._out(state, f"I could not find a 15-minute time when both you and {target.display_name} are available in the next three weeks. You can confirm calling hours and update busy times, then try again.", "no common availability")
        chosen = slots[0]
        starts_at = datetime.fromisoformat(chosen["starts_at"]).astimezone(timezone.utc)
        starter = self._conversation_starter(target)
        digest = action_digest(family_id=self.actor.family_id, requester_id=self.actor.id, target_id=target.id, starts_at=starts_at, duration_minutes=15, starter=starter, reschedule_of_id=self.reschedule_of_id)
        active_invitation = self.db.scalar(select(CallProposal.id).where(
            CallProposal.family_id == self.actor.family_id,
            or_(
                and_(CallProposal.requester_id == self.actor.id, CallProposal.target_id == target.id),
                and_(CallProposal.requester_id == target.id, CallProposal.target_id == self.actor.id),
            ),
            CallProposal.proposed_at == starts_at,
            CallProposal.status.in_([ProposalStatus.PROPOSED, ProposalStatus.CONFIRMED, ProposalStatus.RESCHEDULE_REQUESTED]),
        ))
        if active_invitation:
            return self._out(state, f"There is already an active invitation for {target.display_name} at that time.", "duplicate invitation")
        # PendingAgentAction is the durable human-approval checkpoint. No proposal or notification is written yet.
        pending = self.db.scalar(select(PendingAgentAction).where(
            PendingAgentAction.family_id == self.actor.family_id,
            PendingAgentAction.requester_id == self.actor.id,
            PendingAgentAction.target_id == target.id,
            PendingAgentAction.reschedule_of_id == self.reschedule_of_id,
            PendingAgentAction.proposed_at == starts_at,
            PendingAgentAction.status == AgentActionStatus.PENDING,
        ))
        if pending is None:
            pending = PendingAgentAction(
                family_id=self.actor.family_id, requester_id=self.actor.id, target_id=target.id,
                reschedule_of_id=self.reschedule_of_id,
                proposed_at=starts_at, duration_minutes=15, conversation_starter=starter,
                arguments_hash=digest, status=AgentActionStatus.PENDING, expires_at=self.now + timedelta(minutes=20),
            )
            self.db.add(pending)
            self.db.commit()
        elif pending.expires_at.replace(tzinfo=pending.expires_at.tzinfo or timezone.utc) <= self.now:
            pending.status = AgentActionStatus.EXPIRED
            self.db.commit()
            pending = PendingAgentAction(
                family_id=self.actor.family_id, requester_id=self.actor.id, target_id=target.id,
                reschedule_of_id=self.reschedule_of_id,
                proposed_at=starts_at, duration_minutes=15, conversation_starter=starter,
                arguments_hash=digest, status=AgentActionStatus.PENDING, expires_at=self.now + timedelta(minutes=20),
            )
            self.db.add(pending)
            self.db.commit()
        action = {
            "id": str(pending.id), "target_name": target.display_name, "starts_at": starts_at.isoformat(),
            "duration_minutes": pending.duration_minutes, "conversation_starter": pending.conversation_starter,
            "expires_at": pending.expires_at.isoformat(),
            "reschedule_of_id": str(pending.reschedule_of_id) if pending.reschedule_of_id else None,
        }
        details = f"Would you like me to invite {target.display_name} to a 15-minute call at {starts_at.astimezone(self.tools.timezone).strftime('%A, %d %B at %H:%M')}?"
        if starter:
            details += f' A possible conversation starter is: "{starter}"'
        details += " Say approve or reject. Nothing has been sent yet."
        return {"response_text": details, "pending_action": action, "trace": state.get("trace", []) + [{"node": "coordinate_call", "status": "awaiting_approval", "detail": "slot and recipient validated"}]}

    def _conversation_starter(self, target: Member) -> str | None:
        updates = self.tools.read_updates(ReadMemoryArgs(limit=8))
        events = self.tools.read_events(ReadMemoryArgs(limit=8))
        source = {"approved_family_updates": updates, "family_events": events, "target_name": target.display_name}
        if not updates and not events:
            return None
        try:
            text = self.llm.generate(json.dumps(source, ensure_ascii=False), system_prompt=STARTER_PROMPT).strip()
            return text[:500] if text else None
        except Exception:
            logger.exception("Conversation starter generation failed")
            return None

    def _answer_family_query(self, state: AgentState) -> dict:
        stage = "tool_selection"
        try:
            selected, answer, outcome = self._select_read_tool(state["user_text"])
            detail = f"selection_mode={outcome['mode']}; tool={selected}; validation={outcome['validation']}; execution={outcome['execution']}"
            if outcome.get("native_failure_status") is not None:
                detail += f"; native_request_status={outcome['native_failure_status']}"
            return {"response_text": answer, "trace": state.get("trace", []) + [{"node": "answer_family_query", "status": "ok", "detail": detail}]}
        except Exception as exc:
            stage = exc.stage if isinstance(exc, ReadToolFailure) else stage
            if isinstance(exc, ReadToolFailure) and _local_tool_diagnostics_enabled():
                original = exc.cause or exc
                logger.warning("Sarvam read tool diagnostic stage=%s exception_type=%s status_code=%s message=%s", stage, type(original).__name__, exc.status_code or _exception_status(original), _safe_error_message(original))
            logger.error("Agent family query failed at %s", stage)
            return {"response_text": "I could not retrieve that family information right now. Please try again.", "pending_action": None, "trace": state.get("trace", []) + [{"node": "answer_family_query", "status": "error", "detail": f"read-only query failed; stage={stage}"}]}

    def _chat_completion(self, **kwargs):
        """Use SDK V2 explicitly when available; retain a small test-double compatibility path."""
        chat = self.llm.client.chat
        method = getattr(chat, "completions_v2", None) or chat.completions
        return method(**kwargs)

    def _select_read_tool(self, query: str) -> tuple[str, str, dict[str, str | int]]:
        try:
            name, answer, outcome = self._native_read_tool(query)
            return name, answer, outcome
        except ReadToolFailure as exc:
            # A structured JSON selection is a validated fallback for native tool-request
            # failures. It still selects only an allowlisted read tool and never writes.
            if exc.stage != "tool_request" or exc.status_code not in {400, 404, 422}:
                raise
            status = exc.status_code
            if _local_tool_diagnostics_enabled():
                original = exc.cause or exc
                logger.warning("Native Sarvam tool request failed; trying structured selection exception_type=%s status_code=%s message=%s", type(original).__name__, status or _exception_status(original), _safe_error_message(original))
            name, answer = self._structured_read_tool(query)
            outcome = {"mode": "structured_json_fallback", "validation": "passed", "execution": "completed"}
            if status is not None:
                outcome["native_failure_status"] = status
            return name, answer, outcome

    def _native_read_tool(self, query: str) -> tuple[str, str, dict[str, str]]:
        specs = [spec for spec in self.tools.registry.values() if spec.native_selectable]
        definitions = [{"type": "function", "function": {"name": spec.name, "description": spec.description, "parameters": spec.arguments.model_json_schema()}} for spec in specs]
        messages = [
            {"role": "system", "content": "Select exactly one allowlisted read-only family tool that best answers the user's question. Arguments can contain query and limit or target_name. Never request IDs, infer private details, or select a write action."},
            {"role": "user", "content": query},
        ]
        try:
            first = self._chat_completion(model=SARVAM_LLM_MODEL, messages=messages, tools=definitions, tool_choice="required", parallel_tool_calls=False, max_tokens=300)
        except Exception as exc:
            raise ReadToolFailure("tool_request", "Sarvam read-only tool request failed", status_code=_exception_status(exc), cause=exc) from exc
        try:
            message = first.choices[0].message
        except Exception as exc:
            raise ReadToolFailure("tool_response", "Sarvam tool response had an unexpected shape") from exc
        tool_calls = getattr(message, "tool_calls", None) or []
        if not tool_calls:
            raise ReadToolFailure("tool_call_presence", "Sarvam returned no tool call despite required read-only tool choice")
        if len(tool_calls) != 1:
            raise ReadToolFailure("tool_call_presence", "Sarvam returned an unexpected number of read-only tool calls")
        try:
            call = tool_calls[0]
            dumped = call.model_dump() if hasattr(call, "model_dump") else call
            function = dumped.get("function", {})
            name = function.get("name", "")
        except Exception as exc:
            raise ReadToolFailure("tool_response", "Sarvam tool call had an unexpected shape") from exc
        spec = self.tools.registry.get(name)
        if spec is None or not spec.native_selectable:
            raise ReadToolFailure("tool_allowlist", "Sarvam selected a non-allowlisted tool")
        try:
            raw = function.get("arguments", "{}")
            arguments = json.loads(raw) if isinstance(raw, str) else raw
            validated = spec.arguments.model_validate(arguments)
        except Exception as exc:
            raise ReadToolFailure("argument_validation", "Sarvam tool arguments failed validation") from exc
        try:
            tool_result = spec.run(validated)
        except Exception as exc:
            raise ReadToolFailure("tool_execution", "Read-only family tool execution failed") from exc
        tool_id = dumped.get("id", "read_tool_1")
        messages.extend([
            {"role": "assistant", "content": getattr(message, "content", None), "tool_calls": [{
                "id": tool_id, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)},
            }]},
            {"role": "tool", "tool_call_id": tool_id, "content": json.dumps(tool_result, ensure_ascii=False)},
        ])
        try:
            final = self._chat_completion(model=SARVAM_LLM_MODEL, messages=messages, max_tokens=400)
            answer = final.choices[0].message.content or "I could not find a useful family detail for that question."
        except Exception as exc:
            raise ReadToolFailure("response_generation", "Sarvam failed to summarize the read-only tool result") from exc
        return name, answer, {"mode": "native_function_call", "validation": "passed", "execution": "completed"}

    def _structured_read_tool(self, query: str) -> tuple[str, str]:
        specs = [spec for spec in self.tools.registry.values() if spec.native_selectable]
        allowed = ", ".join(spec.name for spec in specs)
        messages = [
            {"role": "system", "content": f"Select exactly one read-only family tool from this allowlist: {allowed}. Return only a JSON object with keys tool_name and arguments. Never choose a write action, request IDs, or add fields not needed by the selected tool."},
            {"role": "user", "content": query},
        ]
        try:
            response = self._chat_completion(model=SARVAM_LLM_MODEL, messages=messages, response_format={"type": "json_object"}, max_tokens=300)
            content = response.choices[0].message.content
            selection = json.loads(content or "")
            name = selection.get("tool_name")
            raw_arguments = selection.get("arguments", {})
        except Exception as exc:
            raise ReadToolFailure("structured_selection", "Sarvam structured tool selection failed", status_code=_exception_status(exc), cause=exc) from exc
        spec = self.tools.registry.get(name) if isinstance(name, str) else None
        if spec is None or not spec.native_selectable:
            raise ReadToolFailure("tool_allowlist", "Structured selection did not name an allowlisted read-only tool")
        try:
            validated = spec.arguments.model_validate(raw_arguments)
        except Exception as exc:
            raise ReadToolFailure("argument_validation", "Structured tool arguments failed validation", cause=exc) from exc
        try:
            tool_result = spec.run(validated)
        except Exception as exc:
            raise ReadToolFailure("tool_execution", "Read-only family tool execution failed", cause=exc) from exc
        follow_up = [
            {"role": "system", "content": "Summarize the supplied validated read-only family tool result. Use only its contents and do not claim that anything was saved or changed."},
            {"role": "user", "content": query},
            {"role": "assistant", "content": f"Validated read-only result from {name}: {json.dumps(tool_result, ensure_ascii=False)}"},
        ]
        try:
            final = self._chat_completion(model=SARVAM_LLM_MODEL, messages=follow_up, max_tokens=400)
            answer = final.choices[0].message.content or "I could not find a useful family detail for that question."
        except Exception as exc:
            raise ReadToolFailure("response_generation", "Sarvam failed to summarize the read-only tool result", status_code=_exception_status(exc), cause=exc) from exc
        return name, answer

    @staticmethod
    def _out(state: AgentState, response: str, detail: str) -> dict:
        return {"response_text": response, "pending_action": None, "trace": state.get("trace", []) + [{"node": "coordinate_call", "status": "clarification", "detail": detail}]}

    @staticmethod
    def _unsupported(state: AgentState) -> dict:
        if state.get("error"):
            response = state.get("response_text", "I could not complete that request.")
        else:
            response = "I can help coordinate a family call or answer questions about shared family updates and events. I have not saved or scheduled anything."
        return {"response_text": response, "trace": state.get("trace", []) + [{"node": "unsupported", "status": "no_action", "detail": "no supported read or call intent"}]}
