"""Focused tests for parsing, sync, and state merge logic."""

from __future__ import annotations

import copy
import email
import os
import tempfile
import unittest
from datetime import datetime, timezone
from email.message import EmailMessage
from unittest import mock

import job_parser
import mail_sync
import seed_jobs
from job_store import add_manual_job, apply_action, load_state, public_state, save_state

OWNER = job_parser.OWNER_EMAIL


def application_action(**overrides):
    action = {
        "action": "application",
        "company": "Acme Labs",
        "role": "Software Engineer Intern",
        "status": "applied",
        "appliedAt": "2026-12-10T10:00:00Z",
        "updatedAt": "2026-12-10T10:00:00Z",
        "source": "Direct email",
        "verifyUrl": "https://mail.google.com/mail/u/0/#inbox/abc123",
        "emailUrl": "https://mail.google.com/mail/u/0/#inbox/abc123",
        "eventType": "applied",
        "eventTitle": "Application sent",
        "detail": "Application emailed to Acme Labs.",
        "messageId": "m-apply-1",
    }
    action.update(overrides)
    return action


def status_action(status, at, **overrides):
    action = {
        "action": "status",
        "company": "Acme Labs",
        "role": "",
        "status": status,
        "updatedAt": at,
        "source": "Direct email",
        "emailUrl": "https://mail.google.com/mail/u/0/#inbox/status-" + status,
        "eventType": status,
        "eventTitle": "Status: " + status,
        "detail": "Update from Acme Labs.",
        "messageId": "m-" + status + "-" + at,
    }
    action.update(overrides)
    return action


def empty_state():
    return {"meta": {"processedMessageIds": []}, "jobs": []}


class SeedTests(unittest.TestCase):
    def test_seed_snapshot_is_complete_and_links_are_clean(self):
        jobs = seed_jobs.SEED_JOBS
        self.assertGreaterEqual(len(jobs), 70)
        ids = [item["id"] for item in jobs]
        self.assertEqual(len(ids), len(set(ids)))
        for item in jobs:
            self.assertIn(item["status"], {"applied", "viewed", "interview", "offer", "rejected", "expired"})
            self.assertTrue(item["company"].strip())
            self.assertTrue(item["role"].strip())
            self.assertNotIn("#inbox/inbox", item["verifyUrl"])
            self.assertNotIn("#inbox/inbox", item["emailUrl"])
            self.assertTrue(item["verifyUrl"].startswith("https://"), item["id"])
            self.assertTrue(item["emailUrl"].startswith("https://"), item["id"])

    def test_sure_interview_and_offers_are_seeded(self):
        sure = next(item for item in seed_jobs.SEED_JOBS if item["company"] == "Sure")
        self.assertEqual(sure["status"], "interview")
        self.assertIn("27 Jan 2027", sure["notes"])
        offers = [item for item in seed_jobs.SEED_JOBS if item["status"] == "offer"]
        self.assertGreaterEqual(len(offers), 2)

    def test_seeded_processed_ids_skip_known_mail(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "jobs.json")
            state = load_state(path)
            processed = set(state["meta"]["processedMessageIds"])
            self.assertIn("1a27f0e5aea6f07d", processed)
            self.assertGreater(len(processed), 20)


class LinkedInAndWellfoundTests(unittest.TestCase):
    def test_linkedin_application_confirmation(self):
        message = {
            "from": "LinkedIn Jobs <jobs-noreply@linkedin.com>",
            "to": OWNER,
            "subject": "Your application was sent to Crystal Group",
            "date": "Thu, 17 Dec 2026 10:00:00 +0000",
            "messageId": "li-apply-1@linkedin.com",
            "text": (
                "Your application was sent to Crystal Group\n\n"
                "Junior Full Stack Developer\n"
                "Crystal Group\n"
                "Mumbai, Maharashtra, India\n\n"
                "View job: https://www.linkedin.com/comm/jobs/view/4500726824/?refId=abc123\n"
            ),
        }
        actions = job_parser.parse_email(message, owner_email=OWNER)
        self.assertEqual(len(actions), 1)
        action = actions[0]
        self.assertEqual(action["action"], "application")
        self.assertEqual(action["status"], "applied")
        self.assertEqual(action["company"], "Crystal Group")
        self.assertEqual(action["role"], "Junior Full Stack Developer")
        self.assertEqual(action["source"], "LinkedIn")
        self.assertEqual(action["location"], "Mumbai, Maharashtra, India")
        self.assertEqual(action["verifyUrl"], "https://www.linkedin.com/jobs/view/4500726824/")
        self.assertTrue(action["emailUrl"].startswith("https://mail.google.com/"))
        self.assertEqual(action["appliedAt"], "2026-12-17T10:00:00Z")

    def test_linkedin_viewed_update(self):
        message = {
            "from": "LinkedIn <jobs-noreply@linkedin.com>",
            "to": OWNER,
            "subject": "Your application was viewed by Crystal Group",
            "date": "2026-12-16T09:30:00Z",
            "messageId": "li-view-1@linkedin.com",
            "text": "Your application was viewed by Crystal Group. Keep your profile up to date.",
        }
        actions = job_parser.parse_email(message, owner_email=OWNER)
        self.assertEqual(len(actions), 1)
        self.assertEqual(actions[0]["action"], "status")
        self.assertEqual(actions[0]["status"], "viewed")
        self.assertEqual(actions[0]["company"], "Crystal Group")

    def test_linkedin_job_alerts_are_ignored(self):
        message = {
            "from": "LinkedIn Job Alerts <jobalerts-noreply@linkedin.com>",
            "to": OWNER,
            "subject": "Your application was sent to Crystal Group",
            "date": "2026-12-16T09:30:00Z",
            "messageId": "li-alert@linkedin.com",
            "text": "Jobs you may be interested in.",
        }
        self.assertEqual(job_parser.parse_email(message, owner_email=OWNER), [])

    def test_wellfound_submission_with_extra_roles(self):
        message = {
            "from": "Wellfound <team@wellfound.com>",
            "to": OWNER,
            "subject": "Application to Gridbricks successfully submitted",
            "date": "2026-12-17T18:48:22Z",
            "messageId": "wf-apply-1@wellfound.com",
            "text": (
                "Hi Kartik,\n\n"
                "Thanks for applying to Gridbricks on Wellfound!\n\n"
                "* Full Stack Software Engineer\n"
                "<https://wellfound.com/jobs/123456-full-stack-engineer>\n\n"
                "* Gridbricks · Bengaluru · Remote\n\n"
                "* Backend Engineer\n"
                "<https://wellfound.com/jobs/123457-backend-engineer>\n\n"
                "View my application\n"
                "<https://wellfound.com/jobs/applications/990583698-4520972>\n"
            ),
        }
        actions = job_parser.parse_email(message, owner_email=OWNER)
        self.assertEqual(len(actions), 1)
        action = actions[0]
        self.assertEqual(action["action"], "application")
        self.assertEqual(action["company"], "Gridbricks")
        self.assertEqual(action["role"], "Full Stack Software Engineer")
        self.assertIn("Bengaluru", action["location"])
        self.assertEqual(action["verifyUrl"], "https://wellfound.com/jobs/applications/990583698-4520972")
        self.assertIn("Backend Engineer", action["extraRoles"])
        self.assertEqual(action["appliedAt"], "2026-12-17T18:48:22Z")

    def test_wellfound_expiry_update_for_multiple_companies(self):
        message = {
            "from": "Wellfound <team@wellfound.com>",
            "to": OWNER,
            "subject": "An update from INDROBEAMS and Vantrix Ventures",
            "date": "2026-12-01T10:00:00Z",
            "messageId": "wf-expire-1@wellfound.com",
            "text": "Your applications have expired. Companies are encouraged to respond when your application expires.",
        }
        actions = job_parser.parse_email(message, owner_email=OWNER)
        self.assertEqual({action["company"] for action in actions}, {"INDROBEAMS", "Vantrix Ventures"})
        self.assertTrue(all(action["status"] == "expired" for action in actions))

    def test_wellfound_alerts_are_ignored(self):
        message = {
            "from": "Wellfound <team@wellfound.com>",
            "to": OWNER,
            "subject": "New jobs that might interest you",
            "date": "2026-12-01T10:00:00Z",
            "messageId": "wf-alert@wellfound.com",
            "text": "Apply for free to top companies hiring now.",
        }
        self.assertEqual(job_parser.parse_email(message, owner_email=OWNER), [])


class DirectAndAtsTests(unittest.TestCase):
    def test_sent_application_email(self):
        message = {
            "from": "Kartik Palan <%s>" % OWNER,
            "to": "Hiring Team <careers@momoittechnologies.com>",
            "subject": "Application for Web / App / Software Development Internship",
            "date": "2026-12-17T21:32:16Z",
            "messageId": "sent-1@gmail.com",
            "emailUrl": "https://mail.google.com/mail/u/0/#sent/sent-1",
            "text": (
                "Dear Hiring Team,\n\n"
                "I am writing to express my interest in the Web / App / Software Development Internship "
                "opportunity at MOMO IT Technologies. I have built web and mobile projects and would love to contribute.\n\n"
                "Regards,\nKartik Palan"
            ),
        }
        actions = job_parser.parse_email(message, owner_email=OWNER)
        self.assertEqual(len(actions), 1)
        action = actions[0]
        self.assertEqual(action["action"], "application")
        self.assertEqual(action["company"], "MOMO IT Technologies")
        self.assertEqual(action["status"], "applied")
        self.assertEqual(action["source"], "Direct email")
        self.assertEqual(action["eventTitle"], "Application sent")
        self.assertIn("Web / App / Software Development Internship", action["role"])

    def test_auto_reply_is_not_a_new_application(self):
        message = {
            "from": "Kartik Palan <%s>" % OWNER,
            "to": "Recruiter <recruiter@acme.com>",
            "subject": "Re: Application for Software Engineer",
            "date": "2026-12-17T21:32:16Z",
            "messageId": "sent-reply@gmail.com",
            "text": "Thanks, I will be there at 11 AM.",
        }
        self.assertEqual(job_parser.parse_email(message, owner_email=OWNER), [])

    def test_rejection_email_from_ats(self):
        message = {
            "from": "Procore Technologies <no-reply@talent.procore.com>",
            "to": OWNER,
            "subject": "Update from Procore Technologies",
            "date": "2026-12-17T08:00:00Z",
            "messageId": "procore-reject@talent.procore.com",
            "text": (
                "Hi Kartik,\n\nThank you for your interest in Software Engineer 1 at Procore Technologies. "
                "After careful review, we have decided to move forward with other candidates.\n\n"
                "Procore Recruiting Team"
            ),
        }
        actions = job_parser.parse_email(message, owner_email=OWNER)
        self.assertEqual(len(actions), 1)
        action = actions[0]
        self.assertEqual(action["status"], "rejected")
        self.assertEqual(action["action"], "status")
        self.assertIn("procore", action["company"].lower())

    def test_newsletter_is_ignored(self):
        message = {
            "from": "Some Newsletter <news@example.com>",
            "to": OWNER,
            "subject": "Your weekly newsletter",
            "date": "2026-12-17T08:00:00Z",
            "messageId": "newsletter@example.com",
            "text": "Thank you for applying to our webinar.",
        }
        self.assertEqual(job_parser.parse_email(message, owner_email=OWNER), [])


class StoreTests(unittest.TestCase):
    def test_status_update_and_stale_application_do_not_downgrade(self):
        state = empty_state()
        created = apply_action(state, application_action())
        self.assertEqual(created["outcome"], "created")
        self.assertEqual(len(state["jobs"]), 1)
        job = state["jobs"][0]
        self.assertEqual(job["status"], "applied")
        self.assertEqual(job["source"], "Direct email")

        viewed = apply_action(state, status_action("viewed", "2026-12-12T12:00:00Z"))
        self.assertEqual(viewed["outcome"], "updated")
        self.assertEqual(job["status"], "viewed")
        self.assertEqual(job["updatedAt"], "2026-12-12T12:00:00Z")
        self.assertEqual(len(job["events"]), 2)

        stale = apply_action(state, application_action())
        self.assertEqual(stale["outcome"], "unchanged")
        self.assertEqual(job["status"], "viewed")
        self.assertEqual(job["updatedAt"], "2026-12-12T12:00:00Z")
        self.assertEqual(len(job["events"]), 2)

    def test_reapplication_moves_job_back_to_applied(self):
        state = empty_state()
        apply_action(state, application_action())
        apply_action(state, status_action("rejected", "2026-12-12T12:00:00Z"))
        job = state["jobs"][0]
        self.assertEqual(job["status"], "rejected")

        again = application_action(
            appliedAt="2026-12-16T09:00:00Z",
            updatedAt="2026-12-16T09:00:00Z",
            messageId="m-apply-2",
            verifyUrl="https://wellfound.com/jobs/applications/123-456",
            emailUrl="https://mail.google.com/mail/u/0/#search/rfc822msgid:m-apply-2",
        )
        result = apply_action(state, again)
        self.assertEqual(result["outcome"], "updated")
        self.assertEqual(job["status"], "applied")
        self.assertEqual(job["appliedAt"], "2026-12-16T09:00:00Z")
        self.assertEqual(job["verifyUrl"], "https://wellfound.com/jobs/applications/123-456")
        self.assertEqual(len(state["jobs"]), 1)

    def test_different_named_roles_at_one_company_stay_separate(self):
        state = empty_state()
        apply_action(state, application_action(company="Amazon", role="SDE Intern", messageId="az-1"))
        apply_action(
            state,
            application_action(
                company="Amazon",
                role="System Development Engineer",
                appliedAt="2026-12-11T10:00:00Z",
                updatedAt="2026-12-11T10:00:00Z",
                messageId="az-2",
            ),
        )
        self.assertEqual(len(state["jobs"]), 2)
        apply_action(
            state,
            status_action("rejected", "2026-12-17T10:00:00Z", company="Amazon", role="SDE Intern"),
        )
        statuses = {item["role"]: item["status"] for item in state["jobs"]}
        self.assertEqual(statuses["SDE Intern"], "rejected")
        self.assertEqual(statuses["System Development Engineer"], "applied")

    def test_placeholder_role_is_upgraded_by_specific_update(self):
        state = empty_state()
        apply_action(state, application_action(company="BlackRock", role="Role not stated in email", messageId="br-1"))
        job = state["jobs"][0]
        self.assertTrue(job["role"].startswith("Role not stated"))
        apply_action(
            state,
            status_action(
                "rejected",
                "2026-12-17T10:00:00Z",
                company="BlackRock",
                role="Software Engineer (Python, SQL, React) - Analyst",
            ),
        )
        self.assertEqual(job["role"], "Software Engineer (Python, SQL, React) - Analyst")
        self.assertEqual(job["status"], "rejected")

    def test_direct_link_is_preferred_over_gmail_link(self):
        state = empty_state()
        apply_action(
            state,
            application_action(
                company="Gridbricks",
                role="Full Stack Software Engineer",
                verifyUrl="https://mail.google.com/mail/u/0/#search/rfc822msgid:wf-1",
                messageId="wf-1",
            ),
        )
        job = state["jobs"][0]
        apply_action(
            state,
            application_action(
                company="Gridbricks",
                role="Full Stack Software Engineer",
                appliedAt="2026-12-17T18:48:22Z",
                updatedAt="2026-12-17T18:48:22Z",
                verifyUrl="https://wellfound.com/jobs/applications/990583698-4520972",
                emailUrl="https://mail.google.com/mail/u/0/#search/rfc822msgid:wf-1",
                messageId="wf-1",
            ),
        )
        self.assertEqual(job["verifyUrl"], "https://wellfound.com/jobs/applications/990583698-4520972")

    def test_manual_job_validation_and_creation(self):
        state = empty_state()
        with self.assertRaises(ValueError):
            add_manual_job(state, {"company": "", "role": "Intern"})
        with self.assertRaises(ValueError):
            add_manual_job(state, {"company": "Acme", "role": "Intern", "verifyUrl": "javascript:alert(1)"})
        self.assertEqual(state["jobs"], [])

        result = add_manual_job(
            state,
            {
                "company": "Acme Labs",
                "role": "Frontend Intern",
                "status": "interview",
                "appliedAt": "2026-12-01",
                "source": "Referral",
                "location": "Remote",
                "verifyUrl": "https://acme.example/jobs/1",
                "notes": "Referred by a friend.",
            },
        )
        self.assertEqual(result["outcome"], "created")
        job = state["jobs"][0]
        self.assertEqual(job["status"], "interview")
        self.assertEqual(job["appliedAt"], "2026-12-01T12:00:00Z")
        self.assertEqual(job["verifyUrl"], "https://acme.example/jobs/1")
        self.assertEqual(len(job["events"]), 1)
        self.assertEqual(job["events"][0]["title"], "Status updated")

    def test_public_state_hides_internal_ids_and_sorts_newest(self):
        state = empty_state()
        state["meta"]["processedMessageIds"] = ["secret-id"]
        apply_action(state, application_action(company="Older", appliedAt="2026-12-01T00:00:00Z", updatedAt="2026-12-01T00:00:00Z"))
        apply_action(state, application_action(company="Newer", role="Role B", appliedAt="2026-12-10T00:00:00Z", updatedAt="2026-12-10T00:00:00Z"))
        payload = public_state(state, mail_configured=False, interval_seconds=120, account="")
        self.assertNotIn("processedMessageIds", payload["meta"])
        self.assertEqual([item["company"] for item in payload["jobs"]], ["Newer", "Older"])
        self.assertFalse(payload["meta"]["mailConfigured"])


class MailSyncTests(unittest.TestCase):
    def test_load_env_fills_blank_values_but_keeps_existing_ones(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_path = os.path.join(tmp, ".env")
            with open(env_path, "w", encoding="utf-8") as handle:
                handle.write("GMAIL_APP_PASSWORD=abcdefghijklmnop\nSYNC_INTERVAL_SECONDS=90\n")
            with mock.patch.dict(os.environ, {"GMAIL_APP_PASSWORD": "", "SYNC_INTERVAL_SECONDS": "45"}, clear=False):
                mail_sync.load_env(env_path)
                self.assertEqual(os.environ["GMAIL_APP_PASSWORD"], "abcdefghijklmnop")
                self.assertEqual(os.environ["SYNC_INTERVAL_SECONDS"], "45")

    def test_message_from_rfc822_reads_html_and_plain_text(self):
        msg = EmailMessage()
        msg["From"] = "Procore <no-reply@talent.procore.com>"
        msg["To"] = OWNER
        msg["Subject"] = "Update from Procore Technologies"
        msg["Date"] = "Thu, 17 Dec 2026 08:00:00 +0000"
        msg["Message-ID"] = "<procore-1@talent.procore.com>"
        msg.set_content("Plain body about your application.")
        msg.add_alternative(
            '<p>HTML body with <a href="https://example.com/status">status link</a>.</p>',
            subtype="html",
        )
        parsed = mail_sync.message_from_rfc822(msg.as_bytes(), "42", OWNER)
        self.assertEqual(parsed["messageId"], "procore-1@talent.procore.com")
        self.assertEqual(parsed["from"], "Procore <no-reply@talent.procore.com>")
        self.assertIn("Plain body", parsed["text"])
        self.assertIn("HTML body", parsed["html"])
        self.assertEqual(parsed["links"], ["https://example.com/status"])
        self.assertEqual(parsed["date"], "2026-12-17T08:00:00Z")
        self.assertIn("rfc822msgid", parsed["emailUrl"])

    def test_sync_not_configured_returns_message_without_touching_gmail(self):
        with mock.patch.object(mail_sync, "get_mail_config", return_value={"configured": False}):
            with mock.patch.object(mail_sync, "fetch_messages") as fetch:
                result = mail_sync.run_sync("unused.json")
        self.assertFalse(result["ok"])
        self.assertFalse(result["configured"])
        self.assertIn(".env", result["message"])
        fetch.assert_not_called()

    def test_sync_creates_then_skips_already_processed_mail(self):
        message = {
            "from": "Procore Technologies <no-reply@talent.procore.com>",
            "to": OWNER,
            "subject": "Update from Procore Technologies",
            "date": "2026-12-17T08:00:00Z",
            "messageId": "sync-new-1@talent.procore.com",
            "text": (
                "Hi Kartik, thank you for your interest in Software Engineer 1 at Procore Technologies. "
                "After careful review, we have decided to move forward with other candidates."
            ),
        }
        config = {
            "configured": True,
            "user": OWNER,
            "password": "test-only",
            "host": "imap.gmail.com",
            "mailbox": '"[Gmail]/All Mail"',
            "interval": 120,
            "lookback_days": 7,
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "jobs.json")
            save_state(empty_state(), path)
            with mock.patch.object(mail_sync, "get_mail_config", return_value=config):
                with mock.patch.object(mail_sync, "fetch_messages", return_value=[message]) as fetch:
                    first = mail_sync.run_sync(path)
                    second = mail_sync.run_sync(path)
            self.assertTrue(first["ok"], first)
            self.assertEqual(first["created"], 1)
            self.assertEqual(fetch.call_count, 2)
            state = load_state(path)
            self.assertEqual(len(state["jobs"]), 1)
            self.assertEqual(state["jobs"][0]["status"], "rejected")
            self.assertEqual(state["meta"]["lastSyncStatus"], "ok")
            self.assertIn("sync-new-1@talent.procore.com", state["meta"]["processedMessageIds"])
            self.assertTrue(second["ok"])
            self.assertEqual(second["created"], 0)
            self.assertEqual(second["updated"], 0)
            self.assertEqual(second["checked"], 0)
            self.assertEqual(len(state["jobs"]), 1)

    def test_sync_login_error_keeps_existing_data(self):
        config = {
            "configured": True,
            "user": OWNER,
            "password": "wrong",
            "host": "imap.gmail.com",
            "mailbox": '"[Gmail]/All Mail"',
            "interval": 120,
            "lookback_days": 7,
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "jobs.json")
            state = empty_state()
            apply_action(state, application_action())
            save_state(state, path)
            with mock.patch.object(mail_sync, "get_mail_config", return_value=config):
                with mock.patch.object(mail_sync, "fetch_messages", side_effect=mail_sync.imaplib.IMAP4.error("bad login")):
                    result = mail_sync.run_sync(path)
            self.assertFalse(result["ok"])
            self.assertTrue(result["configured"])
            self.assertIn("login failed", result["message"].lower())
            after = load_state(path)
            self.assertEqual(len(after["jobs"]), 1)
            self.assertEqual(after["meta"]["lastSyncStatus"], "error")
            self.assertEqual(after["jobs"][0]["company"], "Acme Labs")


if __name__ == "__main__":
    unittest.main()
