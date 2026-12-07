"""Business policy constants: actions, escalation reason codes, ticket priority, SLA
and the staff playbook ("suggested next step"). Synthetic VoltMart policy for the PoC.
"""
from __future__ import annotations

ACTIONS = ["none", "track_order", "find_store", "check_stock", "contact_human"]

# reason code -> (label for customers/staff, priority)
REASONS: dict[str, tuple[str, str]] = {
    "none": ("No handover needed", "low"),
    "damaged_or_faulty": ("Damaged or faulty item", "high"),
    "wrong_or_missing_item": ("Wrong or missing item", "high"),
    "late_or_lost_delivery": ("Late or lost delivery", "high"),
    "refund_or_payment_dispute": ("Refund or payment problem", "high"),
    "order_change_or_cancel": ("Order change or cancellation request", "normal"),
    "account_security": ("Account security", "urgent"),
    "fraud_or_scam": ("Suspected scam or fraud", "urgent"),
    "product_safety": ("Product safety risk", "urgent"),
    "complaint": ("Complaint or dispute", "normal"),
    "customer_requested_human": ("Customer asked for a person", "normal"),
    "privacy_request": ("Privacy or personal-information request", "normal"),
    "vulnerable_customer": ("Customer may be vulnerable", "high"),
    "other": ("Needs a person to review", "normal"),
}
REASON_CODES = list(REASONS.keys())

PRIORITY_RANK = {"low": 0, "normal": 1, "high": 2, "urgent": 3}
# minutes to first staff response
SLA_MINUTES = {"urgent": 15, "high": 60, "normal": 240, "low": 1440}

NEXT_STEPS: dict[str, str] = {
    "damaged_or_faulty": "Ask for photos of the item and packaging, check the order date against the change-of-mind and ACL windows, then offer a replacement, repair or refund. Lodge a carrier damage claim if it arrived damaged.",
    "wrong_or_missing_item": "Confirm which item is wrong or missing against the order lines, arrange collection of the wrong item and dispatch the correct one (priority shipping).",
    "late_or_lost_delivery": "Check the carrier scan history; if no scan for 5+ business days open a lost-parcel investigation and offer a resend or refund.",
    "refund_or_payment_dispute": "Check the payment gateway for duplicate captures or pre-authorisations; confirm the refund reference and expected bank timeframe with the customer.",
    "order_change_or_cancel": "Check whether the order has been packed; if not, apply the change/cancellation in OMS and confirm by email. If packed, offer a return on arrival.",
    "account_security": "Do NOT ask for the password. Lock the account, trigger a password reset to the email on file and review recent orders for unauthorised activity.",
    "fraud_or_scam": "Treat as urgent: confirm VoltMart did not send the message/charge, refer to the scam-alert process, and flag the account for fraud review.",
    "product_safety": "Tell the customer to stop using and unplug the product immediately; check the recall register and arrange a safe return. Notify the product-safety lead.",
    "complaint": "Acknowledge within the SLA, review the transcript, and offer a resolution in line with the complaints policy and Australian Consumer Law.",
    "customer_requested_human": "Pick up the chat, review the transcript and cited FAQ, and resolve or route to the right team.",
    "privacy_request": "Verify identity through the standard process before discussing personal information; log the request with the privacy officer.",
    "vulnerable_customer": "Contact the customer personally, slow down, offer flexible options (extended return window, fee waivers) and follow the vulnerable-customer guideline.",
    "other": "Review the transcript and cited FAQ, then resolve or route to the right team.",
}

CUSTOMER_NEXT_STEPS: dict[str, str] = {
    "urgent": "A Customer Care specialist will pick this up as a priority — usually within 15 minutes during business hours.",
    "high": "A Customer Care specialist will contact you within 1 business hour.",
    "normal": "A Customer Care specialist will reply within 4 business hours.",
    "low": "Our team will follow up within 1 business day.",
}


def reason_label(code: str | None) -> str:
    return REASONS.get(code or "other", REASONS["other"])[0]


def priority_for(code: str | None, order_status: str | None = None) -> str:
    pr = REASONS.get(code or "other", REASONS["other"])[1]
    if pr == "low":
        pr = "normal"  # anything that reaches the queue is at least normal
    if order_status in ("lost_in_transit",) and PRIORITY_RANK[pr] < PRIORITY_RANK["high"]:
        pr = "high"
    return pr


def normalise_action(value) -> str:
    v = str(value or "none").strip().lower()
    return v if v in ACTIONS else "none"


def normalise_reason(value, escalate: bool) -> str:
    v = str(value or "").strip().lower().replace(" ", "_").replace("-", "_")
    if not escalate:
        return "none"
    if v in REASONS and v != "none":
        return v
    return "other"
