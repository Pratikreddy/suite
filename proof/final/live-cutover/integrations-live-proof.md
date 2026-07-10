# Live integration proof

Result: **pass**. All seven approved integration routes behaved correctly on the local production candidate at `127.0.0.1:8788`.

- Two final proof manifests were saved through the real Media collector. This created exactly two Media rows and two matching Palimpsest Father rows.
- Obsidian generated 668 Father notes, a 668-link index, a native Base, a relationship file, and a verified manifest. Every generated file hash matched. The temporary vault was removed after proof, while its database receipts were kept.
- The two Media proof records appeared in the Obsidian vault as Father notes. There were no approved file-backed attachments in the current Father data, so the correct binary attachment count was zero.
- Pratikr generated a valid, privacy-safe empty bundle. Zero is correct: no current Father row passes all public approval, trusted-state, privacy, and public-kind rules.
- Pratikr event pulling truthfully reported “unconfigured” and returned the expected safe `503` response. It did not pretend to pull data.
- No old rollback data, Tailscale, Matrix, credentials, commits, pushes, or deployments were touched.

Exact IDs, hashes, counts, and receipts are in `integrations-live-proof.json`.
