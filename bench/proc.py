"""Subprocess helpers that never leak a process tree.

``subprocess.run(timeout=...)`` signals only the direct child: on POSIX it
does ``process.kill(); process.wait()`` and leaves anything the child spawned
running. A grader timeout inside a mutation panel therefore left a mutated
solver spinning in a search loop forever — that orphan outlived its harness
by 21 hours, pinned one core at 100% and held the CPU package at 97 C.

Everything here runs the child as its own session/process-group leader, kills
the WHOLE group on timeout or interruption, reaps live groups at interpreter
exit, and (for single-threaded callers) asks the kernel to SIGKILL the child
if this process dies first — so even a SIGKILLed grader takes its workers down.

Stdlib only, POSIX-first (the bench targets Linux); on other platforms the
group operations degrade to killing the direct child.
"""

from __future__ import annotations

import atexit
import contextlib
import ctypes
import os
import signal
import subprocess
import sys
import threading

PR_SET_PDEATHSIG = 1
_POSIX = os.name == "posix"


def _load_libc():
    if not sys.platform.startswith("linux"):
        return None
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        return libc if hasattr(libc, "prctl") else None
    except OSError:  # pragma: no cover - best effort
        return None


# Loaded in the parent: a dlopen() after fork in a multithreaded program can
# deadlock, so the child hook below must not import or load anything.
_LIBC = _load_libc()

_LIVE: set[int] = set()
_LIVE_LOCK = threading.Lock()


def kill_group(pgid: int, sig: int = signal.SIGKILL) -> None:
    """Signal a whole process group (or just the pid off-POSIX). Never raises."""
    target = (lambda: os.killpg(pgid, sig)) if _POSIX else (lambda: os.kill(pgid, sig))
    with contextlib.suppress(ProcessLookupError, PermissionError, OSError):
        target()


@atexit.register
def _reap_live_groups() -> None:
    with _LIVE_LOCK:
        groups = list(_LIVE)
        _LIVE.clear()
    for pgid in groups:
        kill_group(pgid)


def _child_hook(parent_pid: int):
    """preexec (runs in the child): die with the parent, even on parent SIGKILL."""

    def hook() -> None:
        if _LIBC is not None:
            _LIBC.prctl(PR_SET_PDEATHSIG, signal.SIGKILL, 0, 0, 0)
        # The parent can die between fork() and prctl(); don't linger then.
        if os.getppid() != parent_pid:
            os._exit(1)

    return hook


def spawn(cmd, *, cwd=None, env=None, stdout=subprocess.PIPE,
          stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, text=None, encoding=None):
    """Start a long-running child with the same group + parent-death guards.

    Unlike ``run``, the caller owns the lifetime: reap the child and call
    ``release(pgid)`` so the atexit guard stops tracking a recycled group id.
    """
    argv = [str(c) for c in cmd]
    kwargs = {}
    if _POSIX:
        kwargs["start_new_session"] = True
        if _LIBC is not None and threading.active_count() == 1:
            kwargs["preexec_fn"] = _child_hook(os.getpid())
    child = subprocess.Popen(argv, cwd=str(cwd) if cwd else None, env=env,
                             stdin=stdin, stdout=stdout, stderr=stderr,
                             text=text, encoding=encoding, **kwargs)
    with _LIVE_LOCK:
        _LIVE.add(child.pid)
    return child


def release(pgid: int) -> None:
    """Stop tracking a long-running group once its leader has been reaped."""
    with _LIVE_LOCK:
        _LIVE.discard(pgid)


def run(cmd, *, cwd=None, env=None, timeout=None, input=None, stdin=None,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding=None):
    """Run cmd as its own process group; kill the group on timeout/interrupt.

    Raises ``subprocess.TimeoutExpired`` exactly like ``subprocess.run``
    (with whatever output was captured, including the text flushed before the
    kill), so callers keep their existing timeout handling.
    """
    argv = [str(c) for c in cmd]
    if input is not None and stdin is None:
        stdin = subprocess.PIPE
    kwargs = {}
    if _POSIX:
        kwargs["start_new_session"] = True
        # preexec_fn is only fork-safe while we are still single-threaded;
        # threaded callers still get the session + group kill.
        if _LIBC is not None and threading.active_count() == 1:
            kwargs["preexec_fn"] = _child_hook(os.getpid())
    proc = subprocess.Popen(argv, cwd=str(cwd) if cwd else None, env=env,
                           stdin=stdin, stdout=stdout, stderr=stderr,
                           text=text, encoding=encoding, **kwargs)
    pgid = proc.pid  # session leader: its process-group id is its own pid
    with _LIVE_LOCK:
        _LIVE.add(pgid)
    try:
        out, err = proc.communicate(input, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        kill_group(pgid)
        try:
            exc.stdout, exc.stderr = proc.communicate(timeout=5)
        except (subprocess.TimeoutExpired, OSError, ValueError):
            pass  # keep whatever subprocess.run already captured
        raise
    except BaseException:
        kill_group(pgid)
        raise
    finally:
        with _LIVE_LOCK:
            _LIVE.discard(pgid)
        # The leader is done (or dying): take any straggler that still holds
        # a pipe or spins. Done before wait() so the pid cannot be recycled.
        kill_group(pgid)
        with contextlib.suppress(Exception):
            proc.wait(timeout=5)
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)
