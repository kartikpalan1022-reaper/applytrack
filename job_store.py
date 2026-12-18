"""Persistent state and merge logic for the job tracker."""

from __future__ import annotations

import copy
import hashlib
import json
import os
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path

from job_parser import norm_key, norm_space
from seed_jobs import SEED_JOBS

ACTIVE_STATUSES = {"applied", "viewed", "interview"}
CLOSED_STATUSES = {"rejected", "expired"}
ALL_STATUSES = ("applied", "viewed", "interview", "offer", "rejected", "expired")
STATE_LOCK = threading.RLock()
PREFERRED_LINK_PARTS = (
    "wellfound.com/jobs/applications/",
    "linkedin.com/jobs/view/",
    "successfactors.com",
    "amazon.jobs/en/jobs/",
    "jobs.siemens.com",
)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def is_placeholder_role(role: str) -> bool:
    low = (role or "").strip().lower()
    return (not low) or low.startswith("role not stated") or low in {"multiple roles", "unknown role"}


def _new_state() -> dict:
    stamp = now_iso()
    jobs = copy.deepcopy(SEED_JOBS)
    for item in jobs:
        item.setdefault("extraRoles", "")
        item.setdefault("notes", "")
        item["events"] = sorted(item.get("events", []), key=lambda event: event.get("at", ""))
        if not item.get("emailUrl"):
            item["emailUrl"] = item.get("verifyUrl", "")
        if not item.get("verifyUrl"):
            item["verifyUrl"] = item.get("emailUrl", "")
    seed_ids = []
    for item in jobs:
        for event in item.get("events", []):
            msg_id = event.get("messageId")
            if msg_id and msg_id not in seed_ids:
                seed_ids.append(msg_id)
    return {
        "meta": {
            "seededAt": stamp,
            "lastSyncAt": stamp,
            "lastSyncStatus": "seeded",
            "lastSyncMessage": "Mailbox snapshot imported from your connected Gmail.",
            "lastSyncCount": 0,
            "processedMessageIds": seed_ids,
        },
        "jobs": jobs,
    }


def load_state(path: str | os.PathLike = "data/jobs.json") -> dict:
    target = Path(path)
    if target.exists():
        with target.open("r", encoding="utf-8") as handle:
            state = json.load(handle)
        state.setdefault("jobs", [])
        state.setdefault("meta", {})
        state["meta"].setdefault("processedMessageIds", [])
        return state
    state = _new_state()
    save_state(state, target)
    return state


def save_state(state: dict, path: str | os.PathLike = "data/jobs.json") -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(prefix="jobs-", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False, indent=2)
        os.replace(temp_name, target)
    finally:
        if os.path.exists(temp_name):
            try:
                os.remove(temp_name)
            except OSError:
                pass


def _event_from_action(action: dict) -> dict:
    event = {
        "at": action.get("updatedAt") or action.get("appliedAt") or now_iso(),
        "type": action.get("eventType") or action.get("status") or "applied",
        "title": action.get("eventTitle") or "Application update",
        "detail": norm_space(action.get("detail") or ""),
    }
    if action.get("messageId"):
        event["messageId"] = str(action["messageId"])
    if action.get("verifyUrl"):
        event["url"] = action["verifyUrl"]
    return event


def _append_event(job: dict, event: dict) -> bool:
    events = job.setdefault("events", [])
    for existing in events:
        same_time_type = existing.get("at") == event.get("at") and existing.get("type") == event.get("type")
        if not same_time_type:
            continue
        old_id = existing.get("messageId") or ""
        new_id = event.get("messageId") or ""
        if not old_id or not new_id or old_id == new_id:
            # Keep the richer title/detail if the existing event was auto-seeded.
            if len(event.get("detail", "")) > len(existing.get("detail", "")):
                existing["detail"] = event["detail"]
            if event.get("messageId") and not existing.get("messageId"):
                existing["messageId"] = event["messageId"]
            return False
    events.append(event)
    events.sort(key=lambda entry: entry.get("at", ""))
    job["events"] = events[-40:]
    return True


def _prefer_link(current: str, proposed: str) -> str:
    proposed = (proposed or "").strip()
    if not proposed:
        return current or ""
    current = (current or "").strip()
    if not current:
        return proposed
    if any(part in proposed for part in PREFERRED_LINK_PARTS) and not any(
        part in current for part in PREFERRED_LINK_PARTS
    ):
        return proposed
    return current


def _find_jobs(state: dict, company: str) -> list[dict]:
    key = norm_key(company)
    if not key:
        return []
    return [item for item in state["jobs"] if norm_key(item.get("company", "")) == key]


def _role_base_key(role: str) -> str:
    """Role key without parenthetical req IDs such as "(529345)"."""
    import re

    return norm_key(re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", role or ""))


def _find_job(state: dict, action: dict):
    company = action.get("company", "")
    role = action.get("role", "")
    candidates = _find_jobs(state, company)
    if not candidates:
        return None
    placeholders = [item for item in candidates if is_placeholder_role(item.get("role", ""))]
    if not is_placeholder_role(role):
        role_key = norm_key(role)
        role_base = _role_base_key(role)
        for item in candidates:
            if norm_key(item.get("role", "")) == role_key:
                return item
            if role_base and _role_base_key(item.get("role", "")) == role_base:
                return item
        if placeholders:
            return sorted(placeholders, key=lambda item: item.get("updatedAt") or "", reverse=True)[0]
        # A different named role at a company is a separate application, even
        # when only one role is tracked so far. Avoid folding it into another record.
        return None

    if action.get("action") == "application":
        if len(candidates) == 1:
            return candidates[0]
        if placeholders:
            return sorted(placeholders, key=lambda item: item.get("updatedAt") or "", reverse=True)[0]
        open_roles = [item for item in candidates if item.get("status") not in CLOSED_STATUSES]
        pool = open_roles or candidates
        return sorted(pool, key=lambda item: item.get("updatedAt") or item.get("appliedAt") or "", reverse=True)[0]

    # Role-less status updates: prefer an open application, newest first. If the
    # only matches are closed, allow the caller to append the timeline event.
    open_candidates = [item for item in candidates if item.get("status") in {"applied", "viewed"}]
    pool = open_candidates or candidates
    return sorted(pool, key=lambda item: item.get("updatedAt") or item.get("appliedAt") or "", reverse=True)[0]


def _new_job_id(state: dict, company: str, role: str) -> str:
    base = "job-" + hashlib.sha1(f"{norm_key(company)}|{norm_key(role)}".encode("utf-8")).hexdigest()[:10]
    existing = {item.get("id") for item in state["jobs"]}
    candidate = base
    counter = 2
    while candidate in existing:
        candidate = f"{base}-{counter}"
        counter += 1
    return candidate


def apply_action(state: dict, action: dict) -> dict:
    """Apply one parser action to state.

    Returns {"outcome": "created"|"updated"|"unchanged", "jobId": ...}.
    """
    company = norm_space(action.get("company") or "")
    if not company:
        return {"outcome": "unchanged", "jobId": ""}
    action = dict(action)
    action["company"] = company
    action["role"] = norm_space(action.get("role") or "")
    at = action.get("updatedAt") or action.get("appliedAt") or now_iso()
    status = action.get("status") or "applied"
    if status not in ALL_STATUSES:
        status = "applied"
    kind = action.get("action") or ("application" if status == "applied" else "status")
    event = _event_from_action(action)
    job = _find_job(state, action)
    created = False

    if job is None:
        role = action.get("role") or "Role not stated in email"
        verify_url = _prefer_link(action.get("emailUrl", ""), action.get("verifyUrl", ""))
        job = {
            "id": action.get("id") or _new_job_id(state, company, role),
            "company": company,
            "role": role,
            "status": status,
            "appliedAt": action.get("appliedAt") or (at if status == "applied" else None),
            "updatedAt": at,
            "source": action.get("source") or "Email",
            "location": action.get("location") or "",
            "verifyUrl": verify_url or action.get("emailUrl", ""),
            "emailUrl": action.get("emailUrl") or verify_url,
            "notes": action.get("detail") or "",
            "extraRoles": action.get("extraRoles") or "",
            "events": [],
        }
        if event.get("url") and not job["verifyUrl"]:
            job["verifyUrl"] = event["url"]
        _append_event(job, event)
        state["jobs"].append(job)
        return {"outcome": "created", "jobId": job["id"]}

    changed = False
    previous_updated = job.get("updatedAt") or job.get("appliedAt") or ""

    # Do not let an old acknowledgement overwrite a newer status. This makes
    # overlapping mailbox sync windows safe.
    is_stale = bool(previous_updated and at < previous_updated)
    if is_stale:
        if _append_event(job, event):
            changed = True
        return {"outcome": "updated" if changed else "unchanged", "jobId": job["id"]}

    old_status = job.get("status")
    # For an application event, a newer submission always moves the job back to
    # Applied. For a status event the newest parsed status wins.
    if kind == "application":
        new_status = "applied"
        job["appliedAt"] = action.get("appliedAt") or at
    else:
        new_status = status

    if old_status != new_status:
        job["status"] = new_status
        changed = True

    if at != job.get("updatedAt"):
        job["updatedAt"] = at
        changed = True

    # Fill in missing details without erasing richer seed data.
    if action.get("source") and (not job.get("source") or job.get("source") == "Email"):
        if job.get("source") != action["source"]:
            job["source"] = action["source"]
            changed = True
    if is_placeholder_role(job.get("role", "")) and not is_placeholder_role(action.get("role", "")):
        job["role"] = action["role"]
        changed = True
    if action.get("location") and not job.get("location"):
        job["location"] = action["location"]
        changed = True
    if action.get("extraRoles") and not job.get("extraRoles"):
        job["extraRoles"] = action["extraRoles"]
        changed = True
    if action.get("detail") and action.get("detail") != job.get("notes"):
        job["notes"] = action["detail"]
        changed = True
    proposed_link = action.get("verifyUrl") or ""
    better_link = _prefer_link(job.get("verifyUrl", ""), proposed_link)
    if better_link and better_link != job.get("verifyUrl"):
        job["verifyUrl"] = better_link
        changed = True
    if not job.get("emailUrl") and action.get("emailUrl"):
        job["emailUrl"] = action["emailUrl"]
        changed = True
    elif action.get("emailUrl") and kind == "application":
        job["emailUrl"] = action["emailUrl"]
    elif action.get("emailUrl") and not job.get("emailUrl"):
        job["emailUrl"] = action["emailUrl"]

    if _append_event(job, event):
        changed = True
    return {"outcome": "updated" if changed else "unchanged", "jobId": job["id"]}


def add_manual_job(state: dict, payload: dict) -> dict:
    company = norm_space(payload.get("company") or "")
    role = norm_space(payload.get("role") or "") or "Role not stated"
    if not company:
        raise ValueError("Company is required.")
    url = (payload.get("verifyUrl") or "").strip()
    if url and not url.lower().startswith(("http://", "https://")):
        raise ValueError("Verification link must start with http:// or https://.")
    stamp = now_iso()
    status = payload.get("status") if payload.get("status") in ALL_STATUSES else "applied"
    applied_at = payload.get("appliedAt") or stamp
    if len(applied_at) == 10:
        applied_at = applied_at + "T12:00:00Z"
    action = {
        "action": "application" if status == "applied" else "status",
        "company": company,
        "role": role,
        "status": status,
        "appliedAt": applied_at,
        "updatedAt": stamp,
        "source": norm_space(payload.get("source") or "Added manually"),
        "location": norm_space(payload.get("location") or ""),
        "verifyUrl": url,
        "emailUrl": url,
        "eventType": status,
        "eventTitle": "Application added" if status == "applied" else "Status updated",
        "detail": norm_space(payload.get("notes") or "Added manually to the tracker."),
        "messageId": f"manual-{stamp}-{os.urandom(3).hex()}",
    }
    result = apply_action(state, action)
    return {"outcome": result["outcome"], "jobId": result["jobId"]}


def public_state(state: dict, *, mail_configured: bool, interval_seconds: int, account: str) -> dict:
    meta = state.get("meta", {})
    jobs = sorted(
        state.get("jobs", []),
        key=lambda item: item.get("updatedAt") or item.get("appliedAt") or "",
        reverse=True,
    )
    display_jobs = []
    for item in jobs:
        public = {key: value for key, value in item.items() if key != "events"}
        public["events"] = sorted(item.get("events", []), key=lambda event: event.get("at", ""), reverse=True)
        display_jobs.append(public)
    return {
        "jobs": display_jobs,
        "meta": {
            "seededAt": meta.get("seededAt", ""),
            "lastSyncAt": meta.get("lastSyncAt", ""),
            "lastSyncStatus": meta.get("lastSyncStatus", "seeded"),
            "lastSyncMessage": meta.get("lastSyncMessage", ""),
            "lastSyncCount": meta.get("lastSyncCount", 0),
            "mailConfigured": bool(mail_configured),
            "intervalSeconds": int(interval_seconds),
            "account": account,
        },
    }
