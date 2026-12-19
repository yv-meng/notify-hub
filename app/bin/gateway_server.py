#!/usr/bin/env python3
"""gateway-kit 运行时入口：加载 core 与适配器，监听 /var/api/<app>.sock。"""

import argparse
import os
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE))

from core import run  # noqa: E402
from adapters import load_adapter  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", required=True)
    parser.add_argument("--adapter", default="wekan")
    args = parser.parse_args()
    data = Path(os.environ.get("DATA_DIR") or f"/usr/local/{args.app}/data")
    socket = os.environ.get("SOCKET_PATH") or f"/var/api/{args.app}.sock"
    return run(args.app, data, load_adapter(args.adapter), socket)


if __name__ == "__main__":
    sys.exit(main())
