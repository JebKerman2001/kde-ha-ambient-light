"""Entrypoint for `python -m ambient_sync`."""

import sys

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
