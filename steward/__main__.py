"""steward 包入口：python -m steward"""

import sys

from .cli import main

if __name__ == "__main__":
    sys.exit(main())
