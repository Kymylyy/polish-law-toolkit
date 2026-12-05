"""Watching the machine's memory, and stopping a long job before it hurts the server.

Why this exists.  PostgreSQL on this machine has died of memory three times in
a week - `0xC000012D`, `STATUS_COMMITMENT_LIMIT` in its log - and each time the
postmaster killed every backend and went into recovery, taking the other two
applications that use the same server down with it.  What kills it is not a
lack of *free RAM* but of *commit charge*: RAM plus the page file, committed
by every process and not yet released.  That is what is measured here, and
what a "working set" in a task manager does not show.

The same measurement serves two uses.  `python -m polish_law_toolkit pamiec` prints it
(and `--sprawdz` refuses to let a heavy step start below a threshold), and
`Brake` is what a long operation - the transfer, a backup, a restore - calls
between its units of work: it waits while memory is short, and ends the job
cleanly if it stays short.
"""

from __future__ import annotations

import ctypes
import os
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

GIB = 1024 ** 3

def _gib(name: str, default: float) -> int:
    try:
        return int(float(os.environ[name]) * GIB)
    except (KeyError, ValueError):
        return int(default * GIB)


#: Below this much commit left, a heavy step waits.  Below `STOP_FREE_BYTES`
#: for `STOP_AFTER_S` seconds, it ends.
#:
#: Calibrated on the trial transfer, and not where first guessed.  Two
#: gigabytes was the first choice, against the three deaths in the server's
#: log - and on this machine the free commit sits between 1.7 and 2.5 GB with
#: nothing of ours running (OneDrive, several Claude processes), so a step
#: told to wait for two would have waited for ever.  What the transfer itself
#: asks for is a few hundred megabytes; the line is therefore drawn well above
#: that and well below what the machine has idle.  Both move with
#: `POLISH_LAW_TOOLKIT_MEM_WARN_GB` and `POLISH_LAW_TOOLKIT_MEM_STOP_GB`.
WARN_FREE_BYTES = _gib("POLISH_LAW_TOOLKIT_MEM_WARN_GB", 1.25)
STOP_FREE_BYTES = _gib("POLISH_LAW_TOOLKIT_MEM_STOP_GB", 0.75)
STOP_AFTER_S = 60.0
POLL_S = 10.0


class MemoryExhausted(RuntimeError):
    """The machine stayed short of memory for long enough that the job stopped."""


@dataclass(frozen=True)
class Memory:
    commit_limit: int        # RAM + page file: what can be committed in all
    commit_free: int         # of which not yet committed
    physical_total: int
    physical_free: int

    @property
    def commit_used(self) -> int:
        return self.commit_limit - self.commit_free


class _MemoryStatus(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def read_memory() -> Memory:
    """The machine's memory now.  `ullTotalPageFile` is the commit limit."""
    if sys.platform != "win32":
        # Not the machine this was written for, and nothing here is worth a
        # dependency: report plenty, so that a brake never trips by mistake.
        pages = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
        return Memory(pages, pages, pages, pages)
    status = _MemoryStatus()
    status.dwLength = ctypes.sizeof(_MemoryStatus)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise OSError("GlobalMemoryStatusEx failed")
    return Memory(status.ullTotalPageFile, status.ullAvailPageFile,
                  status.ullTotalPhys, status.ullAvailPhys)


class _Counters(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong), ("PageFaultCount", ctypes.c_ulong),
        ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
        ("PrivateUsage", ctypes.c_size_t),
    ]


def processes(top: int = 8) -> list[tuple[str, int, int]]:
    """The processes holding the most private memory: `(name, pid, bytes)`.

    Private memory, not working set.  A working set counts a page shared by
    twenty processes twenty times - and PostgreSQL's backends share a great
    deal - so a sum of them says more than the machine has.
    """
    if sys.platform != "win32":
        return []
    from ctypes import wintypes

    kernel, psapi = ctypes.windll.kernel32, ctypes.windll.psapi
    kernel.OpenProcess.restype = wintypes.HANDLE
    pids = (wintypes.DWORD * 4096)()
    needed = wintypes.DWORD()
    if not psapi.EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(needed)):
        return []
    found: list[tuple[str, int, int]] = []
    for pid in pids[: needed.value // ctypes.sizeof(wintypes.DWORD)]:
        handle = kernel.OpenProcess(0x1000 | 0x0400, False, pid)   # QUERY_LIMITED | QUERY
        if not handle:
            continue
        try:
            counters = _Counters()
            counters.cb = ctypes.sizeof(_Counters)
            if not psapi.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
                continue
            buffer = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(len(buffer))
            name = "?"
            if kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                name = Path(buffer.value).name
            found.append((name, int(pid), int(counters.PrivateUsage)))
        finally:
            kernel.CloseHandle(handle)
    return sorted(found, key=lambda p: -p[2])[:top]


def private_by_name(name: str) -> int:
    """All the private memory of the processes called `name`."""
    return sum(size for proc, _pid, size in processes(top=4096)
               if proc.lower() == name.lower())


def describe(memory: Memory) -> str:
    return (f"commit wolny {memory.commit_free / GIB:5.2f} GB z {memory.commit_limit / GIB:5.2f} GB, "
            f"RAM wolny {memory.physical_free / GIB:5.2f} GB")


@dataclass
class Brake:
    """Called between units of work: waits while memory is short, ends if it stays so.

    The clocks and the reading are parameters because the behaviour - wait, and
    after a minute give up - is the thing worth testing, and nobody tests it
    by actually exhausting a machine.
    """

    warn_free: int = WARN_FREE_BYTES
    stop_free: int = STOP_FREE_BYTES
    stop_after: float = STOP_AFTER_S
    poll: float = POLL_S
    read: Callable[[], Memory] = read_memory
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], float] = time.monotonic
    say: Callable[[str], None] = print
    lowest: int = 1 << 62

    def checkpoint(self) -> Memory:
        memory = self.read()
        self.lowest = min(self.lowest, memory.commit_free)
        if memory.commit_free >= self.warn_free:
            return memory
        self.say(f"  pamięć: {describe(memory)} - czekam. Największe procesy: "
                 + ", ".join(f"{n} {s / GIB:.1f} GB" for n, _p, s in processes(5)))
        short_since = None
        while True:
            self.sleep(self.poll)
            memory = self.read()
            self.lowest = min(self.lowest, memory.commit_free)
            if memory.commit_free >= self.warn_free:
                self.say(f"  pamięć wróciła: {describe(memory)}")
                return memory
            if memory.commit_free < self.stop_free:
                short_since = short_since if short_since is not None else self.clock()
                if self.clock() - short_since >= self.stop_after:
                    raise MemoryExhausted(
                        f"Wolny commit poniżej {self.stop_free / GIB:.1f} GB od "
                        f"{self.stop_after:.0f} s ({describe(memory)}); kończę, żeby "
                        "nie przewrócić serwera. Wznów, gdy pamięć wróci.")
            else:
                short_since = None


# ------------------------------------------------------------------ the log

_CRASH = re.compile(r"zatrzymany przez wyj\w+ 0x[0-9A-Fa-f]+|trybie odzyskiwania|"
                    r"terminated by exception|in recovery mode")


def server_crashes(log_dir: Path, since: float) -> list[str]:
    """Lines in the server's log, written after `since`, that say it fell over."""
    found: list[str] = []
    if not log_dir.is_dir():
        return found
    for path in sorted(log_dir.glob("postgresql-*.log")):
        if path.stat().st_mtime < since:
            continue
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if _CRASH.search(line) and _written_after(line, since):
                found.append(f"{path.name}: {line.strip()[:160]}")
    return found


def _written_after(line: str, since: float) -> bool:
    """Whether a log line's own timestamp ("2026-10-02 21:55:14 CEST ...") is later."""
    try:
        return time.mktime(time.strptime(line[:19], "%Y-%m-%d %H:%M:%S")) >= since
    except ValueError:
        return True
