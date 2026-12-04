"""Two Windows executables share one runtime and select their frontend by name."""
from pathlib import Path
import sys

if Path(sys.argv[0]).stem.casefold() == 'weread-exporter':
    from win_cli import main
else:
    from win_desktop import main

if __name__ == '__main__':
    sys.exit(main())
