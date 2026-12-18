"""Gmail IMAP sync for the job tracker.

Uses a Gmail app password (not your normal password). The mailbox is opened
read-only, so sync never marks mail as read, moves it, or deletes it.
"""

from __future__ import annotations

import email
import imaplib
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from email import policy
from email.utils import parsedate_to_datetime

from job_parser import email_url_for, html_to_text, parse_email, to_iso
from job_store import STATE_LOCK, apply_action, load_state, now_iso, save_state

DEFAULT_HOST = "imap.gmail.com"
DEFAULT_MAILBOX = '"[Gmail]/All Mail"'
DEFAULT_LOOKBACK_DAYS = 7
DEFAULT_INTERVAL = 120
OVERLAP_MINUTES = 10
MAX_FETCH = 150

GMAIL_QUERY = (
    "newer_than:{days}d "
    "(job OR application OR applied OR interview OR offer OR hiring OR recruiter OR position) "
    "-category:promotions -category:social -in:spam -in:trash"
)


# --------------------------------------------------------------------------- config
def load_env(path: str = ".env") -> None:
    """Load KEY=VALUE pairs without overriding variables already in the environment."""
    if not os.path.exists(path):
        return
    try:
        with open(path, "r", encoding="utf-8") as handle:
            for raw_line in handle:
                line = raw_line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                key = key.strip()
                value = value.strip().strip('"').strip("'")
                # Keep real environment values, but let .env fill blanks
                # (for example a copied template with an empty password).
                if key and (key not in os.environ or not os.environ.get(key)):
                    os.environ[key] = value
    except OSError:
        pass


def _int_env(name: str, default: int, minimum: int = 15) -> int:
    try:
        value = int(str(os.environ.get(name, default)).strip())
    except ValueError:
        return default
    return max(minimum, value)


def get_mail_config() -> dict:
    # Reload the project .env so saving credentials works without a restart.
    load_env(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".env"))
    user = (os.environ.get("GMAIL_USER") or "").strip()
    password = (os.environ.get("GMAIL_APP_PASSWORD") or "").replace(" ", "").strip()
    host = (os.environ.get("GMAIL_IMAP_HOST") or DEFAULT_HOST).strip()
    mailbox = (os.environ.get("GMAIL_MAILBOX") or DEFAULT_MAILBOX).strip()
    if mailbox and not mailbox.startswith('"'):
        mailbox = '"' + mailbox + '"'
    return {
        "user": user,
        "password": password,
        "host": host,
        "mailbox": mailbox,
        "interval": _int_env("SYNC_INTERVAL_SECONDS", DEFAULT_INTERVAL, 20),
        "lookback_days": _int_env("GMAIL_LOOKBACK_DAYS", DEFAULT_LOOKBACK_DAYS, 1),
        "configured": bool(user and password),
    }


# --------------------------------------------------------------------------- message parsing
def _decode_part(part) -> str:
    try:
        content = part.get_content()
        if isinstance(content, bytes):
            return content.decode(part.get_content_charset() or "utf-8", errors="replace")
        return str(content or "")
    except Exception:
        try:
            raw = part.get_payload(decode=True) or b""
            return raw.decode(part.get_content_charset() or "utf-8", errors="replace")
        except Exception:
            return ""


def message_from_rfc822(raw: bytes, uid: str, owner_email: str = "") -> dict:
    msg = email.message_from_bytes(raw, policy=policy.default)
    from_header = str(msg.get("From") or "")
    to_header = str(msg.get("To") or "")
    subject = str(msg.get("Subject") or "")
    msg_id = str(msg.get("Message-ID") or "").strip().strip("<>")
    if not msg_id:
        msg_id = f"imap-{uid}-{int(datetime.now(timezone.utc).timestamp())}"

    try:
        dt = parsedate_to_datetime(str(msg.get("Date") or ""))
        if dt and dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        date_iso = to_iso(dt) if dt else now_iso()
    except Exception:
        date_iso = now_iso()

    plain_parts: list[str] = []
    html_parts: list[str] = []
    links: list[str] = []

    if msg.is_multipart():
        for part in msg.walk():
            if part.is_multipart():
                continue
            disposition = (part.get_content_disposition() or "").lower()
            if disposition == "attachment":
                continue
            ctype = (part.get_content_type() or "").lower()
            if ctype == "text/plain":
                decoded = _decode_part(part)
                if decoded.strip():
                    plain_parts.append(decoded)
            elif ctype == "text/html":
                decoded = _decode_part(part)
                if decoded.strip():
                    html_parts.append(decoded)
    else:
        ctype = (msg.get_content_type() or "").lower()
        decoded = _decode_part(msg)
        if ctype == "text/html":
            html_parts.append(decoded)
        else:
            plain_parts.append(decoded)

    html_raw = "\n".join(html_parts)
    links = re.findall(r'href=["\']([^"\']+)["\']', html_raw, flags=re.I)
    text = "\n".join(plain_parts).strip()
    if not text and html_raw:
        text = html_to_text(html_raw)

    return {
        "messageId": msg_id,
        "from": from_header,
        "to": to_header,
        "subject": subject,
        "date": date_iso,
        "text": text,
        "html": html_raw,
        "links": links,
        "emailUrl": email_url_for(msg_id),
        "uid": str(uid),
        "labels": (),
    }


# --------------------------------------------------------------------------- IMAP
def fetch_messages(config: dict, cutoff_utc: datetime, limit: int = MAX_FETCH) -> list[dict]:
    """Fetch recent job-related mail over a read-only IMAP connection."""
    client = imaplib.IMAP4_SSL(config["host"], 993, timeout=35)
    try:
        client.login(config["user"], config["password"])
        typ, _ = client.select(config["mailbox"], readonly=True)
        if typ != "OK":
            raise RuntimeError("Could not open the Gmail mailbox.")
        query = GMAIL_QUERY.format(days=config["lookback_days"])
        typ, data = client.uid("search", None, "X-GM-RAW", f'"{query}"')
        if typ != "OK":
            raise RuntimeError("Gmail search failed.")
        raw_ids = data[0].split() if data and data[0] else []
        uids = [item.decode("ascii", errors="ignore") for item in raw_ids][-limit:]
        messages: list[dict] = []
        for uid in uids:
            typ, fetched = client.uid("fetch", uid, "(BODY.PEEK[])")
            if typ != "OK" or not fetched:
                continue
            raw = b""
            for chunk in fetched:
                if isinstance(chunk, tuple) and len(chunk) >= 2 and isinstance(chunk[1], (bytes, bytearray)):
                    raw = bytes(chunk[1])
                    break
            if not raw:
                continue
            try:
                message = message_from_rfc822(raw, uid, config["user"])
            except Exception:
                continue
            # Keep the fetch window tight even if Gmail returns an older hit.
            if message.get("date"):
                try:
                    msg_dt = datetime.fromisoformat(message["date"].replace("Z", "+00:00"))
                    if msg_dt < cutoff_utc:
                        continue
                except ValueError:
                    pass
            messages.append(message)
        messages.sort(key=lambda item: item.get("date") or "")
        return messages
    finally:
        try:
            client.logout()
        except Exception:
            pass


# --------------------------------------------------------------------------- sync
def run_sync(state_path: str = "data/jobs.json", lock: threading.RLock | None = None) -> dict:
    """Check Gmail and merge new application mail into the tracker."""
    lock = lock or STATE_LOCK
    config = get_mail_config()
    if not config["configured"]:
        return {
            "ok": False,
            "configured": False,
            "message": "Auto-sync is not connected yet. Add GMAIL_USER and GMAIL_APP_PASSWORD to .env, then click Sync.",
            "created": 0,
            "updated": 0,
            "checked": 0,
        }

    with lock:
        state = load_state(state_path)
        meta = state.setdefault("meta", {})
        processed = list(meta.get("processedMessageIds") or [])
        processed_set = set(processed)
        now = datetime.now(timezone.utc)
        last_sync = meta.get("lastSyncAt") or ""
        try:
            last_dt = datetime.fromisoformat(last_sync.replace("Z", "+00:00"))
        except ValueError:
            last_dt = None
        # Keep a small overlap so mail landing during a sync is not missed.
        lookback_cutoff = now - timedelta(days=config["lookback_days"])
        overlap_cutoff = (last_dt - timedelta(minutes=OVERLAP_MINUTES)) if last_dt else lookback_cutoff
        cutoff = lookback_cutoff if meta.get("lastSyncStatus") in {"seeded", "not_configured", None, ""} else max(lookback_cutoff, overlap_cutoff)

        try:
            messages = fetch_messages(config, cutoff)
        except imaplib.IMAP4.error:
            message = "Gmail login failed. Check GMAIL_USER and the app password in .env."
            meta.update(
                {
                    "lastSyncStatus": "error",
                    "lastSyncMessage": message,
                    "lastSyncCount": 0,
                    "lastSyncAttemptAt": now_iso(),
                }
            )
            save_state(state, state_path)
            return {"ok": False, "configured": True, "message": message, "created": 0, "updated": 0, "checked": 0}
        except Exception as exc:
            name = type(exc).__name__
            message = f"Could not reach Gmail ({name}). The tracker kept its existing data."
            meta.update(
                {
                    "lastSyncStatus": "error",
                    "lastSyncMessage": message,
                    "lastSyncCount": 0,
                    "lastSyncAttemptAt": now_iso(),
                }
            )
            save_state(state, state_path)
            return {"ok": False, "configured": True, "message": message, "created": 0, "updated": 0, "checked": 0}

        created = 0
        updated = 0
        checked = 0
        for message in messages:
            msg_id = str(message.get("messageId") or "")
            if not msg_id or msg_id in processed_set:
                continue
            try:
                actions = parse_email(message, owner_email=config["user"])
            except Exception:
                actions = []
            checked += 1
            for action in actions:
                result = apply_action(state, action)
                if result["outcome"] == "created":
                    created += 1
                elif result["outcome"] == "updated":
                    updated += 1
            processed.append(msg_id)
            processed_set.add(msg_id)

        meta["processedMessageIds"] = processed[-1500:]
        meta["lastSyncAt"] = now_iso()
        meta["lastSyncStatus"] = "ok"
        meta["lastSyncCount"] = created + updated
        meta["lastSyncAttemptAt"] = meta["lastSyncAt"]
        if created or updated:
            parts = []
            if created:
                parts.append(f"{created} new application{'s' if created != 1 else ''}")
            if updated:
                parts.append(f"{updated} status update{'s' if updated != 1 else ''}")
            meta["lastSyncMessage"] = "Gmail synced: " + " and ".join(parts) + "."
        else:
            meta["lastSyncMessage"] = "Gmail checked. No new application updates."
        save_state(state, state_path)
        return {
            "ok": True,
            "configured": True,
            "message": meta["lastSyncMessage"],
            "created": created,
            "updated": updated,
            "checked": checked,
            "lastSyncAt": meta["lastSyncAt"],
        }
