"""Launcher of TC-32 (b): runs one command and reports its peak RSS (s04, R9).

Started by ``test_verify_large.py`` as
``python -I -S rss_launcher.py RESULT COMMAND [ARG...]``. It spawns ``COMMAND``, reaps
it with ``os.wait4`` and writes one line to ``RESULT`` (created, never overwritten):
the raw wait status, ``ru_maxrss`` as the kernel gives it, and the duration in
seconds. The output and the environment of the command are those of the launcher.

Why a launcher: on Linux the ``ru_maxrss`` of a child includes the peak RSS of the
memory image it had before ``execve``, that is the copy of the process that spawned
it. Spawned from the test process, which holds the rows it wrote, the figure grows
with the log whatever ``tracechain verify`` does. Spawned from this launcher, a fresh
interpreter without ``site`` that imports only ``os``, ``sys`` and ``time``, the
figure is the larger of the peak of the command and the small, constant peak of the
launcher. No value of the command is read or printed here.
"""

import os
import sys
import time

USAGE = "usage: rss_launcher.py RESULT COMMAND [ARG...]\n"


def main() -> int:
    if len(sys.argv) < 3:
        sys.stderr.write(USAGE)
        return 2
    result_path, command, *arguments = sys.argv[1:]
    started = time.monotonic()
    pid = os.posix_spawn(command, [command, *arguments], os.environ)
    reaped, status, usage = os.wait4(pid, 0)
    duration = time.monotonic() - started
    if reaped != pid:
        sys.stderr.write(f"rss_launcher: wait4 returned pid {reaped}, not {pid}\n")
        return 2
    with open(result_path, "x", encoding="ascii") as result:
        result.write(f"{status} {usage.ru_maxrss} {duration!r}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
