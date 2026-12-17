"""Everything that depends on the operating system.

The rest of ankify asks `current_platform()` and does not check the operating system
by itself. A new operating system needs one new subclass of `Platform`.
"""

import sys

from .base import Platform


def current_platform() -> Platform:
    if sys.platform == "darwin":
        from .macos import MacOS

        return MacOS()
    if sys.platform == "win32":
        from .windows import Windows

        return Windows()
    # Linux, and the closest match for every other Unix system.
    from .linux import Linux

    return Linux()


__all__ = ["Platform", "current_platform"]
