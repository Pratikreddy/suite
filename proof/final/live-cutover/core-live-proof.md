# Live cutover core proof

Result: **pass**. The clean production candidate is running on `127.0.0.1:8788` with one web process, one orchestrator, and healthy capped PostgreSQL, Redis, and Redpanda services.

- Agent Ops is database truth: 22 distinct current rows and 22 Father links. The authenticated cutover proof was created, replayed idempotently, read back, and found through Father search.
- The local tweet-referenced repository corpus was inventoried without executing repository code: 216 observed, 214 verified repository identities and checkouts, and 2 explicit review candidates. A second run created no duplicate mentions or checkouts. The corpus fingerprint did not change.
- Repository API/UI totals are database-derived: 214 repositories, 216 mentions, 214 verified checkouts, and 2 review/unresolved. Cursor pages return 100, 100, and 14 unique rows with zero GET writes.
- The noop job completed through three ordered events, three delivered outbox messages, and three inbox receipts.
- All 14 collectors are honest: Media succeeded for the two proof manifests; the other 13 are recorded as unconfigured and were not called.
- Historical AI chats, historical exports, old Palimpsest projections, and old derived X rows were not imported. Current integration proof receipts were generated only from the clean Father.
- Default-deny auth, same-origin CORS, foreign-origin denial, local-path rejection, stale-cookie replacement, invalid-bearer denial, and dual-auth rejection all passed.
- The final Chrome cutover seal contains 17 hash-verified screenshots with zero console errors, failed requests, overflow, path leaks, or secret leaks.
- Rollback stores, raw sources, Matrix, and Tailscale were still untouched at this proof checkpoint.
- The private reset receipt and temporary recovery packet were fingerprinted in the proof and Agent Ops evidence before their required final deletion.

Exact counts, IDs, hashes, and receipts are in `core-live-proof.json` and `integrations-live-proof.json`.
