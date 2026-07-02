# Agent Ops Instructions

## GitHub Account Routing

- `gh` has two GitHub accounts on `github.com`: `pratikreddy9` and `Pratikreddy`.
- Default active account should remain `pratikreddy9` unless a specific repo requires `Pratikreddy`.
- Treat the Git remote owner as the authority for pushes and PRs. Folder location is only a hint.
- `/Users/p/Desktop/work` usually maps to `pratikreddy9`.
- `/Users/p/Desktop/main` usually maps to `Pratikreddy`.
- Known exceptions:
  - `/Users/p/Desktop/main/statements/switchboard` maps to `pratikreddy9/switchboard`.
  - `/Users/p/Desktop/work/slp/aichat/api_backend` maps to `Pratikreddy/ai-chat`.
  - `/Users/p/Desktop/work/claude-code-voice` maps to `Pratikreddy/claude-code-voice`.
- Before any GitHub push, commit, or PR:
  - Run `gh auth status`.
  - Run `git remote -v` in the repo.
  - Run `git config --local --get user.email` in the repo.
  - Confirm the `origin` owner matches the intended account.
- Do not rewrite remotes or switch to SSH aliases unless HTTPS auth fails or stricter credential separation is explicitly requested.
- Do not write README files from repo names alone. Inspect the local code, entrypoints, dependencies, and existing docs first.

## Palimpsest Verification Notes

- Streamlit UI checks should use `streamlit.testing.v1.AppTest` when localhost browser navigation is blocked.
- Token displays must treat provider `total_tokens` as the reported total. Cached, reasoning, tool, and other details are component/detail fields and must not be added again on top of the provider total.
- Meeting extraction rows must resolve from action status to the meeting id, manifest, compressed proxy video, transcript, screenshots, and artifact validation state.

## Suite Runtime Contract

- Postgres/Palimpsest is the durable source of truth. Redis, if introduced, is
  only a derived read-model cache for speed/status/time-series/card payloads.
- The fast path may be `Postgres/Palimpsest -> Redis cache -> API -> UI`, but
  the fallback path must always be `Redis miss/down/stale -> Postgres/Palimpsest
  direct read`.
- Never store business truth, annotation truth, finance truth, meeting truth, or
  system IDs only in Redis.
- Kafka-compatible orchestration / local Redpanda is a future action-event
  sequencing layer, not a UI-rendering shortcut. Do not install Redis, Kafka, or
  Redpanda without explicit approval.
- ClickHouse is disabled in the current Suite runtime. Do not start, probe,
  schedule, or mark ClickHouse work done without explicit user approval. If
  approved later, it can only be an analytical mirror populated from
  Postgres/Palimpsest, never durable truth.
- Normal product UI reads Palimpsest father projections. Child-table reads are
  admin/debug/source-detail exceptions and must be visibly labeled.
- Card and table surfaces must avoid overflow: use snippets, read-more,
  line-clamps, paging, and column pickers instead of giant text columns.
