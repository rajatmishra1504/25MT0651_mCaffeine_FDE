"""
The PO API.

  GET    /api/pos                 list POs I'm allowed to see (?view=mine|queue|decided, ?q=, ?status=)
  POST   /api/pos                 create a DRAFT (JSON, or multipart with "data" JSON + optional "file" PDF)
  POST   /api/pos/extract         read a PO PDF and return the fields for the review form (nothing saved)
  POST   /api/pos/validate        run the checks without saving (live feedback while typing)
  GET    /api/pos/<id>            one PO + its checks + its action history
  PUT    /api/pos/<id>            edit (creator only, DRAFT/REJECTED only)
  POST   /api/pos/<id>/submit     DRAFT -> SUBMITTED, or REJECTED -> SUBMITTED (resubmit)
  POST   /api/pos/<id>/approve    SUBMITTED -> APPROVED  (approver, not the creator)
  POST   /api/pos/<id>/reject     SUBMITTED -> REJECTED  (approver, not the creator, reason required)
  GET    /api/pos/<id>/pdf        short-lived signed link to the original PDF

Every permission decision is delegated to permissions.py so all rules are in one place.
"""
import json
import logging

from flask import Blueprint, current_app, g, jsonify, request
from sqlalchemy import func, or_, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import selectinload

from .. import permissions as perm
from ..auth import login_required
from ..checks import paise_to_rupees_str, parse_po_payload, run_checks
from ..db import (APPROVED, DRAFT, REJECTED, SUBMITTED, ActionHistory, LineItem, PurchaseOrder,
                  SessionLocal, utcnow)
from ..errors import ApiError
from ..pdf_reader import extract_po
from ..storage import StorageError, get_storage, make_key

bp = Blueprint("pos", __name__, url_prefix="/api/pos")
log = logging.getLogger("po_tool.pos")

MAX_REASON_LEN = 1000


# ============================================================== helpers =====
def _duplicate_message(po_number: str) -> str:
    # Brief: say the number exists, WITHOUT revealing whose PO it is or what's in it.
    return f"PO number {po_number} already exists. If this is a re-sent or signed copy, it is already in the system."


def _po_number_taken(po_number: str, exclude_id: int = None) -> bool:
    if not po_number:
        return False
    q = SessionLocal.query(PurchaseOrder.id).filter(PurchaseOrder.po_number == po_number)
    if exclude_id:
        q = q.filter(PurchaseOrder.id != exclude_id)
    return SessionLocal.query(q.exists()).scalar()


def _stored_values(po: PurchaseOrder) -> dict:
    """The PO as already-parsed values, in the shape run_checks() expects."""
    return {
        "po_number": po.po_number,
        "po_date": po.po_date,
        "vendor_name": po.vendor_name,
        "document_total_paise": po.document_total_paise,
        "line_items": [{"sku": li.sku, "description": li.description, "quantity": li.quantity,
                        "unit_price_paise": li.unit_price_paise, "line_total_paise": li.line_total_paise}
                       for li in po.line_items],
    }


def _qty_str(q):
    if q is None:
        return None
    s = format(q.normalize(), "f")  # Decimal('500.000') -> '500'
    return s


def serialize_po(po: PurchaseOrder, detail: bool = False) -> dict:
    checks = run_checks(_stored_values(po))
    data = {
        "id": po.id,
        "po_number": po.po_number,
        "po_date": po.po_date.isoformat() if po.po_date else None,  # ISO; the UI shows DD-MM-YYYY
        "vendor_name": po.vendor_name,
        "document_total": paise_to_rupees_str(po.document_total_paise),
        "calculated_total": checks["calculated_total"],
        "totals_match": checks["totals_match"],
        "status": po.status,
        "extraction_method": po.extraction_method,
        "line_item_count": len(po.line_items),
        "created_by": {"username": po.created_by.username, "full_name": po.created_by.full_name},
        "created_at": po.created_at.isoformat(),
        "updated_at": po.updated_at.isoformat(),
        "has_pdf": bool(po.pdf_key),
        "pdf_filename": po.pdf_filename,
        "allowed": perm.allowed_actions(g.user, po),
    }
    if detail:
        data["line_items"] = [{
            "sku": li.sku, "description": li.description, "quantity": _qty_str(li.quantity),
            "unit_price": paise_to_rupees_str(li.unit_price_paise),
            "line_total": paise_to_rupees_str(li.line_total_paise),
        } for li in po.line_items]
        data["checks"] = checks
        data["history"] = [h.to_dict() for h in po.history]
    return data


def _read_payload_and_file():
    """Accept either a JSON body, or multipart form-data with a 'data' JSON field and an optional 'file'."""
    if request.content_type and request.content_type.startswith("multipart/form-data"):
        try:
            payload = json.loads(request.form.get("data") or "{}")
        except ValueError:
            raise ApiError(400, "The form data could not be read. Please try again.")
        upload = request.files.get("file")
        return payload, (upload if upload and upload.filename else None)
    return (request.get_json(silent=True) or {}), None


def _read_pdf(upload):
    """Check an uploaded file really is a PDF and not too big. Returns its bytes."""
    data = upload.read()
    if not data:
        raise ApiError(400, "The uploaded file is empty.", fields={"file": "Empty file"})
    if len(data) > 5 * 1024 * 1024:
        raise ApiError(413, "That file is too large. The limit is 5 MB.", fields={"file": "Max 5 MB"})
    # Don't trust the file name or the browser's content type: real PDFs start with "%PDF".
    if not data[:1024].lstrip().startswith(b"%PDF"):
        raise ApiError(400, "That file is not a PDF. Please upload the PO as a .pdf file.",
                       fields={"file": "Not a PDF"})
    return data


def _apply_values(po: PurchaseOrder, clean: dict):
    po.po_number = clean["po_number"]
    po.po_date = clean["po_date"]
    po.vendor_name = clean["vendor_name"]
    po.document_total_paise = clean["document_total_paise"]
    po.line_items.clear()
    for i, it in enumerate(clean["line_items"]):
        po.line_items.append(LineItem(position=i, **it))
    po.updated_at = utcnow()


def _record(po_id: int, action: str, from_status=None, to_status=None, remark=None):
    """Append one entry to the action history. There is no update/delete counterpart, by design."""
    SessionLocal.add(ActionHistory(po_id=po_id, user_id=g.user.id, action=action,
                                   from_status=from_status, to_status=to_status, remark=remark))


def _store_pdf(po: PurchaseOrder, upload, pdf_bytes: bytes):
    key = make_key(po.id, upload.filename)
    try:
        get_storage().upload(key, pdf_bytes)
    except (StorageError, OSError) as e:
        log.error("PDF upload failed for po=%s: %s", po.id, e)
        raise ApiError(502, "We couldn't save the PDF to file storage. Nothing was saved; please try again.",
                       code="storage_unavailable")
    po.pdf_key = key
    po.pdf_filename = (upload.filename or "document.pdf")[-255:]


def _commit_or_duplicate(po_number):
    """Commit; if the DATABASE's unique constraint fires, answer 409 with a safe message.

    The pre-check in the routes gives a nice early message, but only this catches
    two people saving the same PO number at the same moment.
    """
    try:
        SessionLocal.commit()
    except IntegrityError:
        SessionLocal.rollback()
        raise ApiError(409, _duplicate_message(po_number), code="duplicate_po",
                       fields={"po_number": "This PO number already exists"})


def _lock_po(po_id: int):
    """Re-read the PO with a row lock (SELECT ... FOR UPDATE on Postgres) so an
    edit can't race with a submit on the same PO."""
    # populate_existing(): overwrite the copy already in memory with the fresh, locked row.
    return (SessionLocal.query(PurchaseOrder).filter(PurchaseOrder.id == po_id)
            .with_for_update().populate_existing().one())


# =============================================================== routes =====
@bp.get("")
@login_required
def list_pos():
    user = g.user
    q = (SessionLocal.query(PurchaseOrder)
         .options(selectinload(PurchaseOrder.line_items), selectinload(PurchaseOrder.created_by))
         .filter(perm.visible_po_filter(user)))

    view = request.args.get("view", "all")
    if view == "mine":
        q = q.filter(PurchaseOrder.created_by_id == user.id)
    elif view == "queue":
        # The approver's "waiting for my decision" list.
        q = q.filter(PurchaseOrder.status == SUBMITTED)
    elif view == "decided":
        q = q.filter(PurchaseOrder.status.in_((APPROVED, REJECTED)))

    status = (request.args.get("status") or "").upper()
    if status in (DRAFT, SUBMITTED, APPROVED, REJECTED):
        q = q.filter(PurchaseOrder.status == status)

    term = (request.args.get("q") or "").strip()
    if term:
        like = f"%{term.lower()}%"
        q = q.filter(or_(func.lower(PurchaseOrder.po_number).like(like),
                         func.lower(PurchaseOrder.vendor_name).like(like)))

    pos = q.order_by(PurchaseOrder.updated_at.desc(), PurchaseOrder.id.desc()).limit(500).all()
    return jsonify({"items": [serialize_po(p) for p in pos]})


@bp.post("/validate")
@login_required
def validate_po():
    """Run every check without saving. The form calls this as the user types."""
    payload = request.get_json(silent=True) or {}
    clean, format_errors = parse_po_payload(payload)
    result = run_checks(clean)
    result["problems"] = {**result["problems"], **format_errors}
    exclude = payload.get("id") if isinstance(payload.get("id"), int) else None
    if _po_number_taken(clean["po_number"], exclude_id=exclude):
        result["problems"]["po_number"] = _duplicate_message(clean["po_number"])
    result["ok"] = not result["problems"]
    return jsonify(result)


@bp.post("/extract")
@login_required
def extract_pdf():
    """Part 1: read the uploaded PDF and return the fields to pre-fill the form.

    Nothing is saved here. The creator reviews/corrects the values, then "Save draft"
    sends them (and the same PDF) to POST /api/pos, where every check runs again.
    """
    perm.require_can_create(g.user)
    upload = request.files.get("file")
    if not upload or not upload.filename:
        raise ApiError(400, "Please choose a PDF file.", fields={"file": "No file chosen"})
    pdf_bytes = _read_pdf(upload)
    result = extract_po(pdf_bytes, allow_ocr=current_app.config["OCR_ENABLED"])
    log.info("PDF read file=%r readable=%s method=%s by=%s", upload.filename[:80], result["readable"],
             result["extraction_method"], g.user.username)

    if result["readable"]:
        # Run the same checks now, so problems are highlighted the moment the form fills in.
        clean, format_errors = parse_po_payload(result["fields"])
        checks = run_checks(clean)
        checks["problems"] = {**checks["problems"], **format_errors}
        if _po_number_taken(clean["po_number"]):
            checks["problems"]["po_number"] = _duplicate_message(clean["po_number"])
        checks["ok"] = not checks["problems"]
        result["checks"] = checks
    return jsonify(result)


@bp.post("")
@login_required
def create_po():
    perm.require_can_create(g.user)
    payload, upload = _read_payload_and_file()
    clean, format_errors = parse_po_payload(payload)
    if format_errors:
        raise ApiError(422, "Some values couldn't be read. Please fix the highlighted fields.", fields=format_errors)
    pdf_bytes = _read_pdf(upload) if upload else None
    if _po_number_taken(clean["po_number"]):
        raise ApiError(409, _duplicate_message(clean["po_number"]), code="duplicate_po",
                       fields={"po_number": "This PO number already exists"})

    method = payload.get("extraction_method")
    po = PurchaseOrder(status=DRAFT, created_by_id=g.user.id,
                       extraction_method=method if method in ("manual", "text_layer", "ocr") else "manual")
    _apply_values(po, clean)
    SessionLocal.add(po)
    try:
        SessionLocal.flush()  # get po.id (and hit the unique constraint early)
    except IntegrityError:
        SessionLocal.rollback()
        raise ApiError(409, _duplicate_message(clean["po_number"]), code="duplicate_po",
                       fields={"po_number": "This PO number already exists"})
    if upload:
        _store_pdf(po, upload, pdf_bytes)
    _record(po.id, "CREATE", None, DRAFT, f"Attached {po.pdf_filename}" if upload else None)
    _commit_or_duplicate(clean["po_number"])
    log.info("PO created id=%s number=%s by=%s", po.id, po.po_number, g.user.username)
    return jsonify(serialize_po(po, detail=True)), 201


@bp.get("/<int:po_id>")
@login_required
def get_po(po_id):
    po = perm.get_visible_po_or_404(g.user, po_id)
    return jsonify(serialize_po(po, detail=True))


@bp.put("/<int:po_id>")
@login_required
def update_po(po_id):
    perm.get_visible_po_or_404(g.user, po_id)  # 404 first: never reveal someone else's PO
    po = _lock_po(po_id)
    perm.require_can_edit(g.user, po)

    payload, upload = _read_payload_and_file()
    clean, format_errors = parse_po_payload(payload)
    if format_errors:
        raise ApiError(422, "Some values couldn't be read. Please fix the highlighted fields.", fields=format_errors)
    pdf_bytes = _read_pdf(upload) if upload else None
    if _po_number_taken(clean["po_number"], exclude_id=po.id):
        raise ApiError(409, _duplicate_message(clean["po_number"]), code="duplicate_po",
                       fields={"po_number": "This PO number already exists"})

    _apply_values(po, clean)
    if upload:
        _store_pdf(po, upload, pdf_bytes)
    _record(po.id, "EDIT", po.status, po.status, f"Replaced PDF with {po.pdf_filename}" if upload else None)
    _commit_or_duplicate(clean["po_number"])
    return jsonify(serialize_po(po, detail=True))


@bp.post("/<int:po_id>/submit")
@login_required
def submit_po(po_id):
    perm.get_visible_po_or_404(g.user, po_id)
    po = _lock_po(po_id)
    perm.require_can_submit(g.user, po)

    # Checks run again here, on what is stored in the database, whatever the browser claims.
    result = run_checks(_stored_values(po))
    if not result["ok"]:
        raise ApiError(422, "This PO can't be submitted yet. Please fix the highlighted fields.",
                       code="checks_failed", fields=result["problems"])

    from_status = po.status
    # Conditional update: only succeeds if the PO is STILL in an editable state.
    res = SessionLocal.execute(
        update(PurchaseOrder)
        .where(PurchaseOrder.id == po.id, PurchaseOrder.created_by_id == g.user.id,
               PurchaseOrder.status.in_(perm.EDITABLE_STATUSES))
        .values(status=SUBMITTED, updated_at=utcnow()))
    if res.rowcount != 1:
        SessionLocal.rollback()
        raise ApiError(409, "This PO changed while you were working. Please reload the page.", code="conflict")
    _record(po.id, "SUBMIT" if from_status == DRAFT else "RESUBMIT", from_status, SUBMITTED,
            (request.get_json(silent=True) or {}).get("remark") or None)
    SessionLocal.commit()
    SessionLocal.refresh(po)
    log.info("PO submitted id=%s by=%s", po.id, g.user.username)
    return jsonify(serialize_po(po, detail=True))


def _decide(po_id: int, new_status: str, action: str, remark):
    """Shared approve/reject logic.

    The UPDATE is atomic: "set status=X WHERE id=? AND status='SUBMITTED' AND
    created_by != me". If two approvers click at the same moment, the database
    lets exactly one of them change the row; the other gets 0 rows updated and
    a 409. This also re-enforces 'not your own PO' at the database level.
    """
    po = perm.get_visible_po_or_404(g.user, po_id)
    perm.require_can_decide(g.user, po)  # friendly 403/409 messages for the normal case

    res = SessionLocal.execute(
        update(PurchaseOrder)
        .where(PurchaseOrder.id == po_id, PurchaseOrder.status == SUBMITTED,
               PurchaseOrder.created_by_id != g.user.id)
        .values(status=new_status, updated_at=utcnow()))
    if res.rowcount != 1:
        SessionLocal.rollback()
        SessionLocal.expire_all()
        current = SessionLocal.get(PurchaseOrder, po_id)
        raise ApiError(409, f"This PO has already been decided (it is now {current.status}). "
                            f"Please reload the page.", code="already_decided")
    _record(po_id, action, SUBMITTED, new_status, remark)
    SessionLocal.commit()
    SessionLocal.refresh(po)
    log.info("PO %s id=%s by=%s", action, po_id, g.user.username)
    return jsonify(serialize_po(po, detail=True))


@bp.post("/<int:po_id>/approve")
@login_required
def approve_po(po_id):
    remark = ((request.get_json(silent=True) or {}).get("remark") or "").strip()[:MAX_REASON_LEN] or None
    return _decide(po_id, APPROVED, "APPROVE", remark)


@bp.post("/<int:po_id>/reject")
@login_required
def reject_po(po_id):
    reason = (request.get_json(silent=True) or {}).get("reason")
    reason = reason.strip() if isinstance(reason, str) else ""
    # Rule 6: a rejection must include a non-empty reason. Check permissions first so a
    # non-approver gets 403 (not "reason required"), then the reason.
    po = perm.get_visible_po_or_404(g.user, po_id)
    perm.require_can_decide(g.user, po)
    if not reason:
        raise ApiError(400, "Please give a reason for the rejection, so the creator knows what to fix.",
                       code="reason_required", fields={"reason": "A reason is required"})
    return _decide(po_id, REJECTED, "REJECT", reason[:MAX_REASON_LEN])


@bp.get("/<int:po_id>/pdf")
@login_required
def po_pdf(po_id):
    po = perm.get_visible_po_or_404(g.user, po_id)
    if not po.pdf_key:
        raise ApiError(404, "No PDF is attached to this PO.")
    try:
        url = get_storage().signed_url(po.pdf_key)
    except StorageError:
        raise ApiError(502, "File storage isn't responding. Please try again in a minute.",
                       code="storage_unavailable")
    return jsonify({"url": url, "filename": po.pdf_filename})
