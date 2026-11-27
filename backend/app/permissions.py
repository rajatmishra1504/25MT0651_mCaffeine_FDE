"""
EVERY authorization rule lives in this file.

The UI hides buttons too, but that is only for convenience. These functions
run on the server for every request, so the rules hold even when someone calls
the API directly with curl or Postman.

Map to the brief (section 3, "Rules the server must enforce"):
  Rule 1  no valid login -> 401 ............. auth.login_required (decorator)
  Rule 2  only Approvers approve/reject -> 403  require_can_decide()
  Rule 3  nobody decides their own PO -> 403 .. require_can_decide()
  Rule 4  creators only see/edit their own,
          edit only in DRAFT/REJECTED ........ can_view(), require_can_edit(), require_can_submit()
  Rule 5  only SUBMITTED can be decided,
          second approve -> 409 .............. require_can_decide() + atomic UPDATE in po_routes
  Rule 6  rejection needs a reason -> 400 .... po_routes.reject_po
  Rule 7  approvers see SUBMITTED from all
          creators and never edit contents .. visible_po_filter(), require_can_edit()

Our 403-vs-404 choice:
  If you are not allowed to SEE a PO at all (someone else's PO), we answer 404
  "PO not found", exactly as if it didn't exist. A 403 would confirm that a PO
  with that id exists, which leaks information (ids are sequential, so anyone
  could count another team's POs). If you CAN see the PO but not do the action
  (e.g. an approver trying to approve their own PO, or a creator editing a
  SUBMITTED PO) we answer 403 / 409 with a clear reason, because hiding it
  would only confuse an honest user.
"""
from sqlalchemy import or_

from .db import APPROVED, DRAFT, REJECTED, SUBMITTED, PurchaseOrder, SessionLocal, User
from .errors import ApiError

# A creator may change a PO only in these states (brief: "edit only while DRAFT or REJECTED").
EDITABLE_STATUSES = (DRAFT, REJECTED)
# Approvers can open these (a DRAFT is private to its creator until submitted).
APPROVER_VISIBLE_STATUSES = (SUBMITTED, APPROVED, REJECTED)


def visible_po_filter(user: User):
    """SQL condition for "POs this user is allowed to see".

    - Creator: only POs they created (any status).
    - Approver: every PO that has been submitted at least once
      (SUBMITTED, APPROVED, REJECTED), from all creators.
    - lead1 (both roles): the union of the two.
    """
    conditions = []
    if user.is_creator:
        conditions.append(PurchaseOrder.created_by_id == user.id)
    if user.is_approver:
        conditions.append(PurchaseOrder.status.in_(APPROVER_VISIBLE_STATUSES))
    if not conditions:
        # A user with no roles sees nothing. `false` written as an impossible condition.
        return PurchaseOrder.id < 0
    return or_(*conditions)


def can_view(user: User, po: PurchaseOrder) -> bool:
    if user.is_creator and po.created_by_id == user.id:
        return True
    if user.is_approver and po.status in APPROVER_VISIBLE_STATUSES:
        return True
    return False


def get_visible_po_or_404(user: User, po_id: int) -> PurchaseOrder:
    """Load a PO, but pretend it doesn't exist if the user may not see it (404, see note above)."""
    po = SessionLocal.get(PurchaseOrder, po_id)
    if po is None or not can_view(user, po):
        raise ApiError(404, "PO not found.")
    return po


def require_can_create(user: User):
    if not user.is_creator:
        raise ApiError(403, "Only users with the Creator role can raise POs.")


def require_can_edit(user: User, po: PurchaseOrder):
    """Only the PO's own creator, and only while DRAFT or REJECTED. Approvers never edit contents."""
    if po.created_by_id != user.id:
        raise ApiError(403, "Only the person who created this PO can change it.")
    if po.status not in EDITABLE_STATUSES:
        raise ApiError(409, f"This PO is {po.status} and is locked. It can only be edited while it is "
                            f"DRAFT or REJECTED.", code="locked")


def require_can_submit(user: User, po: PurchaseOrder):
    """DRAFT -> SUBMITTED (submit) or REJECTED -> SUBMITTED (resubmit), by the creator only."""
    if po.created_by_id != user.id:
        raise ApiError(403, "Only the person who created this PO can submit it.")
    if po.status not in EDITABLE_STATUSES:
        raise ApiError(409, f"This PO is already {po.status}, so it can't be submitted again.", code="wrong_status")


def require_can_decide(user: User, po: PurchaseOrder):
    """Approve or reject: must be an Approver, must not be the creator, PO must be SUBMITTED."""
    if not user.is_approver:
        raise ApiError(403, "Only Approvers can approve or reject POs.")
    if po.created_by_id == user.id:
        # Applies to lead1 too: having both roles never lets you decide your own PO.
        raise ApiError(403, "You created this PO, so you can't approve or reject it. "
                            "Another approver must decide.", code="own_po")
    if po.status != SUBMITTED:
        raise ApiError(409, f"This PO is {po.status}. Only SUBMITTED POs can be approved or rejected.",
                       code="wrong_status")


def allowed_actions(user: User, po: PurchaseOrder) -> dict:
    """What the UI should offer. The server re-checks every one of these on the actual request."""
    is_owner = po.created_by_id == user.id
    return {
        "edit": is_owner and po.status in EDITABLE_STATUSES,
        "submit": is_owner and po.status in EDITABLE_STATUSES,
        "approve": user.is_approver and not is_owner and po.status == SUBMITTED,
        "reject": user.is_approver and not is_owner and po.status == SUBMITTED,
        "is_owner": is_owner,
    }
