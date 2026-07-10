# Configured collector runtime

Collectors are opt-in. With `SUITE_COLLECTORS_CONFIG` blank, the runtime starts
none. The referenced JSON file must use this shape:

```json
{
  "schema_version": "suite-runtime-collectors-v1",
  "collectors": [
    {
      "name": "x-approved-export",
      "lane": "x",
      "provider": "local_json",
      "configuration_key": "x:approved-export",
      "input_path": "/explicit/operator/configured/x-export.jsonl",
      "interval_seconds": 300,
      "limit": 100,
      "required_env": []
    }
  ]
}
```

Only the bounded PostgreSQL `LocalJsonProvider` is admitted by this runtime
contract. Unknown lanes, duplicate names, missing files, unsafe intervals, or
blank required credential environment variables fail setup. Checkpoints and
run receipts live in PostgreSQL; the supervisor never creates file cursors.
