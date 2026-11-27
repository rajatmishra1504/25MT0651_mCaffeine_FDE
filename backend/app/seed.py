"""
Creates the four test users from the brief (section 3).

Runs automatically on startup when SEED_PASSWORD is set, and only creates users
that don't exist yet, so it is safe to run on every restart. The password comes
from an environment variable, so it is not stored in the code or git.

Manual use:   cd backend && python -m app.seed
"""
import logging

from sqlalchemy.exc import IntegrityError

from .auth import hash_password
from .db import SessionLocal, User

log = logging.getLogger("po_tool.seed")

TEST_USERS = [
    # username,    full name,          creator, approver   why it exists
    ("creator1", "Creator One", True, False),    # raises POs
    ("creator2", "Creator Two", True, False),    # proves creators can't see each other's POs
    ("approver1", "Approver One", False, True),  # decides POs
    ("lead1", "Lead One", True, True),           # proves nobody can approve their own PO
]


def seed_users(password: str) -> int:
    if not password:
        return 0
    created = 0
    for username, full_name, is_creator, is_approver in TEST_USERS:
        if SessionLocal.query(User).filter_by(username=username).first():
            continue
        SessionLocal.add(User(username=username, full_name=full_name, password_hash=hash_password(password),
                              is_creator=is_creator, is_approver=is_approver))
        try:
            SessionLocal.commit()
            created += 1
        except IntegrityError:  # another process created it at the same moment
            SessionLocal.rollback()
    if created:
        log.info("Seeded %d test user(s)", created)
    return created


if __name__ == "__main__":
    from . import create_app
    app = create_app()
    with app.app_context():
        pw = app.config["SEED_PASSWORD"]
        if not pw:
            raise SystemExit("Set SEED_PASSWORD in your environment or .env first.")
        print(f"Created {seed_users(pw)} user(s).")
