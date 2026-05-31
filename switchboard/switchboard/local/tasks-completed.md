# Suite v1 Bric Ledger

This clean branch records only Suite v1 backend brics. Historical full-suite archive rows stay on archive/build branches.

## 2026-05-31T20:46:00+05:30 | Suite v1 clean backend branch
- Tags: suite-v1, clean-branch, backend
- Summary: Created the clean `suite-v1` branch with only four top-level roots: `documentation`, `agent-ops`, `palimpsest`, and `switchboard`.
- Changed Paths: documentation, agent-ops, palimpsest, switchboard
- Agent: Codex manager
- Tool: git worktree, unittest, switchboard brics registry
- Read Back: The branch must not inherit old archive/full-dump roots or keep old root `suite/` code. Backend code is namespaced under the three suite items.
- Scope Check: No UI, no media, no envs, no caches, no old archive roots.
- Notes:
  - Tests passed in clean layout with `PYTHONPATH=agent-ops:switchboard:palimpsest`.
  - P3-B02 media omission gate blocker was fixed before this branch was committed.
- Brick Entries:
  - suite-v1-phase1-governance-foundation | governance | programmatic | done | suite-v1-clean-branch-20260531 | Phase 1 governance contracts and walls present under agent-ops | wall_id=suite-v1-agent-ops | parent_wall_id=suite-v1-backend | evidence_path=agent-ops/suite/walls/work_ledger/ledger.py | closeout_state=green | wall_membership=phase1,agent-ops
  - suite-v1-p2-b01-git-transaction-contract | git-gateway | programmatic | done | suite-v1-clean-branch-20260531 | Git transaction contract present under switchboard | wall_id=suite-v1-switchboard-git | parent_wall_id=suite-v1-backend | evidence_path=switchboard/suite/walls/git_gateway/transactions.py | closeout_state=green | wall_membership=phase2,switchboard
  - suite-v1-p2-b02-git-account-routing | git-gateway | programmatic | done | suite-v1-clean-branch-20260531 | Git account routing present under switchboard | wall_id=suite-v1-switchboard-git | parent_wall_id=suite-v1-backend | depends_on=suite-v1-p2-b01-git-transaction-contract | evidence_path=switchboard/suite/walls/git_gateway/accounts.py | closeout_state=green | wall_membership=phase2,switchboard
  - suite-v1-p2-b03-pull-bundle-sync-lane | git-gateway | programmatic | done | suite-v1-clean-branch-20260531 | Pull-bundle sync lane present under switchboard | wall_id=suite-v1-switchboard-git | parent_wall_id=suite-v1-backend | depends_on=suite-v1-p2-b01-git-transaction-contract | evidence_path=switchboard/suite/walls/git_gateway/sync_lane.py | closeout_state=green | wall_membership=phase2,switchboard
  - suite-v1-p2-b04-commit-pr-lane | git-gateway | programmatic | done | suite-v1-clean-branch-20260531 | Commit and PR intent lane present under switchboard | wall_id=suite-v1-switchboard-git | parent_wall_id=suite-v1-backend | depends_on=suite-v1-p2-b01-git-transaction-contract,suite-v1-p2-b02-git-account-routing | evidence_path=switchboard/suite/walls/git_gateway/commit_lane.py | closeout_state=green | wall_membership=phase2,switchboard
  - suite-v1-p2-b05-no-pull-push-back-to-back-gate | git-gateway | programmatic | done | suite-v1-clean-branch-20260531 | Human lane gate present under switchboard | wall_id=suite-v1-switchboard-git | parent_wall_id=suite-v1-backend | depends_on=suite-v1-p2-b03-pull-bundle-sync-lane,suite-v1-p2-b04-commit-pr-lane | evidence_path=switchboard/suite/walls/git_gateway/gates.py | closeout_state=green | wall_membership=phase2,switchboard
  - suite-v1-p2-b06-switchboard-git-gateway-adapter | git-gateway | programmatic | done | suite-v1-clean-branch-20260531 | Thin Switchboard Git Gateway adapter present | wall_id=suite-v1-switchboard-git | parent_wall_id=suite-v1-backend | depends_on=suite-v1-p2-b05-no-pull-push-back-to-back-gate | evidence_path=switchboard/switchboard/git_gateway_adapter.py | closeout_state=green | wall_membership=phase2,switchboard
  - suite-v1-p3-b01-palimpsest-source-registry-bridge | source-registry | programmatic | done | suite-v1-clean-branch-20260531 | Palimpsest source bridge present | wall_id=suite-v1-palimpsest-source | parent_wall_id=suite-v1-backend | depends_on=suite-v1-p2-b06-switchboard-git-gateway-adapter | evidence_path=palimpsest/suite/walls/source_registry/palimpsest_bridge.py | closeout_state=green | wall_membership=phase3,palimpsest
  - suite-v1-p3-b02-raw-word-preservation | source-registry | programmatic | done | suite-v1-clean-branch-20260531 | Raw-word preservation lane present with media omission gate | wall_id=suite-v1-palimpsest-source | parent_wall_id=suite-v1-backend | depends_on=suite-v1-p3-b01-palimpsest-source-registry-bridge | evidence_path=palimpsest/suite/walls/source_registry/raw_preservation.py | closeout_state=green | wall_membership=phase3,palimpsest
  - suite-v1-p3-b03-source-policy-enforcement | source-registry | programmatic | done | suite-v1-clean-branch-20260531 | Source eligibility policy wall present with duplicate-ref denial and G5 raw/privacy gates | wall_id=suite-v1-palimpsest-source | parent_wall_id=suite-v1-backend | depends_on=suite-v1-p3-b01-palimpsest-source-registry-bridge,suite-v1-p3-b02-raw-word-preservation | evidence_path=palimpsest/suite/walls/source_registry/policy.py | closeout_state=green | wall_membership=phase3,palimpsest
  - suite-v1-p3-b04-ai-conversation-ingest | source-registry | programmatic | done | suite-v1-clean-branch-20260531 | AI conversation ingest manifest lane present with Suite source-id policy gate and artifact refs as lineage | wall_id=suite-v1-palimpsest-source | parent_wall_id=suite-v1-backend | depends_on=suite-v1-p3-b03-source-policy-enforcement | evidence_path=palimpsest/suite/walls/source_registry/ai_conversation_ingest.py | closeout_state=green | wall_membership=phase3,palimpsest
  - suite-v1-p3-b05-complaint-pattern-ingest | source-registry | programmatic | done | suite-v1-clean-branch-20260531 | Complaint and correction pattern lane present with raw words preserved by refs and cleaned operational output only | wall_id=suite-v1-palimpsest-source | parent_wall_id=suite-v1-backend | depends_on=suite-v1-p3-b04-ai-conversation-ingest | evidence_path=palimpsest/suite/walls/source_registry/complaint_patterns.py | closeout_state=green | wall_membership=phase3,palimpsest
  - suite-v1-p3-b06-palimpsest-rag-compatibility | source-registry | programmatic | done | suite-v1-clean-branch-20260531 | Palimpsest retrieval eligibility adapter present with redacted summary/source refs only | wall_id=suite-v1-palimpsest-source | parent_wall_id=suite-v1-backend | depends_on=suite-v1-p3-b03-source-policy-enforcement | evidence_path=palimpsest/suite/walls/source_registry/palimpsest_rag_policy.py | closeout_state=green | wall_membership=phase3,palimpsest
  - suite-v1-p3-b07-source-reconciliation | source-registry | programmatic | done | suite-v1-clean-branch-20260531 | Source reconciliation proof present with deterministic counts, refs, blockers, rejects, stale refs, and input hash | wall_id=suite-v1-palimpsest-source | parent_wall_id=suite-v1-backend | depends_on=suite-v1-p3-b04-ai-conversation-ingest,suite-v1-p3-b05-complaint-pattern-ingest,suite-v1-p3-b06-palimpsest-rag-compatibility | evidence_path=palimpsest/suite/walls/source_registry/reconcile.py | closeout_state=green | wall_membership=phase3,palimpsest
- Scope Entries:
  - root | dir | /Users/p/Desktop/suite-v1-build/documentation
  - root | dir | /Users/p/Desktop/suite-v1-build/agent-ops
  - root | dir | /Users/p/Desktop/suite-v1-build/palimpsest
  - root | dir | /Users/p/Desktop/suite-v1-build/switchboard
  - exclude | dir | archives
  - exclude | dir | suite
  - exclude | dir | blank-slate-refactor-review
  - exclude | file | documentation/2026-05-31-suite-manager-heartbeat.md
- Runtime:
  - healthcheck_command: PYTHONPATH=agent-ops:switchboard:palimpsest python3 -B -m unittest discover -s agent-ops/suite/tests -p 'test_*.py' && PYTHONPATH=agent-ops:switchboard:palimpsest python3 -B -m unittest discover -s switchboard/suite/tests -p 'test_*.py' && PYTHONPATH=agent-ops:switchboard:palimpsest python3 -B -m unittest discover -s palimpsest/suite/tests -p 'test_*.py'
  - monitoring_mode: clean suite-v1 backend branch
