import enum
import uuid
from datetime import date, datetime, time

from sqlalchemy import JSON, Boolean, CheckConstraint, Date, DateTime, Enum, ForeignKey, Index, String, Text, Time, UniqueConstraint, Uuid, func, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.db import Base


def enum_type(enum_class):
    return Enum(
        enum_class,
        values_callable=lambda members: [member.value for member in members],
        native_enum=False,
        create_constraint=True,
        validate_strings=True,
    )


class MemberRole(str, enum.Enum):
    ADMIN = "admin"
    MEMBER = "member"


class SchedulingMode(str, enum.Enum):
    UNCONFIGURED = "unconfigured"
    LEGACY_EXPLICIT = "legacy_explicit"
    BUSY_TIME = "busy_time"


class UpdateStatus(str, enum.Enum):
    PROPOSED = "proposed"
    APPROVED = "approved"


class ProposalStatus(str, enum.Enum):
    PROPOSED = "proposed"
    CONFIRMED = "confirmed"
    DECLINED = "declined"
    RESCHEDULE_REQUESTED = "reschedule_requested"
    SUPERSEDED = "superseded"
    CANCELLED = "cancelled"


class AgentActionStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"


class ReminderStatus(str, enum.Enum):
    PENDING = "pending"
    DISMISSED = "dismissed"
    COMPLETED = "completed"


class NotificationStatus(str, enum.Enum):
    PENDING = "pending"
    SENT = "sent"
    READ = "read"
    FAILED = "failed"


class SuggestionStatus(str, enum.Enum):
    PENDING = "pending"
    DISMISSED = "dismissed"
    ACTIONED = "actioned"
    EXPIRED = "expired"


class SuggestionTrigger(str, enum.Enum):
    UPCOMING_EVENT = "upcoming_event"
    RECENT_EVENT = "recent_event"
    FAMILY_UPDATE = "family_update"
    PENDING_CALL = "pending_call"
    SHARED_AVAILABILITY = "shared_availability"
    COMMITMENT_DUE = "commitment_due"


class CommitmentStatus(str, enum.Enum):
    PENDING = "pending"
    FULFILLED = "fulfilled"
    DISMISSED = "dismissed"


class FamilyCircle(Base):
    __tablename__ = "family_circles"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    members: Mapped[list["Member"]] = relationship(back_populates="family", cascade="all, delete-orphan")
    updates: Mapped[list["FamilyUpdate"]] = relationship(back_populates="family", cascade="all, delete-orphan")
    events: Mapped[list["FamilyEvent"]] = relationship(back_populates="family", cascade="all, delete-orphan")


class User(Base):
    __tablename__ = "users"
    __table_args__ = (Index("ix_users_email", "email", unique=True),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(254), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    member: Mapped["Member | None"] = relationship(back_populates="user", uselist=False)


class Member(Base):
    __tablename__ = "members"
    __table_args__ = (UniqueConstraint("family_id", "display_name"), Index("ix_members_family_id", "family_id"), Index("ix_members_user_id", "user_id", unique=True))

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    family_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[MemberRole] = mapped_column(enum_type(MemberRole), default=MemberRole.MEMBER, nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    family: Mapped[FamilyCircle] = relationship(back_populates="members")
    user: Mapped[User | None] = relationship(back_populates="member")


class MemberSchedulingPreference(Base):
    __tablename__ = "member_scheduling_preferences"
    __table_args__ = (
        Index("ix_scheduling_preferences_family", "family_id"),
    )

    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), primary_key=True)
    family_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False)
    mode: Mapped[SchedulingMode] = mapped_column(enum_type(SchedulingMode), default=SchedulingMode.UNCONFIGURED, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    preferred_call_start: Mapped[time] = mapped_column(Time(), default=time(8), nullable=False)
    preferred_call_end: Mapped[time] = mapped_column(Time(), default=time(22), nullable=False)
    availability_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, server_default=text("true"))
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class BusyInterval(Base):
    __tablename__ = "busy_intervals"
    __table_args__ = (
        Index("ix_busy_intervals_member_time", "family_id", "member_id", "starts_at", "ends_at"),
        CheckConstraint("ends_at > starts_at", name="ck_busy_interval_time_order"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    family_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    recurrence_weekdays: Mapped[list[int] | None] = mapped_column(JSON)
    recurrence_until: Mapped[date | None] = mapped_column(Date())
    all_day: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class FamilyInvitation(Base):
    __tablename__ = "family_invitations"
    __table_args__ = (
        Index("ix_family_invitations_family", "family_id", "expires_at"),
        CheckConstraint("max_uses >= 1 AND max_uses <= 20 AND uses >= 0 AND uses <= max_uses", name="ck_invitation_uses"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    family_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    created_by_member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    max_uses: Mapped[int] = mapped_column(default=1, nullable=False)
    uses: Mapped[int] = mapped_column(default=0, nullable=False)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class DemoSession(Base):
    __tablename__ = "demo_sessions"
    __table_args__ = (Index("ix_demo_sessions_expiry", "expires_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    family_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False)
    current_member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class FamilyUpdate(Base):
    __tablename__ = "family_updates"
    __table_args__ = (Index("ix_updates_family_created", "family_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    family_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False)
    author_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("members.id", ondelete="RESTRICT"), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[UpdateStatus] = mapped_column(enum_type(UpdateStatus), default=UpdateStatus.APPROVED, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    family: Mapped[FamilyCircle] = relationship(back_populates="updates")
    events: Mapped[list["FamilyEvent"]] = relationship(back_populates="source_update")


class FamilyCommitment(Base):
    __tablename__ = "family_commitments"
    __table_args__ = (
        Index("ix_commitments_family_status_due", "family_id", "status", "due_at"),
        Index("ix_commitments_owner_status", "owner_id", "status"),
        Index("uq_pending_commitment_dedupe", "family_id", "owner_id", "dedupe_key", unique=True, postgresql_where=text("status = 'pending'"), sqlite_where=text("status = 'pending'")),
        CheckConstraint("event_offset_minutes IS NULL OR source_event_id IS NOT NULL", name="ck_commitment_event_offset_requires_event"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    family_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False)
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), nullable=False)
    target_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("members.id", ondelete="SET NULL"))
    description: Mapped[str] = mapped_column(String(500), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(64), nullable=False)
    source_context: Mapped[str | None] = mapped_column(String(200))
    source_update_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("family_updates.id", ondelete="SET NULL"))
    source_event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("family_events.id", ondelete="SET NULL"))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    event_offset_minutes: Mapped[int | None] = mapped_column()
    status: Mapped[CommitmentStatus] = mapped_column(enum_type(CommitmentStatus), default=CommitmentStatus.PENDING, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DailySchedulerBudget(Base):
    __tablename__ = "daily_scheduler_budgets"

    day: Mapped[date] = mapped_column(Date(), primary_key=True)
    reserved_requests: Mapped[int] = mapped_column(default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class PublicAIDailyBudget(Base):
    """One persistent cap shared by every account and judge demo session."""
    __tablename__ = "public_ai_daily_budgets"

    day: Mapped[date] = mapped_column(Date(), primary_key=True)
    reserved_requests: Mapped[int] = mapped_column(default=0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class MemberDailySuggestionBudget(Base):
    __tablename__ = "member_daily_suggestion_budgets"
    __table_args__ = (Index("ix_member_suggestion_budget_day", "day"),)

    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), primary_key=True)
    day: Mapped[date] = mapped_column(Date(), primary_key=True)
    reserved_suggestions: Mapped[int] = mapped_column(default=0, nullable=False)


class FamilyEvent(Base):
    __tablename__ = "family_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    family_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False)
    source_update_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("family_updates.id", ondelete="SET NULL"))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    family: Mapped[FamilyCircle] = relationship(back_populates="events")
    source_update: Mapped[FamilyUpdate | None] = relationship(back_populates="events")
    __table_args__ = (Index("ix_events_family_starts", "family_id", "starts_at"), CheckConstraint("ends_at IS NULL OR ends_at >= starts_at", name="ck_event_time_order"))


class AvailabilitySlot(Base):
    __tablename__ = "availability_slots"
    __table_args__ = (Index("ix_availability_family_time", "family_id", "starts_at", "ends_at"), CheckConstraint("ends_at > starts_at", name="ck_availability_time_order"))

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    family_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), nullable=False)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class CallProposal(Base):
    __tablename__ = "call_proposals"
    __table_args__ = (
        Index("ix_call_proposals_family_status", "family_id", "status"),
        Index(
            "uq_active_call_proposal_slot", "family_id", "requester_id", "target_id", "proposed_at",
            unique=True,
            postgresql_where=text("status IN ('proposed', 'confirmed', 'reschedule_requested')"),
            sqlite_where=text("status IN ('proposed', 'confirmed', 'reschedule_requested')"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    family_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False)
    requester_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), nullable=False)
    reschedule_of_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("call_proposals.id", ondelete="SET NULL"))
    proposed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[ProposalStatus] = mapped_column(enum_type(ProposalStatus), default=ProposalStatus.PROPOSED, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PendingAgentAction(Base):
    __tablename__ = "pending_agent_actions"
    __table_args__ = (Index("ix_agent_actions_family_status", "family_id", "status"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    family_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False)
    requester_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), nullable=False)
    target_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), nullable=False)
    reschedule_of_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("call_proposals.id", ondelete="CASCADE"))
    proposed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    duration_minutes: Mapped[int] = mapped_column(default=15, nullable=False)
    conversation_starter: Mapped[str | None] = mapped_column(String(500))
    arguments_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    status: Mapped[AgentActionStatus] = mapped_column(enum_type(AgentActionStatus), default=AgentActionStatus.PENDING, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Reminder(Base):
    __tablename__ = "reminders"
    __table_args__ = (Index("ix_reminders_family_due", "family_id", "due_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    family_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), nullable=False)
    content: Mapped[str] = mapped_column(String(500), nullable=False)
    due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[ReminderStatus] = mapped_column(enum_type(ReminderStatus), default=ReminderStatus.PENDING, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (Index("ix_notifications_family_created", "family_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    family_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), nullable=False)
    content: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[NotificationStatus] = mapped_column(enum_type(NotificationStatus), default=NotificationStatus.PENDING, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class NotificationPreference(Base):
    __tablename__ = "notification_preferences"
    __table_args__ = (CheckConstraint("cooldown_hours >= 0 AND cooldown_hours <= 720", name="ck_preference_cooldown"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    family_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), unique=True, nullable=False)
    proactive_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    quiet_start: Mapped[time] = mapped_column(Time(), default=time(21, 0), nullable=False)
    quiet_end: Mapped[time] = mapped_column(Time(), default=time(8, 0), nullable=False)
    cooldown_hours: Mapped[int] = mapped_column(default=24, nullable=False)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata", nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class ProactiveSuggestion(Base):
    __tablename__ = "proactive_suggestions"
    __table_args__ = (
        UniqueConstraint("family_id", "member_id", "dedupe_key", name="uq_suggestion_dedupe"),
        Index("ix_suggestions_member_status", "member_id", "status"),
        Index("ix_suggestions_family_created", "family_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    family_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("family_circles.id", ondelete="CASCADE"), nullable=False)
    member_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("members.id", ondelete="CASCADE"), nullable=False)
    target_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("members.id", ondelete="SET NULL"))
    trigger: Mapped[SuggestionTrigger] = mapped_column(enum_type(SuggestionTrigger), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    message: Mapped[str] = mapped_column(String(600), nullable=False)
    source_update_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("family_updates.id", ondelete="SET NULL"))
    source_event_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("family_events.id", ondelete="SET NULL"))
    source_call_proposal_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("call_proposals.id", ondelete="SET NULL"))
    source_commitment_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("family_commitments.id", ondelete="SET NULL"))
    proposed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[SuggestionStatus] = mapped_column(enum_type(SuggestionStatus), default=SuggestionStatus.PENDING, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class LanguageVerification(Base):
    __tablename__ = "language_verifications"

    language_code: Mapped[str] = mapped_column(String(16), primary_key=True)
    llm_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    stt_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tts_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
