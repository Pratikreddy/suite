# pratikr.com deploy proof - 2026-06-29

- Commit: `2764542` (`Ship analytics and Whis action polish`)
- Push: `origin/main` updated from `d6771f0` to `2764542`
- Vercel statuses:
  - `Vercel - pratikr`: success
  - `Vercel - pratikr-96at`: success
- Live page: `https://www.pratikr.com/data`
  - HTTP status: `200`
  - Vercel cache: `PRERENDER`
  - New animation markers present: `ds-source-badge`, `ds-stage-icon`, `ds-energy-core`
  - Removed old marker absent: `ds-human`
- Live Whis API: `https://www.pratikr.com/api/whis`
  - HTTP status: `200`
  - Model: `deepseek/deepseek-chat-v3-0324`
  - Test prompt action: `{ "type": "switch_data_type", "value": "maps" }`
  - Usage returned: `total_tokens=559`, `cost=0.000147304`

