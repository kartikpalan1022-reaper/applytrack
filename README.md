# ApplyTrack

A private job application tracker that runs on your computer. It shows where you applied, the current status, a timeline, and a **Verify status** link for each application.

It starts with a snapshot of 74 applications from your Gmail. Add a Google app password to turn on automatic Gmail checks.

## Run it

```bash
python server.py
```

Open <http://127.0.0.1:8000> in your browser.

To use a different port:

```bash
python server.py --port 8010
```

Python 3.11 or newer is needed. No packages are required.

## Turn on automatic updates

1. Open <https://myaccount.google.com/apppasswords> and create an app password for Mail.
2. Copy `.env.example` to `.env` in this folder.
3. Set `GMAIL_USER=kartikpalan1022@gmail.com` and `GMAIL_APP_PASSWORD=` to the 16-character password.
4. Save `.env`. ApplyTrack reads it on the next **Sync** click, or within about 5 seconds by itself.

After that, ApplyTrack checks Gmail about every 2 minutes (default `SYNC_INTERVAL_SECONDS=120`). The mailbox is opened in read-only mode. It never marks mail as read, moves mail, deletes mail, or sends mail.

## What updates

| Mail | Tracker result |
| --- | --- |
| Application sent from your Gmail | New record with status **Applied** |
| LinkedIn confirmation | New record with the direct LinkedIn job link |
| Wellfound submission | New record with the Wellfound application link |
| ATS or recruiter acknowledgement | New record with status **Applied** |
| Viewed or shortlisted mail | Status **Viewed** |
| Interview invitation, reschedule, or prep mail | Status **Interview** |
| Offer or selection mail | Status **Offer** |
| Rejection mail | Status **Not selected** |
| Wellfound expiry notice | Status **Expired** |
| Newer application to the same role | Moves the record back to **Applied** |

Old acknowledgements do not overwrite newer statuses. Job alerts, newsletters, and promotions are ignored.

You can also add an application by hand with **Add application**. Use this for referrals or portals that do not send email.

## Files

- `server.py` — local web server and JSON API
- `mail_sync.py` — read-only Gmail IMAP sync and background checks
- `job_parser.py` — rule-based email parser
- `job_store.py` — state, status merge rules, and timeline events
- `seed_jobs.py` — mailbox snapshot used on first run
- `public/` — HTML, CSS, and JavaScript for the site
- `data/jobs.json` — your tracker data (created on first run, ignored by git)
- `tests/test_tracker.py` — parser, sync, and state tests

## Verify links

Each record stores:

- `verifyUrl` — the best place to check status: the application portal when known, otherwise the source email.
- `emailUrl` — the Gmail message that caused the update.

**Verify status** opens `verifyUrl`.

## Limits

- The app uses Gmail over IMAP, so it needs an app password. The connected Gmail account used to build the snapshot cannot be reused by the local app.
- Status detection is rule-based. An unusual email wording can be missed.
- If two roles at one company have the same title, the tracker treats them as one record.
- Gmail search uses a 7-day lookback for the first sync. Older mail is not fetched automatically.

## Test

```bash
python -m unittest discover -s tests -t .
```
