"""Delete expired synthetic judge sessions and their isolated family data."""
from backend.api.auth import cleanup_expired_demo_sessions
from backend.db import SessionLocal


def main() -> int:
    with SessionLocal() as db:
        count = cleanup_expired_demo_sessions(db)
    print(f"Removed {count} expired demo session(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
