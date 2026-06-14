# Suite Canonical DBeaver ERD

Use `runtime/suite-v1.sqlite3` in DBeaver.

The persisted product schema is the item spine:

- center: `items`
- text: `item_text`
- connectors: `item_links`, `item_relations`
- labels: `item_tags`
- lifecycle: `item_events`
- gates: `item_exports`, `item_checks`

SQLite stores the connector lines as foreign keys. DBeaver colors are workspace UI metadata, not database schema, so this file is the color map to use when arranging the diagram.

```mermaid
flowchart LR
    items["items\ncanonical item spine"]
    item_text["item_text\nreadable/search text"]
    item_links["item_links\nopen targets + sources"]
    item_tags["item_tags\nlabels + grouping"]
    item_relations["item_relations\nparent/child links"]
    item_events["item_events\ncaptured/updated/verified"]
    item_exports["item_exports\npratikr/private gates"]
    item_checks["item_checks\nquality/privacy checks"]

    items --> item_text
    items --> item_links
    items --> item_tags
    items --> item_events
    items --> item_exports
    items --> item_checks
    items --> item_relations
    item_relations --> items

    classDef spine fill:#0f766e,stroke:#99f6e4,color:#ffffff,stroke-width:3px;
    classDef text fill:#1d4ed8,stroke:#bfdbfe,color:#ffffff,stroke-width:2px;
    classDef connector fill:#7c3aed,stroke:#ddd6fe,color:#ffffff,stroke-width:2px;
    classDef label fill:#ca8a04,stroke:#fef08a,color:#111827,stroke-width:2px;
    classDef lifecycle fill:#047857,stroke:#bbf7d0,color:#ffffff,stroke-width:2px;
    classDef gate fill:#be123c,stroke:#fecdd3,color:#ffffff,stroke-width:2px;

    class items spine;
    class item_text text;
    class item_links,item_relations connector;
    class item_tags label;
    class item_events lifecycle;
    class item_exports,item_checks gate;
```

## DBeaver Layout

1. Put `items` in the center.
2. Put `item_text` above it.
3. Put `item_links` and `item_relations` left/right.
4. Put `item_tags` below it.
5. Put `item_events`, `item_exports`, and `item_checks` on the bottom row.
6. Enable indexes and foreign keys in the diagram options.

Expected connector lines:

- `item_text.item_id -> items.item_id`
- `item_links.item_id -> items.item_id`
- `item_tags.item_id -> items.item_id`
- `item_relations.parent_item_id -> items.item_id`
- `item_relations.child_item_id -> items.item_id`
- `item_events.item_id -> items.item_id`
- `item_exports.item_id -> items.item_id`
- `item_checks.item_id -> items.item_id`
