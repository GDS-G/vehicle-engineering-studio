"""Run the VES CLI and stop as soon as the program that started it goes away.

The parent holds this process's stdin open. When the parent exits for any reason, including a
crash, the pipe closes and the API stops, so no server with a live token is left behind.
"""

import os
import sys
import threading
import time

from ves.cli import main


def wait_for_parent():
    if sys.platform != "win32":
        sys.stdin.buffer.read()
        return
    # On Windows a blocked read holds the pipe, and any other call that touches stdin waits for it.
    # Peeking returns at once, and fails when the parent has closed its end.
    import _winapi
    import msvcrt

    pipe = msvcrt.get_osfhandle(sys.stdin.fileno())
    try:
        while True:
            _winapi.PeekNamedPipe(pipe, 0)
            time.sleep(0.5)
    except OSError:
        return


def exit_with_parent():
    wait_for_parent()
    os._exit(0)  # SQLite transactions are atomic, so stopping mid-write leaves the old revision.


threading.Thread(target=exit_with_parent, daemon=True).start()
raise SystemExit(main())
