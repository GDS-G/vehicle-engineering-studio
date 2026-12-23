"""Run the VES CLI and stop as soon as the program that started it goes away.

The parent holds this process's stdin open. When the parent exits for any reason, including a
crash, the pipe closes and the API stops, so no server with a live token is left behind.
"""

import os
import sys
import threading

from ves.cli import main


def exit_with_parent():
    sys.stdin.buffer.read()
    os._exit(0)  # SQLite transactions are atomic, so stopping mid-write leaves the old revision.


threading.Thread(target=exit_with_parent, daemon=True).start()
raise SystemExit(main())
