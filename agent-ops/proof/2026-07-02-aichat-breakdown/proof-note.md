# AI Chats Breakdown Proof - 2026-07-02

## Issue

The AI chats tool showed `Breakdown unavailable.` even though `/api/palimpsest/tool/aichat` returned live compact counts.

## Root Cause

The compact first-paint endpoint returns top-level fields such as `chats`, `responses`, and `tokens`. The frontend renderer only accepted the older full-detail `breakdown.totals` shape.

## Fix

`frontend/suite.html` now adapts the compact shape into the same metric grid and labels source/model sections as deferred detail when the heavy child scan is not loaded.

## Proof

- `final-aichat-breakdown.jpg` shows the rendered AI chats card with `6,847` conversations, `132,173` responses, and `13.68M` provider tokens.
- Media row id: `30fe743db85d905c`
- Media lane: `screenshots`
- Compression mode: `original_lossless`
