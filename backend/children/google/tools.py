"""Google child-lane tool entrypoints."""

from __future__ import annotations

import argparse
import json

from backend.children.google import oauth_inventory
from backend.children.google.contract import CONTRACT

TOOLS = CONTRACT["tools"]


def main() -> int:
    parser = argparse.ArgumentParser(description="Google source-lane tools")
    parser.add_argument("command", choices=["auth-url", "auth-server", "inventory"])
    args = parser.parse_args()
    if args.command == "auth-url":
        print(oauth_inventory.auth_url())
    elif args.command == "auth-server":
        oauth_inventory.serve_auth()
    elif args.command == "inventory":
        print(json.dumps(oauth_inventory.summarize(oauth_inventory.inventory()), indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    main()
