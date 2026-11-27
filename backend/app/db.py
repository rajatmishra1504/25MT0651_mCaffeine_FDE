"""
Database tables and connection.

Design notes (things you may be asked in the interview):
- Money is stored as INTEGER PAISE (₹120.50 -> 12050). Floats can't represent
  0.1 exactly, so 0.1 + 0.2 != 0.3; integers never have that problem.
- Dates are stored as real DATE columns (ISO YYYY-MM-DD) and only *shown* as DD-MM-YYYY.
- po_number has a UNIQUE constraint in the database itself, so even two
  simultaneous uploads of the same PO cannot both be saved.
- The action history table is append-only. The API has no edit/delete route for it,
  and on Postgres a trigger refuses UPDATE/DELETE even from raw SQL.
"""
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Column, Date, DateTime, ForeignKey,
    Integer, Numeric, String, Text, create_engine, event, text,
)
from sqlalchemy.orm import declarative_base, relationship, scoped_session, sessionmaker

Base = declarative_base()

# Filled in by init_engine() when the app starts.
engine = None
# scoped_session gives each request (thread) its own session; we remove it after each request.
SessionLocal = scoped_session(sessionmaker(autoflush=False, expire_on_commit=False))


def utcnow():
    """Server time in UTC. The UI converts it to IST for display."""
    return datetime.now(timezone.utc)


# --- Status values (one place, so a typo can't create a new status) ----------
DRAFT, SUBMITTED, APPROVED, REJECTED = "DRAFT", "SUBMITTED", "APPROVED", "REJECTED"
ALL_STATUSES = (DRAFT, SUBMITTED, APPROVED, REJECTED)

# --- Roles -------------------------------------------------------------------
ROLE_CREATOR, ROLE_APPROVER = "creator", "approver"


class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True)
    username = Column(String(50), unique=True, nullable=False)
    full_name = Column(String(100), nullable=False)
    password_hash = Column(String(100), nullable=False)  # bcrypt hash, never the password
    # Two booleans instead of one "role" column, because lead1 is BOTH.
    is_creator = Column(Boolean, nullable=False, default=False)
    is_approver = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    def roles(self):
        r = []
        if self.is_creator:
            r.append(ROLE_CREATOR)
        if self.is_approver:
            r.append(ROLE_APPROVER)
        return r

    def to_dict(self):
        return {"id": self.id, "username": self.username, "full_name": self.full_name, "roles": self.roles()}


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    id = Column(Integer, primary_key=True)

    # Nullable because a draft made from an unreadable scan starts empty.
    # The DB still guarantees uniqueness of every non-empty PO number
    # (Postgres and SQLite both allow many NULLs in a UNIQUE column).
    po_number = Column(String(60), unique=True, nullable=True)
    po_date = Column(Date, nullable=True)
    vendor_name = Column(String(200), nullable=True)
    document_total_paise = Column(BigInteger, nullable=True)  # the total printed on the PO

    status = Column(String(20), nullable=False, default=DRAFT)
    created_by_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    # How the data got here: "manual", "text_layer" (Part 1), "ocr" (optional), ...
    extraction_method = Column(String(30), nullable=False, default="manual")

    # Where the original PDF lives in object storage (not on the server disk).
    pdf_key = Column(String(300), nullable=True)
    pdf_filename = Column(String(255), nullable=True)

    created_by = relationship("User")
    line_items = relationship(
        "LineItem", order_by="LineItem.position", cascade="all, delete-orphan", back_populates="po"
    )
    history = relationship("ActionHistory", order_by="ActionHistory.id", back_populates="po")

    __table_args__ = (
        CheckConstraint(f"status IN {ALL_STATUSES}", name="ck_po_status"),
    )


class LineItem(Base):
    __tablename__ = "line_items"
    id = Column(Integer, primary_key=True)
    po_id = Column(Integer, ForeignKey("purchase_orders.id", ondelete="CASCADE"), nullable=False)
    position = Column(Integer, nullable=False)  # keeps rows in the order they appear on the PDF
    sku = Column(String(60), nullable=True)
    description = Column(Text, nullable=True)
    # Quantity may be fractional (e.g. 12.5 kg), so it is an exact decimal, not a float.
    quantity = Column(Numeric(14, 3), nullable=True)
    unit_price_paise = Column(BigInteger, nullable=True)
    line_total_paise = Column(BigInteger, nullable=True)

    po = relationship("PurchaseOrder", back_populates="line_items")


class ActionHistory(Base):
    """Append-only audit log: who did what, when, with what remark."""
    __tablename__ = "action_history"
    id = Column(Integer, primary_key=True)
    po_id = Column(Integer, ForeignKey("purchase_orders.id"), nullable=False)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False)
    action = Column(String(20), nullable=False)  # CREATE, EDIT, SUBMIT, RESUBMIT, APPROVE, REJECT
    from_status = Column(String(20), nullable=True)
    to_status = Column(String(20), nullable=True)
    remark = Column(Text, nullable=True)  # e.g. the rejection reason
    # Set by the SERVER clock, never taken from the browser.
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)

    po = relationship("PurchaseOrder", back_populates="history")
    user = relationship("User")

    def to_dict(self):
        return {
            "id": self.id,
            "action": self.action,
            "from_status": self.from_status,
            "to_status": self.to_status,
            "remark": self.remark,
            "at": self.created_at.isoformat() if self.created_at else None,
            "by": {"username": self.user.username, "full_name": self.user.full_name} if self.user else None,
        }


# Postgres trigger that makes action_history truly append-only at the database level.
_APPEND_ONLY_SQL = """
CREATE OR REPLACE FUNCTION action_history_append_only() RETURNS trigger AS $$
BEGIN
  RAISE EXCEPTION 'action_history is append-only';
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_action_history_append_only ON action_history;
CREATE TRIGGER trg_action_history_append_only
  BEFORE UPDATE OR DELETE ON action_history
  FOR EACH ROW EXECUTE FUNCTION action_history_append_only();
"""


def init_engine(database_url: str):
    """Create the connection pool and the tables (if they don't exist yet)."""
    global engine
    kwargs = {"pool_pre_ping": True}  # re-checks idle connections (Neon/Supabase close them)
    if database_url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs.update(pool_size=5, max_overflow=5, pool_recycle=280)
    engine = create_engine(database_url, **kwargs)

    if database_url.startswith("sqlite"):
        # SQLite ignores foreign keys unless asked; turn them on for dev parity.
        @event.listens_for(engine, "connect")
        def _fk_on(dbapi_conn, _):
            dbapi_conn.execute("PRAGMA foreign_keys=ON")

    SessionLocal.configure(bind=engine)
    Base.metadata.create_all(engine)

    if engine.dialect.name == "postgresql":
        with engine.begin() as conn:
            conn.execute(text(_APPEND_ONLY_SQL))
            # Supabase auto-publishes tables in the "public" schema through its REST API.
            # Turning on Row Level Security with NO policies blocks that API completely,
            # while our app (which connects as the tables' owner) is unaffected.
            for table in Base.metadata.sorted_tables:
                conn.execute(text(f'ALTER TABLE "{table.name}" ENABLE ROW LEVEL SECURITY'))
    return engine
