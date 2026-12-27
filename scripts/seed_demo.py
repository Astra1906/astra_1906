"""Idempotently seed a fictional local family (never real family data)."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from backend.db import SessionLocal
from backend.models import AvailabilitySlot, FamilyCircle, FamilyEvent, FamilyUpdate, Member, MemberRole, MemberSchedulingPreference, SchedulingMode, UpdateStatus
from backend.scheduling_preferences import initialize_member_schedule


def seed() -> None:
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        family = db.scalar(select(FamilyCircle).where(FamilyCircle.name == "The Mehta Family (Demo)"))
        if family is None:
            family = FamilyCircle(name="The Mehta Family (Demo)")
            db.add(family)
            db.flush()

        members = {}
        for name, role in (("Asha", MemberRole.ADMIN), ("Ravi", MemberRole.MEMBER), ("Mira", MemberRole.MEMBER)):
            member = db.scalar(select(Member).where(Member.family_id == family.id, Member.display_name == name))
            if member is None:
                member = Member(family_id=family.id, display_name=name, role=role)
                db.add(member)
                db.flush()
            members[name] = member
            if db.get(MemberSchedulingPreference, member.id) is None:
                has_confirmed_legacy_time = db.scalar(select(AvailabilitySlot.id).where(AvailabilitySlot.family_id == family.id, AvailabilitySlot.member_id == member.id, AvailabilitySlot.confirmed.is_(True)).limit(1)) is not None
                if has_confirmed_legacy_time:
                    db.add(MemberSchedulingPreference(member_id=member.id, family_id=family.id, mode=SchedulingMode.LEGACY_EXPLICIT, timezone="Asia/Kolkata"))
                else:
                    initialize_member_schedule(db, member)

        if db.scalar(select(FamilyUpdate.id).where(FamilyUpdate.family_id == family.id).limit(1)) is None:
            db.add_all([
                FamilyUpdate(family_id=family.id, author_id=members["Asha"].id, content="Asha tried a new mango dessert today.", status=UpdateStatus.APPROVED),
                FamilyUpdate(family_id=family.id, author_id=members["Ravi"].id, content="Ravi finished his gardening project.", status=UpdateStatus.APPROVED),
            ])
        if db.scalar(select(FamilyEvent.id).where(FamilyEvent.family_id == family.id).limit(1)) is None:
            db.add_all([
                FamilyEvent(family_id=family.id, title="Mira's music recital", starts_at=now + timedelta(days=2)),
                FamilyEvent(family_id=family.id, title="Family lunch", starts_at=now + timedelta(days=4)),
            ])
        db.commit()
        print(f"Demo family ready: {family.id}")
        for name, member in members.items():
            print(f"{name}: {member.id}")


if __name__ == "__main__":
    seed()
