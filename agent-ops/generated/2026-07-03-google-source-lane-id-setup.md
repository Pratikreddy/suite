# Google Source Lane + ID Setup - 2026-07-03

## What Was Set Up

- Branch created: `codex/google`.
- Google Cloud project used: `data-501312`.
- Secret copied to local-only path: `runtime/secrets/google/oauth-client-web.json`.
- Secret permissions set to owner-only read/write.
- The source JSON is a `web` OAuth client with `client_id` and `client_secret` present.
- No secret values are stored in this note.

## Current Credential Blocker

The downloaded OAuth client originally had:

- `redirect_uri_count = 0`
- `javascript_origin_count = 0`

This was fixed in Google Cloud Console and mirrored into the local secret:

- Authorized JavaScript origin: `http://localhost:8765`
- Authorized redirect URI: `http://localhost:8765/oauth2callback`
- Local token path: `runtime/secrets/google/oauth-token.json`

The OAuth app was moved from Testing to Production because the test-user entry did not persist after reload. Google now shows the normal unverified-app warning for this personal app, and the user explicitly approved continuing.

## APIs Enabled In Project

Verified in Chrome as `API Enabled`:

- Gmail API
- Google Drive API
- Google Calendar API
- People API
- YouTube Data API v3
- Google Photos Library API
- Google Picker API
- Google Docs API
- Google Sheets API
- Google Slides API
- Google Tasks API

Some pages still showed Google's account-verification-under-review banner. The API product pages nevertheless showed `API Enabled`.

## First API Pull

Command:

```bash
python3 backend/children/google/oauth_inventory.py inventory
```

Output path:

```text
data/children/google/runtime/google-api-inventory.json
```

File permissions were set to `600` because the inventory contains private metadata samples.

Pulled on 2026-07-03:

| Source | Result |
|---|---:|
| Account email | `ps41066@gmail.com` |
| Gmail total messages | 47,848 |
| Gmail total threads | 40,984 |
| Gmail message ID sample | 10 |
| Drive metadata sample | 20 files |
| Calendar list | 4 calendars |
| YouTube channels | 1 |
| YouTube subscription sample | 10 |
| People/contact sample | 10 |
| Tasks lists | 1 |
| API errors | 0 |

Pull policy for this first pass: counts, IDs, titles/names, timestamps, and metadata samples only. No Gmail bodies, Drive file downloads, Photos media, or videos were downloaded.

## Hard Source Constraint

Google Takeout is the only practical full-source lane for complete Google account data. APIs are useful partial/live doors; Takeout is the gold source archive.

## Implemented Table Shape

Use one `google` child table as the Google receipt/intake table.

Keep Gmail and YouTube as separate deep work tables:

- Gmail stores messages, thread IDs, labels, attachment counts, headers, and cleanup-review state.
- YouTube stores videos, channels, playlists, transcript pulls, and future compressed media.
- Google stores receipts: service, source lane, native ID, permission, version, source path, and reconciliation status.

Live Postgres rows after the first sync:

| Child table | Rows | Source |
|---|---:|---|
| `google` | 11 | Google API inventory receipts |
| `gmail` | 6,469 | Gmail API pulled message metadata |
| `youtube` | 8 | Existing public YouTube child rows |

Mother verification passed for `google`, `gmail`, and `youtube`: missing mother metadata = 0, missing registry rows = 0, orphan proof clean.

## Cross-Child Link Rule

Do not share child IDs.

- Google rows get `google_id`.
- YouTube rows get `youtube_id`.
- Gmail rows get `gmail_id`.
- Media rows get `media_id`.

Children meet through father:

- If two child rows are the same real-world object, they can share `palimpsest_id`.
- If they are related but not the same object, use `palimpsest.connections_json`.
- Existing precedent: a Matrix communication row links to a media row through `connections_json` as `attached_media`.

## Draft ID Rules

```text
source_record_id = google:<service>:<source_lane_id>:<native_or_takeout_id>:<version_key>
google_id        = stable_item_id("google", source_record_id)
palimpsest_id    = stable_item_id("palimpsest", "google", source_record_id)
version_id       = gver_<sha256(source_record_id + content_hash + collected_at)[:20]>
```

When a Google receipt is reconciled to an existing canonical object, prefer the canonical object's `palimpsest_id` instead of making a second father row.

## Source Lanes

- `google_oauth_client`: credential receipt only, no secret values in Git.
- `google_takeout`: gold full-source archive lane.
- `gmail_api`: partial/live mail API lane; deep data goes to Mail/Communications.
- `youtube_api`: partial/live YouTube metadata lane; deep data goes to YouTube.
- `drive_api`: file metadata/checksum lane; docs/media can route onward.
- `photos_api_or_picker`: limited Photos/Picker lane; full Photos truth comes from Takeout.
- `workspace_api`: Docs, Sheets, Slides, Calendar, Tasks, People metadata lane.

## Gmail Pull Status

Local ignored source files:

```text
data/children/google/runtime/gmail/gmail-message-ids.jsonl.gz
data/children/google/runtime/gmail/gmail-messages.jsonl.gz
```

Current state:

- Gmail IDs pulled: 47,848.
- Gmail message metadata synced to Postgres: 6,469.
- Cleanup is not enabled. Any Gmail archive/delete/label action remains held until explicitly approved.

## YouTube Watch History Status

No Takeout watch-history file/folder was found under Downloads or Suite during this pass.

Important: YouTube API did not provide private watch history. Watch history needs Google Takeout, normally `Takeout/YouTube and YouTube Music/history/watch-history.*`.

## Files Added

- `backend/children/google/contract.py`
- `backend/children/google/lanes.py`
- `backend/children/google/tools.py`
- `backend/children/google/latency.py`
- `backend/children/google/gmail_pull.py`
- `backend/children/gmail/lanes.py`
- `backend/children/gmail/tools.py`
- `backend/children/gmail/latency.py`

Google and Gmail are now wired into `CHILD_ORDER`, Postgres schema creation, sync manager adapters, Suite registry, Suite page, tool pages, and Today/wiki activity streams.
