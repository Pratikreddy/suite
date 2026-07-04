#!/usr/bin/env python3
"""Tiny stdio tool server for local Palimpsest retrieval.

Implements the small MCP JSON-RPC surface agents commonly need:
`initialize`, `tools/list`, and `tools/call`. It also supports a direct
`call` CLI mode for local verification without running a long-lived server.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Mapping


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.father.palimpsest_rag_access import get_palimpsest_packet, search_palimpsest  # noqa: E402


SERVER_INFO = {"name": "suite-palimpsest-rag", "version": "0.1.0"}
TOOLS = [
    {
        "name": "search_palimpsest",
        "description": "Search local/private Palimpsest RAG packets by query.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Search text."},
                "k": {"type": "integer", "minimum": 1, "maximum": 50, "default": 8},
                "kind": {"type": "string", "description": "Optional Palimpsest father kind filter, for example tweet."},
                "offline": {"type": "boolean", "description": "Skip the local HTTP endpoint and use local sqlite-vec vector search."},
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_palimpsest_packet",
        "description": "Lookup one Palimpsest packet by palimpsest_id or packet/doc id.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "id": {"type": "string", "description": "Palimpsest packet id."},
                "offline": {"type": "boolean", "description": "Skip the local HTTP endpoint and use local sqlite-vec metadata lookup."},
            },
            "required": ["id"],
        },
    },
]


def _as_text_content(payload: Mapping[str, Any]) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": json.dumps(payload, sort_keys=True)}]}


def call_tool(
    name: str,
    arguments: Mapping[str, Any] | None = None,
    *,
    offline_default: bool = False,
    collection_root: Path | None = None,
) -> dict[str, Any]:
    args = dict(arguments or {})
    offline = bool(args.pop("offline", offline_default))
    if name == "search_palimpsest":
        query = str(args.get("query") or "").strip()
        k = int(args.get("k") or 8)
        kind = str(args.get("kind") or "").strip()
        return search_palimpsest(query, k=k, kind=kind, offline=offline, collection_root=collection_root)
    if name == "get_palimpsest_packet":
        packet_id = str(args.get("id") or args.get("packet_id") or "").strip()
        return get_palimpsest_packet(packet_id, offline=offline, collection_root=collection_root)
    return {"schema_version": "suite-palimpsest-tool-error-v1", "status": "error", "error": f"unknown tool: {name}"}


def handle_request(request: Mapping[str, Any], *, offline_default: bool = False) -> dict[str, Any] | None:
    request_id = request.get("id")
    method = str(request.get("method") or "")
    params = request.get("params") if isinstance(request.get("params"), Mapping) else {}
    if not request_id and method.startswith("notifications/"):
        return None
    if method == "initialize":
        result = {
            "protocolVersion": "2024-11-05",
            "capabilities": {"tools": {}},
            "serverInfo": SERVER_INFO,
        }
    elif method == "tools/list":
        result = {"tools": TOOLS}
    elif method == "tools/call":
        name = str(params.get("name") or "")
        arguments = params.get("arguments") if isinstance(params.get("arguments"), Mapping) else {}
        result = _as_text_content(call_tool(name, arguments, offline_default=offline_default))
    elif method == "ping":
        result = {}
    else:
        return {"jsonrpc": "2.0", "id": request_id, "error": {"code": -32601, "message": f"method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _read_message() -> tuple[dict[str, Any] | None, str]:
    first = sys.stdin.buffer.readline()
    if not first:
        return None, "line"
    if first.lower().startswith(b"content-length:"):
        length = int(first.decode("ascii", "ignore").split(":", 1)[1].strip())
        while True:
            line = sys.stdin.buffer.readline()
            if line in {b"\r\n", b"\n", b""}:
                break
            if line.lower().startswith(b"content-length:"):
                length = int(line.decode("ascii", "ignore").split(":", 1)[1].strip())
        body = sys.stdin.buffer.read(length)
        return json.loads(body.decode("utf-8") or "{}"), "header"
    return json.loads(first.decode("utf-8") or "{}"), "line"


def _write_message(message: Mapping[str, Any], framing: str) -> None:
    body = json.dumps(message, separators=(",", ":"), sort_keys=True).encode("utf-8")
    if framing == "header":
        sys.stdout.buffer.write(f"Content-Length: {len(body)}\r\n\r\n".encode("ascii") + body)
    else:
        sys.stdout.buffer.write(body + b"\n")
    sys.stdout.buffer.flush()


def serve(*, offline_default: bool = False) -> int:
    while True:
        request, framing = _read_message()
        if request is None:
            return 0
        response = handle_request(request, offline_default=offline_default)
        if response is not None:
            _write_message(response, framing)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Tiny local Palimpsest RAG MCP/tool server")
    parser.add_argument("--offline", action="store_true", help="default tools to local sqlite-vec vector search, no local HTTP endpoint calls")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("serve", help="serve JSON-RPC/MCP over stdio")
    sub.add_parser("list-tools", help="print tool definitions as JSON")
    call = sub.add_parser("call", help="call one tool once and print JSON")
    call.add_argument("tool", choices=["search_palimpsest", "get_palimpsest_packet"])
    call.add_argument("--args", default="{}", help="JSON object of tool arguments")
    args = parser.parse_args(argv)
    command = args.command or "serve"
    if command == "list-tools":
        print(json.dumps({"tools": TOOLS}, indent=2, sort_keys=True))
        return 0
    if command == "call":
        try:
            tool_args = json.loads(args.args)
        except json.JSONDecodeError as error:
            print(json.dumps({"status": "error", "error": f"invalid --args JSON: {error}"}, indent=2, sort_keys=True))
            return 2
        if not isinstance(tool_args, dict):
            print(json.dumps({"status": "error", "error": "--args must be a JSON object"}, indent=2, sort_keys=True))
            return 2
        print(json.dumps(call_tool(args.tool, tool_args, offline_default=args.offline), indent=2, sort_keys=True))
        return 0
    return serve(offline_default=args.offline)


if __name__ == "__main__":
    raise SystemExit(main())
