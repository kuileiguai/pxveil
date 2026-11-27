#!/usr/bin/env python
"""用 Python 启动数字人服务，不需要先进 PowerShell 或激活虚拟环境。

    python run.py                  # http://127.0.0.1:8000
    python run.py --port 8012      # 换个端口
    python run.py --reload         # 改代码自动重启（开发用）
    python run.py --host 0.0.0.0   # 局域网可访问

为什么要有这个文件：`run.ps1` 只能在 PowerShell 里跑，而且得先激活 `.venv`，
否则会用错解释器、缺依赖。这里不管你用哪个 python 启动，都先检查自己是不是
`.venv` 里的那个；不是就换成它再继续。

换解释器为什么用子进程而不是 `os.execv`：Windows 上 `.venv/Scripts/python.exe`
只是个转发器（真正的解释器在 `pyvenv.cfg` 的 `home` 里），`execve` 它会直接
崩在访问冲突（0xC0000005），进程无声退出。`subprocess` 走的是正常 CreateProcess
路径，没有这个问题。Ctrl+C 由下面的信号转发保证。
"""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
VENV_PYTHON = ROOT / ".venv" / "Scripts" / "python.exe" if os.name == "nt" else ROOT / ".venv" / "bin" / "python"

# Set once we have already switched interpreters, so a broken venv cannot send
# us into an exec loop.
_SWITCHED = "AVATAR_VENV_SWITCHED"

# Set once this process (or an ancestor launcher) already owns the job object.
_IN_JOB = "AVATAR_IN_JOB"

# Keeping the job handle alive is the whole point: closing it (which Windows
# does even on a hard kill) terminates every process inside the job.
_JOB_HANDLE = None


def _join_job_object() -> None:
    """Put this process in a job that dies with it.

    The launcher is the root of everything uvicorn starts, so binding *itself*
    (not just the child) covers `--reload` too: the reloader and its
    `multiprocessing` worker are both descendants, and a plain
    `AssignProcessToJobObject` on the child misses them — the worker escaped the
    job and kept holding the port after a hard kill.

    Assigning self is also the only variant Windows allows unconditionally:
    assigning a child that already belongs to a job (this terminal's) fails
    with `ERROR_ACCESS_DENIED`.

    Called before the venv relaunch, so the outer launcher owns the handle and
    the child inherits membership. Killing the outer launcher then closes the
    handle and takes the whole tree down, reloader included.
    """
    if os.name != "nt" or os.environ.get(_IN_JOB):
        return
    global _JOB_HANDLE
    try:
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("PerProcessUserTimeLimit", ctypes.c_int64),
                ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", wintypes.DWORD),
                ("MinimumWorkingSetSize", ctypes.c_size_t),
                ("MaximumWorkingSetSize", ctypes.c_size_t),
                ("ActiveProcessLimit", wintypes.DWORD),
                ("Affinity", ctypes.c_size_t),
                ("PriorityClass", wintypes.DWORD),
                ("SchedulingClass", wintypes.DWORD),
            ]

        class IO_COUNTERS(ctypes.Structure):
            _fields_ = [
                ("ReadOperationCount", ctypes.c_uint64),
                ("WriteOperationCount", ctypes.c_uint64),
                ("OtherOperationCount", ctypes.c_uint64),
                ("ReadTransferCount", ctypes.c_uint64),
                ("WriteTransferCount", ctypes.c_uint64),
                ("OtherTransferCount", ctypes.c_uint64),
            ]

        class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
            _fields_ = [
                ("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION),
                ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", ctypes.c_size_t),
                ("JobMemoryLimit", ctypes.c_size_t),
                ("PeakProcessMemoryUsed", ctypes.c_size_t),
                ("PeakJobMemoryUsed", ctypes.c_size_t),
            ]

        job = kernel32.CreateJobObjectW(None, None)
        if not job:
            return

        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        info.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
        if not kernel32.SetInformationJobObject(
            job, 9, ctypes.byref(info), ctypes.sizeof(info)
        ):
            kernel32.CloseHandle(job)
            return

        PROCESS_SET_QUOTA = 0x0100
        PROCESS_TERMINATE = 0x0001
        handle = kernel32.OpenProcess(PROCESS_SET_QUOTA | PROCESS_TERMINATE, False, os.getpid())
        if not handle:
            kernel32.CloseHandle(job)
            return
        assigned = kernel32.AssignProcessToJobObject(job, handle)
        kernel32.CloseHandle(handle)
        if not assigned:
            kernel32.CloseHandle(job)
            return
        _JOB_HANDLE = job
        os.environ[_IN_JOB] = "1"
    except (OSError, AttributeError, ImportError):
        # Not fatal: Ctrl+C and `taskkill /T` still shut down cleanly; we only
        # lose the guarantee for a bare `Stop-Process`/Task Manager kill.
        pass


def _force_utf8() -> None:
    """Make Chinese help text readable under a GBK console.

    Without this, `python run.py --help` prints mojibake on a default Windows
    code page, because argparse writes before any child process sets the env.
    """
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def _same_file(a: Path, b: Path) -> bool:
    try:
        return a.resolve() == b.resolve()
    except OSError:
        return False


def in_venv() -> bool:
    return _same_file(Path(sys.executable), VENV_PYTHON)


def relaunch_in_venv(argv: list[str]) -> int:
    """Run this same script with the venv interpreter and mirror its exit code."""
    env = dict(os.environ, **{_SWITCHED: "1", "PYTHONIOENCODING": "utf-8"})
    command = [str(VENV_PYTHON), str(Path(__file__).resolve()), *argv]
    # A new process group is what makes `CTRL_BREAK_EVENT` addressable in
    # `_supervise`; without it Windows raises instead of forwarding.
    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    try:
        # Same console group, inherited stdio: uvicorn's banner and logs land
        # where the operator is already looking.
        child = subprocess.Popen(command, env=env, cwd=str(ROOT), creationflags=flags)
    except OSError as error:
        print(f"启动虚拟环境失败：{error}", file=sys.stderr)
        print(f"也可以直接运行：{VENV_PYTHON} {Path(__file__).name}", file=sys.stderr)
        return 1
    return _supervise(child)


def _supervise(child: subprocess.Popen) -> int:
    """Wait for the server, forwarding Ctrl+C so uvicorn shuts down cleanly.

    The wait is a 0.5s poll loop rather than one `child.wait()`: on Windows a
    bare `WaitForSingleObject(INFINITE)` never returns to the interpreter, so
    the SIGINT handler below would not run until the server exited on its own —
    i.e. Ctrl+C looked dead. Polling gives the handler a chance every tick.

    The child is started in its own process group, which makes Windows ignore
    Ctrl+C for it; `CTRL_BREAK_EVENT` is the signal it does receive, and uvicorn
    maps it to the same graceful shutdown path as SIGTERM.
    """
    stopping = {"now": False}

    def forward(signum, _frame):
        if stopping["now"]:
            return
        stopping["now"] = True
        try:
            child.send_signal(signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGINT)
        except (OSError, ValueError):
            pass

    previous = None
    try:
        previous = signal.signal(signal.SIGINT, forward)
    except (ValueError, OSError):
        pass

    try:
        while True:
            try:
                code = child.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                if stopping["now"]:
                    _force_stop(child)
                    return 0
                continue
            # uvicorn re-raises the signal it captured, so a child stopped this
            # way exits 3 even though it shut down cleanly. We asked for the
            # stop, so this is a success, not a failure.
            return 0 if stopping["now"] else code
    except KeyboardInterrupt:
        # No handler installed (non-main thread, or a shell that ignores our
        # registration): fall through to the escalation below.
        stopping["now"] = True
    finally:
        if previous is not None:
            try:
                signal.signal(signal.SIGINT, previous)
            except (ValueError, OSError):
                pass

    _force_stop(child)
    return 0


def _force_stop(child: subprocess.Popen) -> int:
    """Give the server a moment to close the port, then insist."""
    try:
        return child.wait(timeout=8)
    except subprocess.TimeoutExpired:
        child.terminate()
        try:
            return child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            return child.wait()


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="run.py",
        description="启动数字人舞台 + 管理台。",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "示例：\n"
            "  python run.py --port 8012\n"
            "  python run.py --reload\n"
            "  python run.py --host 0.0.0.0 --port 8000\n"
        ),
    )
    parser.add_argument("--port", "-p", type=int, default=int(os.environ.get("AVATAR_PORT", 8000)),
                        help="监听端口（默认 8000，可用环境变量 AVATAR_PORT 覆盖）")
    parser.add_argument("--host", "-H", default=os.environ.get("AVATAR_HOST", "127.0.0.1"),
                        help="监听地址（默认 127.0.0.1；0.0.0.0 表示局域网可访问）")
    parser.add_argument("--reload", "-r", action="store_true", help="改代码自动重启（开发用）")
    parser.add_argument("--no-browser", action="store_true", help="启动后不自动打开浏览器")
    return parser.parse_args(argv)


def check_dependencies() -> None:
    """Fail with an actionable message instead of a traceback at import time."""
    missing = []
    for module, package in (("fastapi", "fastapi"), ("uvicorn", "uvicorn[standard]")):
        try:
            __import__(module)
        except ImportError:
            missing.append(package)
    if missing:
        sys.exit(
            "缺少依赖：" + "、".join(missing) + "\n"
            f"安装：{VENV_PYTHON} -m pip install " + " ".join(f'"{name}"' for name in missing)
        )


def main(argv: list[str] | None = None) -> int:
    _force_utf8()
    args = parse_args(argv if argv is not None else sys.argv[1:])
    _join_job_object()
    if not VENV_PYTHON.is_file():
        print(f"缺少虚拟环境：{VENV_PYTHON}", file=sys.stderr)
        print("先运行：", file=sys.stderr)
        print("  python -m venv .venv", file=sys.stderr)
        print(
            r'  .venv\Scripts\python.exe -m pip install fastapi "uvicorn[standard]" '
            "pywin32 edge-tts pypinyin numpy",
            file=sys.stderr,
        )
        return 1
    if not in_venv() and not os.environ.get(_SWITCHED):
        return relaunch_in_venv(sys.argv[1:] if argv is None else argv)

    check_dependencies()

    # The server resolves assets/ and var/ relative to its own file, but several
    # tools and tests write to the working directory, so pin it to the project.
    os.chdir(ROOT)
    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    # Make `import server...` work no matter where the launcher was invoked from.
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))

    import uvicorn

    shown_host = "127.0.0.1" if args.host in ("0.0.0.0", "::") else args.host
    print(f"数字人舞台：http://{shown_host}:{args.port}/", flush=True)
    print(f"管理台    ：http://{shown_host}:{args.port}/admin", flush=True)
    if args.host in ("0.0.0.0", "::"):
        print(f"（已监听 {args.host}，局域网内可用本机 IP 访问）", flush=True)
    print("按 Ctrl+C 停止。", flush=True)

    if not args.no_browser and not args.reload:
        _open_browser_later(f"http://{shown_host}:{args.port}/")

    try:
        uvicorn.run(
            "server.app:app",
            host=args.host,
            port=args.port,
            reload=args.reload,
            reload_dirs=[str(ROOT / "server"), str(ROOT / "admin"), str(ROOT / "web")] if args.reload else None,
            log_level="info",
        )
    except KeyboardInterrupt:
        pass
    return 0


def _open_browser_later(url: str, delay: float = 1.2) -> None:
    """Open the stage once the server is actually listening."""
    import threading
    import time
    import webbrowser

    def worker() -> None:
        time.sleep(delay)
        try:
            webbrowser.open(url)
        except Exception:
            pass

    threading.Thread(target=worker, daemon=True).start()


if __name__ == "__main__":
    raise SystemExit(main())
