"""Repository CLI entrypoint delegating to services.api.adaptive.bootstrap."""

import sys

from services.api.adaptive.bootstrap import main

__all__ = ["main"]

if __name__ == "__main__":
    sys.exit(main())
