"""REQ-012: Safe real-process probes of the acceptance harness itself."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from .harness import Checks, command, require


def exists(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


async def run_process_checks(work: Path, checks: Checks) -> None:
    # REQ-012: Outer harness cleanup is distinct from the tested CLI's own timeout.
    pid_file = work / "grandchild.pid"
    stubborn = "import signal,time; signal.signal(signal.SIGTERM,lambda *_:None); time.sleep(120)"
    program = (
        "import subprocess,sys,time,signal,pathlib; "
        "signal.signal(signal.SIGTERM,lambda *_:None); "
        f"child=subprocess.Popen([sys.executable,'-c',{stubborn!r}]); "
        "pathlib.Path(sys.argv[1]).write_text(str(child.pid)); time.sleep(120)"
    )
    start = time.monotonic()
    try:
        await command(
            [sys.executable, "-c", program, str(pid_file)], cwd=work, timeout=0.5
        )
    except TimeoutError:
        pass
    else:
        raise AssertionError("Stubborn harness child did not time out")
    require(
        pid_file.is_file() and not exists(int(pid_file.read_text())),
        "Stubborn descendant survived timeout",
    )
    require(time.monotonic() - start < 4, "Harness timeout cleanup exceeded bound")
    checks.passed(
        "harness-deadline",
        "Real stubborn child/descendant killed within bounded harness deadline",
    )
    for channel in ("stdout", "stderr"):
        start = time.monotonic()
        try:
            await command(
                [
                    sys.executable,
                    "-c",
                    f"import sys; sys.{channel}.write('x'*10000000)",
                ],
                cwd=work,
                output_limit=1024,
            )
        except AssertionError as error:
            require(
                "output cap" in str(error), "Output-cap cause was masked by cleanup"
            )
            require(not getattr(error, "__notes__", []), "Output-cap cleanup failed")
        else:
            raise AssertionError("Noisy child was not bounded")
        require(time.monotonic() - start < 4, "Full output pipe retained subprocess")
    checks.passed(
        "harness-output",
        "10MB stdout and stderr separately exceed caps, drain after kill and preserve failure cause",
    )
    orphan = work / "orphan.pid"
    exited_leader = (
        "import subprocess,sys,pathlib; "
        f"child=subprocess.Popen([sys.executable,'-c',{stubborn!r}],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL); "
        "pathlib.Path(sys.argv[1]).write_text(str(child.pid))"
    )
    result = await command([sys.executable, "-c", exited_leader, str(orphan)], cwd=work)
    require(
        result.returncode == 0 and not exists(int(orphan.read_text())),
        "Exited leader left a live descendant",
    )
    checks.passed(
        "harness-orphan",
        "Owned group cleanup also removes descendants after leader exits",
    )
    # Run the existing resource adapter tests through a bounded real subprocess.
    result = await command(
        [sys.executable, "-m", "unittest", "tests.test_hosted_limits"],
        cwd=Path(__file__).resolve().parents[2],
        timeout=30,
    )
    require(
        result.returncode == 0, "Existing hosted resource boundary regressions failed"
    )
    checks.passed(
        "hosted-resource-adapter",
        "Existing real worker timeout/output/archive metadata regressions pass; memory enforcement is Linux-only",
    )
