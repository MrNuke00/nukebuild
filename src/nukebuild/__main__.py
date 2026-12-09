"""Module execution support: ``python -m nukebuild``."""

import sys

from nukebuild.cli.main import main

if __name__ == "__main__":
    sys.exit(main())
