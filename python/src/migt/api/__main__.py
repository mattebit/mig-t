"""``python -m migt.api``: zero-dependency dev server for the MIG-T API."""

from __future__ import annotations

import argparse
from pathlib import Path

from migt.api.http_server import serve


def main() -> None:
    parser = argparse.ArgumentParser(prog="migt.api", description="MIG-T API dev server")
    parser.add_argument("--testdata", default="testdata",
                        help="testdata directory (contains msg_def.json and tests/)")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    serve(Path(args.testdata), args.host, args.port)


if __name__ == "__main__":
    main()
