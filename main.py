"""Compatibility entrypoint for the AuctionMaster CLI."""

import sys


if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

from auctionmaster.cli import main


if __name__ == "__main__":
    main()
