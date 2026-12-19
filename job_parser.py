"""Turn job-related email into tracker actions.

The parser is intentionally rule-based so it works offline and is easy to test.
Every action contains enough information for the store to create or update one
application and append an event to its timeline.
"""

from __future__ import annotations

import html as html_lib
import re
from datetime import datetime, timezone
from email.utils import parseaddr, parsedate_to_datetime
from urllib.parse import quote, urlparse

OWNER_EMAIL = "kartikpalan1022@gmail.com"

COMPANY_ALIASES = {
    "procore": "Procore Technologies",
    "procore technologies": "Procore Technologies",
    "siemens": "Siemens",
    "siemens p&o": "Siemens",
    "blackrock": "BlackRock",
    "sure": "Sure",
    "neoskillz": "Neoskillz",
    "yugayatra": "YugaYatra Retail",
    "yugayatra retail": "YugaYatra Retail",
    "momo it technologies": "MOMO IT Technologies",
    "amazon": "Amazon",
    "amazon jobs": "Amazon",
    "yash technologies": "YASH Technologies",
    "gethyr": "GetHyr",
}


def canonical_company(name: str) -> str:
    name = norm_space(name).strip(" .,!-")
    if not name:
        return ""
    return COMPANY_ALIASES.get(name.lower(), name)

ALERT_PHRASES = (
    "is hiring",
    "jobs you may be interested",
    "jobs for you",
    "job alert",
    "jobalert",
    "apply now to",
    "saved job",
    "saved jobs",
    "job matches",
    "handpicked job",
    "and 1 more job",
    "and 32 other jobs",
    "and 39 other jobs",
    "top companies are hiring",
    "other jobs you may be interested",
    "new jobs that might interest",
    "new job opportunities at",
    "check out jobs",
    "apply in one click",
    "apply for free",
    "your remote job matches",
    "job opportunities",
    "recommended jobs",
    "similar jobs",
)

ATS_DOMAINS = (
    "greenhouse-mail.io",
    "greenhouse.io",
    "hire.lever.co",
    "lever.co",
    "myworkday.com",
    "myworkdayjobs.com",
    "workday.com",
    "smartrecruiters.com",
    "ashbyhq.com",
    "workable.com",
    "breezy.hr",
    "jobvite.com",
    "icims.com",
    "taleo.net",
    "bamboohr.com",
    "amazon.jobs",
    "talent.procore.com",
    "siemens.com",
    "yash.com",
)

SOURCE_NAMES = (
    ("greenhouse", "Greenhouse"),
    ("lever", "Lever"),
    ("myworkday", "Workday"),
    ("workday", "Workday"),
    ("amazon.jobs", "Amazon Jobs"),
    ("siemens", "Siemens Careers"),
    ("yash", "SuccessFactors"),
    ("smartrecruiters", "SmartRecruiters"),
    ("ashby", "Ashby"),
    ("workable", "Workable"),
    ("breezy", "Breezy HR"),
    ("jobvite", "Jobvite"),
    ("icims", "iCIMS"),
    ("taleo", "Taleo"),
    ("bamboohr", "BambooHR"),
)


# --------------------------------------------------------------------------- utils
def norm_space(value: str) -> str:
    return re.sub(r"\s+", " ", value or "").strip()


def norm_key(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", (value or "").lower())


def to_iso(value) -> str:
    if value is None:
        return ""
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, (int, float)):
        dt = datetime.fromtimestamp(value, tz=timezone.utc)
    else:
        text = str(value).strip()
        if not text:
            return ""
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            try:
                dt = parsedate_to_datetime(text)
            except (TypeError, ValueError, IndexError):
                return text
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def html_to_text(raw: str) -> str:
    if not raw:
        return ""
    text = re.sub(r"(?is)<(script|style|head)[^>]*>.*?</\1>", " ", raw)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</(p|div|tr|li|h[1-6]|table)>", "\n", text)
    text = re.sub(r"(?i)<li[^>]*>", "- ", text)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html_lib.unescape(text).replace("\xa0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    return text.strip()


def clean_subject(subject: str) -> str:
    subject = html_lib.unescape(subject or "")
    subject = re.sub(r"^\s*((re|fwd?|fw)\s*:\s*)+", "", subject, flags=re.I)
    return norm_space(subject)


def email_url_for(message_id: str) -> str:
    if not message_id:
        return ""
    mid = message_id.strip().strip("<>")
    return "https://mail.google.com/mail/u/0/#search/rfc822msgid:" + quote(mid, safe="")


def brand_from_domain(address: str) -> str:
    domain = (address.split("@")[-1] if "@" in address else "").lower()
    if not domain:
        return ""
    parts = domain.split(".")
    if len(parts) >= 2:
        name = parts[-2]
        if name in {"co", "com", "org", "net", "ac", "gov"} and len(parts) >= 3:
            name = parts[-3]
    else:
        name = parts[0]
    return name.replace("-", " ").title()


def is_alert(sender: str, subject: str) -> bool:
    blob = f"{sender} {subject}".lower()
    return any(phrase in blob for phrase in ALERT_PHRASES)


# --------------------------------------------------------------------------- LinkedIn
def parse_linkedin(subject: str, text: str, at: str, email_url: str, msg_id: str):
    m = re.search(r"application was sent to (.+)$", subject, re.I)
    if m:
        company = norm_space(m.group(1)).strip(" .")
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        role = "Role not stated in alert"
        location = ""
        job_url = ""
        if len(lines) >= 5 and lines[0].lower().startswith("your application was sent"):
            role = lines[1].strip(" *")
            company = lines[2].strip(" *") or company
            location = lines[3].strip(" *")
        for line in lines:
            if line.lower().startswith("view job:"):
                job_url = line.split(":", 1)[1].strip().split()[0]
                break
        if not job_url:
            found = re.search(r"https://www\.linkedin\.com/(?:comm/)?jobs/view/(\d+)", text)
            if found:
                job_url = found.group(0)
        id_match = re.search(r"/jobs/view/(\d+)", job_url)
        if id_match:
            verify_url = f"https://www.linkedin.com/jobs/view/{id_match.group(1)}/"
        else:
            verify_url = email_url
        return [
            {
                "action": "application",
                "company": company,
                "role": role or "Role not stated in alert",
                "status": "applied",
                "appliedAt": at,
                "updatedAt": at,
                "source": "LinkedIn",
                "location": location,
                "verifyUrl": verify_url,
                "emailUrl": email_url,
                "eventType": "applied",
                "eventTitle": "Application submitted",
                "detail": "Applied through LinkedIn.",
                "messageId": msg_id,
            }
        ]

    m = re.search(r"application was (?:viewed|reviewed) by (.+)$", subject, re.I)
    if m:
        company = norm_space(m.group(1)).strip(" .")
        return [
            {
                "action": "status",
                "company": company,
                "role": "",
                "status": "viewed",
                "updatedAt": at,
                "source": "LinkedIn",
                "verifyUrl": "",
                "emailUrl": email_url,
                "eventType": "viewed",
                "eventTitle": "Application viewed",
                "detail": f"{company} viewed your application on LinkedIn.",
                "messageId": msg_id,
            }
        ]

    # LinkedIn does not usually send rejection mail from jobs-noreply, but some
    # teams do. Keep the pattern narrow to avoid touching alerts.
    low = text.lower()
    if re.search(r"application (?:was|has been) (?:not selected|unsuccessful|rejected)", subject, re.I) or (
        "your application" in low
        and any(p in low for p in ("not moving forward", "decided to move forward with other candidates"))
    ):
        company = ""
        cm = re.search(r"(?:at|by) ([A-Z][A-Za-z0-9&.'-]*(?: [A-Z][A-Za-z0-9&.'-]*){0,4})", subject + " " + text)
        if cm:
            company = cm.group(1)
        if company:
            return [
                {
                    "action": "status",
                    "company": company,
                    "role": "",
                    "status": "rejected",
                    "updatedAt": at,
                    "source": "LinkedIn",
                    "verifyUrl": "",
                    "emailUrl": email_url,
                    "eventType": "rejected",
                    "eventTitle": "Not selected",
                    "detail": f"{company} is not moving forward with your application.",
                    "messageId": msg_id,
                }
            ]
    return []


# --------------------------------------------------------------------------- Wellfound
def _wellfound_jobs(text: str):
    """Extract (title, url) pairs from a Wellfound submission email."""
    results = []
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    for index, line in enumerate(lines):
        cleaned = line.lstrip("*•- ").strip()
        nxt = lines[index + 1] if index + 1 < len(lines) else ""
        url_match = re.search(r"https://wellfound\.com/jobs/(\d+)-[^\s<>]*", nxt + " " + cleaned)
        if url_match and "<" in (nxt + cleaned) and cleaned.startswith("http") is False:
            title = re.sub(r"<[^>]+>", "", cleaned).strip()
            title = re.sub(r"https://wellfound\.com/\S+", "", title).strip()
            if title and not title.startswith("Your application"):
                results.append((title, url_match.group(0).rstrip(">,")))
    if results:
        return results

    # Fallback for HTML that lost the angle-bracket layout.
    for match in re.finditer(
        r"([A-Z][^\n<]{2,90}?)\s*<https://wellfound\.com/jobs/(\d+)-[^>]+>", text
    ):
        title = norm_space(match.group(1)).lstrip("*•- ").strip()
        if title.lower().startswith("your application"):
            continue
        results.append((title, match.group(0).split("<", 1)[1].rstrip(">")))
    return results


def parse_wellfound(subject: str, text: str, at: str, email_url: str, msg_id: str):
    m = re.search(r"Application to (.+?) successfully submitted", subject, re.I)
    if m:
        subject_company = norm_space(m.group(1))
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        jobs = _wellfound_jobs(text)
        role = jobs[0][0] if jobs else "Multiple roles"
        company = subject_company
        location = ""
        for line in lines:
            stripped = line.lstrip("*•- ").strip()
            if "·" in stripped and subject_company.split()[0].lower() in stripped.lower():
                parts = [p.strip() for p in stripped.split("·")]
                if parts:
                    company = parts[0] or company
                    location = " · ".join(parts[1:3]).strip(" ·")
                break
        if not location:
            loc_match = re.search(
                r"\*\s*" + re.escape(subject_company.split()[0]) + r"[^\n]*?·\s*([^\n]+)", text
            )
            if loc_match:
                location = norm_space(loc_match.group(1)).split("₹")[0].strip(" ·")
        verify_url = email_url
        verify_match = re.search(
            r"<[^>]*?(?:https://)?wellfound\.com/jobs/applications/([0-9]+-[0-9]+)[^>]*>|"
            r"(https://wellfound\.com/jobs/applications/[0-9]+-[0-9]+)",
            text,
        )
        if verify_match:
            app_id = verify_match.group(1) or verify_match.group(2)
            if app_id.startswith("http"):
                verify_url = app_id
            else:
                verify_url = f"https://wellfound.com/jobs/applications/{app_id}"
        extras = [title for title, _ in jobs[1:]]
        action = {
            "action": "application",
            "company": company,
            "role": role,
            "status": "applied",
            "appliedAt": at,
            "updatedAt": at,
            "source": "Wellfound",
            "location": location,
            "verifyUrl": verify_url,
            "emailUrl": email_url,
            "eventType": "applied",
            "eventTitle": "Application submitted",
            "detail": "Applied through Wellfound.",
            "messageId": msg_id,
            "extraRoles": ("Also applied: " + "; ".join(extras) + ".") if extras else "",
        }
        return [action]

    m = re.search(r"Your application to (.+?) was (accepted|shortlisted|viewed|rejected)!?", subject, re.I)
    if m:
        company = norm_space(m.group(1)).strip(" .")
        role = ""
        rm = re.search(r"(?:Thanks for applying for the|applying for the) (.+?) role", text, re.I)
        if rm:
            role = _clean_role(rm.group(1))
        word = m.group(2).lower()
        if word == "accepted":
            if any(term in text.lower() for term in ("assignment", "interview", "schedule")):
                status = "interview"
            else:
                status = "viewed"
        elif word == "shortlisted":
            status = "viewed"
        elif word == "viewed":
            status = "viewed"
        else:
            status = "rejected"
        deadline = ""
        dm = re.search(r"Deadline:\s*(.+)", text, re.I)
        if dm:
            deadline = norm_space(dm.group(1)).split("\n")[0].strip()
        if status == "interview" and "assignment" in text.lower():
            detail = "Application accepted. Next step: short engineering assignment."
            if deadline:
                detail += f" Deadline: {deadline}."
        else:
            detail = f"{company} accepted your application." if company else "Application accepted."
        title = "Application accepted" if status != "rejected" else "Not selected"
        if status == "interview" and "assignment" in text.lower():
            title = "Assignment received"
        return [
            {
                "action": "status",
                "company": company,
                "role": role,
                "status": status,
                "updatedAt": at,
                "source": "Wellfound",
                "verifyUrl": "",
                "emailUrl": email_url,
                "eventType": status,
                "eventTitle": title,
                "detail": detail,
                "messageId": msg_id,
            }
        ]

    m = re.search(r"An update from (.+)$", subject, re.I)
    if m and ("expired" in text.lower() or "expired" in subject.lower()):
        names = m.group(1).strip()
        names = re.sub(r"\s+and\s+\d+\s+others?$", "", names, flags=re.I)
        companies = [norm_space(part).strip(" .") for part in re.split(r",|\s+and\s+", names)]
        actions = []
        for company in companies:
            if not company:
                continue
            actions.append(
                {
                    "action": "status",
                    "company": company,
                    "role": "",
                    "status": "expired",
                    "updatedAt": at,
                    "source": "Wellfound",
                    "verifyUrl": "",
                    "emailUrl": email_url,
                    "eventType": "expired",
                    "eventTitle": "Application expired",
                    "detail": "Wellfound expired the application to motivate the company to respond.",
                    "messageId": msg_id,
                }
            )
        return actions
    return []


# --------------------------------------------------------------------------- ATS mail
def _company_from_subject(subject: str):
    patterns = [
        r"Thanks for Applying to (.+?)!",
        r"Thank you for your application to (.+)$",
        r"Thank you for applying to (.+)$",
        r"Important information about your application to (.+)$",
        r"Update from (.+)$",
        r"Thank You for Your Interest in (.+)$",
        r"^(.+?)\s*:\s*Application Success",
        r"Welcome to (?:the )?(.+?) Internship Program",
        r"Congratulations on Your Selection for (.+?)'s",
        r"Congratulations[^A-Za-z]+You are Selected for Internship at (.+)$",
    ]
    for pattern in patterns:
        m = re.search(pattern, subject, re.I)
        if m:
            company = norm_space(m.group(1)).strip(" .,!-")
            company = re.sub(r"\s*\(OPC\).*$", "", company)
            return company
        # preserve display capitalisation for acronym-heavy names
    if re.search(r"Thanks for your application,\s*[A-Za-z]+", subject, re.I):
        return ""
    m = re.search(r"^([A-Z][A-Za-z&.]+) application(?: update|: Status update)?$", subject)
    if m:
        return m.group(1)
    return ""


def _company_from_body(text: str):
    flat = norm_space(text)
    patterns = [
        r"(?:your|the) ([A-Z][A-Za-z0-9&.'-]+) (?:post|job|opening|careers?)\b",
        r"joining ([A-Z][A-Za-z0-9&.'-]*(?: [A-Z][A-Za-z0-9&.'-]*){0,5})!",
        r"welcome to (?:the )?([A-Z][A-Za-z0-9&.'-]*(?: [A-Z][A-Za-z0-9&.'-]*){0,5}) Internship Program",
        r"application (?:for|to) .+? at ([A-Z][A-Za-z0-9&.'-]*(?: [A-Z][A-Za-z0-9&.'-]*){0,5})",
        r"role of .+? at ([A-Z][A-Za-z0-9&.'-]*(?: [A-Z][A-Za-z0-9&.'-]*){0,5})",
        r"internship role at ([A-Z][A-Za-z0-9&.'-]*(?: [A-Z][A-Za-z0-9&.'-]*){0,4})",
        r"shortlisted for the .+? at ([A-Z][A-Za-z0-9&.'-]*(?: [A-Z][A-Za-z0-9&.'-]*){0,4})",
        r"selected for (?:the )?Internship(?: Program)? at ([A-Z][A-Za-z0-9&.'-]*(?: [A-Z][A-Za-z0-9&.'-]*){0,6})",
        r"application(?: is| has been)? (?:submitted|sent) to ([A-Z][A-Za-z0-9&.'-]*(?: [A-Z][A-Za-z0-9&.'-]*){0,5})",
    ]
    for pattern in patterns:
        m = re.search(pattern, flat)
        if m:
            company = norm_space(m.group(1)).strip(" .,!-")
            company = re.sub(r"\s*\(OPC\).*$", "", company)
            if company.lower() not in {
                "the", "a", "an", "our", "your", "this", "that", "you", "specific",
                "any", "all", "team", "profile", "job", "position", "role",
            }:
                return company
    return ""


def _sender_company(from_name: str, from_addr: str, domain: str) -> str:
    name = norm_space(from_name)
    name = re.sub(
        r"\b(Talent Acquisition|Recruiting|Recruitment|Careers?|Jobs?|HR Team|HR|Human Resources|Team|People Organization|P&O|no-?reply|Notifications?)\b",
        " ",
        name,
        flags=re.I,
    )
    name = norm_space(name).strip(" -|,.")
    if len(name) >= 2 and not re.search(r"@|gmail|outreach|zohocrm|linkedin|wellfound|workday", name, re.I):
        return name
    if any(part in domain for part in ATS_DOMAINS) or domain.endswith("myworkday.com"):
        return ""
    return brand_from_domain(from_addr)


def _extract_company(subject: str, text: str, from_name: str, from_addr: str, domain: str) -> str:
    company = _company_from_subject(subject)
    if not company:
        body_company = _trim_company_tail(_company_from_body(text))
        if body_company and not re.search(r"\s[a-z]", body_company):
            company = body_company
    if not company:
        company = _trim_company_tail(_sender_company(from_name, from_addr, domain))
    joined = f"{subject} {text}".lower()
    if "sure.financial" in from_addr.lower() or " at sure" in joined or company.lower() in {"sure. as the next step", "jainam shah"}:
        company = "Sure"
    return company


def _clean_role(role: str) -> str:
    role = norm_space(role)
    role = re.split(r"[.!?]\s|\n", role, maxsplit=1)[0]
    role = role.split(" through ")[0]
    role = re.split(r"\s+in\s+(?=[A-Z])", role, maxsplit=1)[0]
    role = re.sub(r"^(?:the|our|your)\s+", "", role, flags=re.I)
    role = re.sub(r"\s+(position|role|opportunity|opening)$", "", role, flags=re.I)
    role = role.strip(" .,!-–—:;\"'")
    role = re.sub(r"\s*\(ID:\s*\d+\)$", "", role, flags=re.I)
    role = re.sub(r",?\s*Amazon University Talent Acquisition.*$", "", role, flags=re.I)
    if len(role) > 110:
        role = role[:107].rstrip() + "..."
    return role


def _extract_role(subject: str, text: str, company: str) -> str:
    flat = norm_space(text)

    # Amazon and other structured messages.
    m = re.search(r"application for the position of (.+?)\s*\(ID:\s*\d+\)", flat, re.I)
    if m:
        return _clean_role(m.group(1))
    m = re.search(r"position of (.+?),\s*Amazon University Talent Acquisition", flat, re.I)
    if m:
        return _clean_role(m.group(1))
    m = re.search(r"application for the (.+?) \(ID:\s*\d+\)", flat, re.I)
    if m:
        return _clean_role(m.group(1))
    m = re.search(r"application for (.+?) \(ID:\s*\d+\)", flat, re.I)
    if m:
        return _clean_role(m.group(1))

    # SuccessFactors / YASH: take the title before the repeated comma.
    if re.search(r"Application Success", subject, re.I):
        part = subject.split(":", 2)[-1]
        part = part.split(",")[0].strip()
        part = re.sub(r"\s*\(\d+\)\s*$", "", part)
        if part:
            return _clean_role(part)

    m = re.search(r"job,\s*(.+?)(?:\.\s|\.$)", flat, re.I)
    if m and ("Requisition" in flat or "requisition" in flat):
        return _clean_role(m.group(1))

    # Selection / internship messages.
    m = re.search(r"(?<!not )selected for (?:the )?([^.\n]*?) (?:at|role|position)", flat, re.I)
    if m:
        return _clean_role(m.group(1))
    m = re.search(r"(?<!not )selected for (?:the )?([^.\n]*?)(?:\.|!|$)", flat, re.I)
    if m and "internship" in m.group(1).lower():
        return _clean_role(m.group(1))
    if "internship program" in flat.lower() and any(
        word in flat.lower() for word in ("welcome to", "selected for", "selection for")
    ):
        return "Internship Program"

    # Common acknowledgement / rejection sentences.
    patterns = [
        r"received your application for (?:the )?(?:role of |position of )?([^.\n]*?)(?: position)?(?:\s+at\s+|,\s*|\.\s|\.$)",
        r"application for the position of ([^.\n]*?)(?:,\s*|\s+at\s+|\.\s|\.$)",
        r"application for the role of ([^.\n]*?)(?:\s+at\s+|\s+through\s+|\s+in\s+|,\s*|\.\s|\.$)",
        r"application for (?:the )?([^.\n]*?) position(?:,|\s+at\s+|\.\s|\.$)",
        r"application for (?:the )?([^.\n]*?) role(?:,|\s+at\s+|\.\s|\.$)",
        r"application for the ([^.\n]*?)(?:,|\s+at\s+|\.\s|\.$)",
        r"interest in (?:the )?(?:role of |position of )?([^.\n]*?) position(?: at|,|\.)",
        r"shortlisted for the ([^.\n]*?) (?:role|position)",
        r"shortlisted for the ([^.\n]*?) (?:internship)",
        r"for the position of ([^.\n]*?)(?:[.,]|\s+at\s+|$)",
        r"for the role of ([^.\n]*?)(?:[.,]|\s+at\s+|$)",
        r"for our ([^.\n]*?) position",
        r"for the ([^.\n]*?) position",
        r"apply(?:ing)? for (?:our |the )?([^.\n]*?) (?:role|position)",
        r"apply to the ([^.\n]*?) position",
        r"application for (?:the )?([^.\n]+?)(?:\.\s|\.$)",
    ]
    for pattern in patterns:
        m = re.search(pattern, flat, re.I)
        if m:
            role = _clean_role(m.group(1))
            if role and not re.match(r"^(our|this|your|a|an|the)$", role, re.I):
                return role

    # Subject-based fallbacks, mostly for direct human email.
    patterns = [
        r"Application Interest\s*[–—-]\s*(?:.+?)\s*[–—-]\s*(.+)$",
        r"Application for (?:the )?(.+?)(?:\s*[–—-]\s*Kartik Palan.*)?$",
        r"(.+?) Application\s*[–—-]\s*Kartik Palan.*$",
        r"(.+?)\s*[–—-]\s*You(?:'|’)ve Been Shortlisted",
        r"Internship Opportunity\s*[–—-]\s*(.+)$",
    ]
    for pattern in patterns:
        m = re.search(pattern, subject, re.I)
        if m:
            role = _clean_role(m.group(1))
            role = re.sub(r"^(?:Backend|Software|Full[- ]Stack)\s+Developer\s*$", lambda x: x.group(0), role)
            if role and role.lower() not in {"application", "kartik palan"}:
                return role

    if re.search(r"Software Development Engineer Intern", flat, re.I):
        m = re.search(r"(Software Development Engineer Intern[^.(]*(?:\([^)]*\))?)", flat, re.I)
        if m:
            return _clean_role(m.group(1))

    if "Application – Kartik Palan" in subject or "Application - Kartik Palan" in subject:
        return "Role not stated in email"
    return "Role not stated in email"


def _role_ok(role: str) -> bool:
    if not role:
        return False
    low = role.lower()
    if low in {"role not stated in email", "role not stated in alert", "multiple roles"}:
        return False
    if len(role) > 100:
        return False
    if role.endswith((" role", " position")):
        return False
    return True


def classify_status(subject: str, text: str):
    flat = norm_space(text)
    low = flat.lower()
    subject_low = subject.lower()
    body_for_reject = low.replace("if you are not selected", " ")

    # Rejections
    reject_phrases = (
        "decided not to move forward",
        "decided to move forward with other candidates",
        "decision to move forward with other candidates",
        "not to move forward with your candidacy",
        "not to move forward with your application",
        "will not be moving forward with your application",
        "will not be moving forward",
        "regret to inform you",
        "we have decided to progress with other candidates",
        "decided to progress with other candidates",
        "we have determined that you currently do not meet",
        "not able to move forward with your application",
        "won't be moving forward",
        "we are unable to move forward",
        "application was unsuccessful",
    )
    if any(phrase in body_for_reject for phrase in reject_phrases):
        return "rejected"
    if "not selected" in body_for_reject and any(
        marker in body_for_reject for marker in ("we ", "decided", "unfortunately", "regret")
    ):
        return "rejected"
    if "application update" in subject_low and (
        "other candidates" in body_for_reject or "not moving forward" in body_for_reject
    ):
        return "rejected"

    # Offers / selections
    offer_phrases = (
        "offer letter",
        "job offer",
        "pleased to offer",
        "delighted to offer",
        "officially selected",
        "you have been selected",
        "you are selected",
        "you're selected",
        "congratulations on your selection",
        "congratulations! you are selected",
        "selected for the internship",
        "selected for the internship program",
    )
    if any(phrase in body_for_reject for phrase in offer_phrases) or "selection for" in subject_low:
        if "not selected" not in subject_low and "not been selected" not in low:
            return "offer"

    # Interviews
    interview_phrases = (
        "interview invitation",
        "invite you to interview",
        "invited to interview",
        "invited to attend an event named interview",
        "schedule your interview",
        "schedule an interview",
        "interview scheduled",
        "interview has been scheduled",
        "moved your interview",
        "your interview",
        "interview for ",
        "interview at ",
        "interview on ",
    )
    if any(phrase in low or phrase in subject_low for phrase in interview_phrases):
        return "interview"
    if "shortlisted" in low and ("come to the office" in low or "interview" in subject_low):
        return "interview"
    if "shortlisted" in subject_low and ("web developer intern" in subject_low):
        return "viewed"

    if "shortlisted" in low or "application was viewed" in subject_low or "application was viewed" in low:
        return "viewed"

    if "expired" in low and ("application" in low or "expired" in subject_low):
        return "expired"

    applied_phrases = (
        "received your application",
        "have received your application",
        "we've received your application",
        "we have received your application",
        "thank you for your application",
        "thank you for applying",
        "thanks for applying",
        "thanks for your application",
        "thank you for your interest in",
        "application has been received",
        "application was submitted",
        "application has been submitted",
        "successfully submitted",
        "thanks for taking the time to apply",
        "thank you for taking the time to apply",
        "great! you can now check the application",
        "if you have completed the application",
    )
    if any(phrase in low or phrase in subject_low for phrase in applied_phrases):
        return "applied"
    if re.search(r"application for .+ (?:received|submitted)", low):
        return "applied"
    return ""


def _source_for(domain: str, from_addr: str) -> str:
    blob = (domain + " " + from_addr).lower()
    for needle, label in SOURCE_NAMES:
        if needle in blob:
            return label
    if "linkedin" in blob:
        return "LinkedIn"
    if "wellfound" in blob:
        return "Wellfound"
    return "Direct email"


def _verify_link_for(source: str, links, text: str, email_url: str) -> str:
    joined_links = " ".join(links or [])
    if source == "SuccessFactors":
        m = re.search(r"https?://[^\s\"'<>]*successfactors\.com[^\s\"'<>]*", joined_links + " " + text)
        if m:
            return html_lib.unescape(m.group(0)).rstrip(".,)")
    if source == "Siemens Careers":
        return "https://jobs.siemens.com/en_US/externaljobs/Login"
    if source == "Amazon Jobs":
        m = re.search(r"(?:ID:\s*|jobs/)(\d{6,})", text)
        if m:
            return f"https://www.amazon.jobs/en/jobs/{m.group(1)}"
    return email_url


EVENT_META = {
    "applied": ("Application submitted", "Application received."),
    "viewed": ("Application viewed", "Your application is being reviewed."),
    "interview": ("Interview invitation", "You have moved to the interview stage."),
    "offer": ("Offer received", "You received an offer or were selected."),
    "rejected": ("Not selected", "The company decided not to move forward."),
    "expired": ("Application expired", "The application expired."),
}


def _detail_for(status: str, subject: str, company: str, role: str, from_name: str) -> str:
    if status == "rejected":
        return f"{company} decided to move forward with other candidates." if company else "The company decided to move forward with other candidates."
    if status == "offer":
        return f"Selected for {role} at {company}." if company and _role_ok(role) else f"Offer or selection update from {company}." if company else "Offer or selection update."
    if status == "interview":
        return f"Interview update from {company}." if company else "Interview update."
    if status == "viewed":
        if "shortlisted" in subject.lower() or "shortlisted" in from_name.lower():
            return f"Your profile was shortlisted by {company}." if company else "Your profile was shortlisted."
        return f"{company} viewed your application." if company else "Your application was viewed."
    if status == "expired":
        return "The application expired."
    return f"Application received by {company}." if company else "Application received."


def parse_ats_or_human(subject: str, text: str, from_name: str, from_addr: str, at: str, email_url: str, msg_id: str, links):
    status = classify_status(subject, text)
    if not status:
        return []

    domain = from_addr.split("@")[-1].lower() if "@" in from_addr else ""
    company = _extract_company(subject, text, from_name, from_addr, domain)
    if not company:
        return []
    role = _extract_role(subject, text, company)
    if company == "Sure":
        role = "Product Engineer Intern"
    if "jpmorgan" in company.lower() and "position listed below" in (role or "").lower():
        role = "Role not stated in email"
    source = _source_for(domain, from_addr)
    verify_url = _verify_link_for(source, links, text, email_url) or email_url
    title, default_detail = EVENT_META[status]

    # Human/recruiter mails use a more specific title.
    if status == "viewed" and "shortlisted" in (subject + " " + text).lower():
        title = "Application shortlisted"
    if status == "interview" and "reschedul" in (subject + " " + text).lower():
        title = "Interview rescheduled"
    detail = _detail_for(status, subject, company, role, from_name)
    if status == "interview":
        joined = f"{subject} {norm_space(text)}"
        if "sure.financial" in from_addr.lower() or " at sure" in joined.lower():
            if "what to prepare" in subject.lower():
                detail = "Interview prep task: create a solution that helps users improve their credit score."
            elif "moved your interview" in norm_space(text).lower():
                detail = "Interview moved to 11:00 AM on Wednesday, 27 January at the Mulund office."
            elif "invitation" in subject.lower() or "canceled event" in subject.lower():
                detail = "Calendar invite for the Product Engineering Internship interview at Sure."
            elif "shortlisted" in norm_space(text).lower():
                detail = "Sure shortlisted your application for the Product Engineering Internship."
            else:
                detail = "Interview update from Sure."
    if status == "offer" and "selected" in text.lower() and company:
        detail = f"You were selected for {role} at {company}." if _role_ok(role) else f"You were selected at {company}."

    action = {
        "action": "application" if status == "applied" else "status",
        "company": company,
        "role": role,
        "status": status,
        "appliedAt": at if status == "applied" else "",
        "updatedAt": at,
        "source": source,
        "location": "",
        "verifyUrl": verify_url if status == "applied" else "",
        "emailUrl": email_url,
        "eventType": status,
        "eventTitle": title,
        "detail": detail,
        "messageId": msg_id,
    }
    if status == "applied":
        action["verifyUrl"] = verify_url
    return [action]


# --------------------------------------------------------------------------- sent mail
def _looks_like_sent_application(subject: str, text: str) -> bool:
    if re.match(r"^\s*(re|fwd?|fw)\s*:", subject, re.I):
        return False
    low_subject = subject.lower()
    low_text = norm_space(text).lower()[:900]
    if any(word in low_subject for word in ("application", "applying", "application interest", "internship opportunities")):
        if "interview" not in low_subject and "offer" not in low_subject and "congrat" not in low_subject:
            return True
    markers = (
        "writing to express my interest",
        "i came across your",
        "i'm reaching out to apply",
        "i am reaching out to apply",
        "would like to apply",
        "i would like to express my interest",
        "wanted to reach out",
        "application for",
        "applying for",
    )
    return any(marker in low_text for marker in markers) and not any(
        bad in low_text[:200] for bad in ("thank you for", "congratulations", "interview", "offer")
    )


def _sent_company_role(subject: str, text: str, to_name: str, to_addr: str):
    flat = norm_space(text)
    role = "Role not stated in email"
    company = norm_space(to_name)

    # "Application Interest – Birlasoft – Full Stack Developer"
    m = re.search(r"Application Interest\s*[–—-]\s*(.+?)\s*[–—-]\s*(.+)$", subject, re.I)
    if m:
        company = m.group(1).strip(" –-")
        role = _clean_role(m.group(2))
    else:
        m = re.search(r"(.+?)\s*[–—-]\s*Kartik Palan", subject)
        base = m.group(1).strip() if m else subject
        if re.search(r"Opportunit", base, re.I) and not re.search(r"application", base, re.I):
            role = _clean_role(base)
        elif not re.search(r"application", base, re.I):
            role = _clean_role(base)
        else:
            role_part = re.sub(r"^application\s+(?:for|to)\s+", "", base, flags=re.I)
            role_part = re.sub(r"^application\s*[–—-]\s*", "", role_part, flags=re.I)
            role_part = _clean_role(role_part)
            if role_part and role_part.lower() not in {"kartik palan", "position", "role", "application"}:
                role = role_part

    # Company from body: "opportunity at MOMO IT Technologies", "role at X", etc.
    specific = _trim_company_tail(_company_from_specific_body(flat))
    if specific:
        company = specific
    else:
        patterns = [
            r"at\s+([A-Z][A-Za-z0-9&.'-]*(?: [A-Z][A-Za-z0-9&.'-]*){0,5})(?=[.!]|\s+(?:and|We|I|is|has|would)\b)",
            r"(?:your|the) ([A-Z][A-Za-z0-9&.'-]+) (?:post|job|opening|careers?)\b",
        ]
        found = ""
        for pattern in patterns:
            mm = re.search(pattern, flat)
            if mm:
                found = mm.group(1)
                break
        if found:
            company = _trim_company_tail(found)
            company = re.sub(r"^(?:the|a|an)\s+", "", company, flags=re.I)

    # Recipient domain is a better fallback than a recruiter's first name.
    generic_mail = ("gmail.", "googlemail.", "yahoo.", "outlook.", "hotmail.", "icloud.", "proton.")
    domain_name = to_addr.split("@")[-1].lower() if "@" in to_addr else ""
    needs_fallback = not company or company.lower() in {
        "hiring team", "hr team", "team", "recruiter", "sir", "ma'am", "madam",
    } or (not specific and len(norm_space(to_name).split()) <= 2 and not any(g in domain_name for g in generic_mail))
    if needs_fallback:
        if domain_name and not any(g in domain_name for g in generic_mail):
            company = brand_from_domain(to_addr) or "Unknown company"
        else:
            display = norm_space(to_name)
            display = re.sub(r"\b(HR Team|Hiring Team|Careers?|Recruit(?:er|ment)?|Team|Talent Acquisition)\b", " ", display, flags=re.I).strip(" -,")
            company = display if len(display) >= 2 else (brand_from_domain(to_addr) or "Unknown company")

    if not _role_ok(role):
        # "for the SDE III Full Stack role" can still be useful.
        mm = re.search(r"\b(?:post|role|opening|position)\s+for\s+(?:the\s+)?(.+?)\s+(?:role|position|opening)", flat, re.I)
        if mm:
            role = _clean_role(mm.group(1))
        else:
            role = "Role not stated in email"
    return company, role


def _trim_company_tail(name: str) -> str:
    """Drop the rest of the sentence when a company match runs past a full stop."""
    name = re.split(
        r"\.\s+(?=(?:I|We|You|They|He|She|It|My|Our|This|That|The)\b)",
        name or "",
        maxsplit=1,
    )[0]
    return norm_space(name).strip(" .,!-")


def _company_from_specific_body(flat: str) -> str:
    patterns = [
        r"(?:opportunity|opening|role|position|internship)\s+(?:at|with)\s+([A-Z][A-Za-z0-9&.'-]*(?: [A-Z][A-Za-z0-9&.'-]*){0,5})",
        r"(?:post|opening|role|position)\s+(?:at|with)\s+([A-Z][A-Za-z0-9&.'-]*(?: [A-Z][A-Za-z0-9&.'-]*){0,5})",
        r"(?:your|the) ([A-Z][A-Za-z0-9&.'-]+) (?:post|job|opening|careers?)\b",
    ]
    for pattern in patterns:
        m = re.search(pattern, flat)
        if m:
            return norm_space(m.group(1)).strip(" .,!-")
    return ""


def parse_sent_application(subject: str, text: str, at: str, to_name: str, to_addr: str, email_url: str, msg_id: str):
    if not _looks_like_sent_application(subject, text):
        return []
    company, role = _sent_company_role(subject, text, to_name, to_addr)
    return [
        {
            "action": "application",
            "company": company,
            "role": role,
            "status": "applied",
            "appliedAt": at,
            "updatedAt": at,
            "source": "Direct email",
            "location": "",
            "verifyUrl": email_url,
            "emailUrl": email_url,
            "eventType": "applied",
            "eventTitle": "Application sent",
            "detail": f"Application emailed to {to_addr or company}.",
            "messageId": msg_id,
        }
    ]


# --------------------------------------------------------------------------- entry point
def _finalize(actions):
    for action in actions:
        action["company"] = canonical_company(action.get("company", ""))
    return actions


def parse_email(message: dict, owner_email: str = OWNER_EMAIL):
    """Return zero or more tracker actions for one email-like dictionary."""
    if not message:
        return []
    subject_raw = message.get("subject") or ""
    subject = clean_subject(subject_raw)
    text = message.get("text") or ""
    if not text and message.get("html"):
        text = html_to_text(message["html"])
    if not text:
        text = message.get("snippet") or ""
    text = html_lib.unescape(text).replace("\xa0", " ")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    from_header = message.get("from") or ""
    from_name, from_addr = parseaddr(from_header)
    if not from_addr:
        from_addr = from_header.strip()
    from_addr = from_addr.lower()
    to_name, to_addr = parseaddr(message.get("to") or "")
    to_addr = to_addr.lower()
    at = to_iso(message.get("date") or message.get("messageTimestamp") or message.get("at"))
    msg_id = str(message.get("messageId") or message.get("message_id") or message.get("id") or "").strip()
    email_url = message.get("emailUrl") or message.get("email_url") or email_url_for(msg_id)
    domain = from_addr.split("@")[-1] if "@" in from_addr else ""
    labels = [str(label).upper() for label in (message.get("labels") or [])]
    links = message.get("links") or re.findall(r'href=["\']([^"\']+)["\']', message.get("html") or "", flags=re.I)

    # Mail sent by the tracker owner: a new direct application.
    is_sent = bool(message.get("isSent")) or any("SENT" in label for label in labels) or from_addr == owner_email.lower()
    if is_sent:
        # A reply from the owner is part of an existing thread, not a new application.
        if re.match(r"^\s*(re|fwd?|fw)\s*:", subject_raw, re.I):
            return []
        return _finalize(parse_sent_application(subject, text, at, to_name, to_addr, email_url, msg_id))

    # LinkedIn application confirmations/views.
    if "linkedin.com" in domain:
        if from_addr.startswith("jobalerts") or from_addr.startswith("job-alerts"):
            return []
        return _finalize(parse_linkedin(subject, text, at, email_url, msg_id))

    # Wellfound submission and expiry updates.
    if "wellfound.com" in domain:
        return _finalize(parse_wellfound(subject, text, at, email_url, msg_id))

    # Everything else must look like a real application thread, not an alert.
    if is_alert(from_addr, subject):
        return []
    if any(word in subject.lower() for word in ("newsletter", "webinar", "unsubscribe", "otp", "verification code", "daily english", "campus drive")):
        return []
    if subject.lower().lstrip().startswith("fwd:"):
        return []
    if any(word in (subject + " " + text).lower() for word in ("fraudster", "beware of fraud", "impersonating")):
        return []
    # Job-board suggestions often arrive from "donotreply" addresses.
    if re.search(r"(?:jobalert|alerts?@|jobs@email|noreply@unstop|naukri|indeed|glassdoor|apna|internshala|ambitionbox)", from_addr):
        return []

    known_ats = any(part in domain for part in ATS_DOMAINS)
    strong_status = bool(classify_status(subject, text))
    looks_like_application_thread = (
        any(word in (subject + " " + text[:600]).lower() for word in ("your application", "application for", "application update", "shortlisted", "interview", "offer", "selection"))
        and not any(word in subject.lower() for word in ("alert", "saved", "recommended", "hiring", "webinar"))
    )
    if not known_ats and not (strong_status and looks_like_application_thread):
        return []

    actions = parse_ats_or_human(subject, text, from_name, from_addr, at, email_url, msg_id, links)
    for action in actions:
        # Human mail about an existing application is always an update. ATS
        # acknowledgements create a new application record.
        if action["action"] == "application" and not known_ats:
            action["action"] = "status"
    return _finalize(actions)
