"""Loop watchdog: if the runner stops finishing cycles, restart it.

On 2026-10-27 at 18:00 UTC the runner froze inside a broker call with no
log line, no heartbeat and no exit - systemd only restarts a process that
DIES, so a live-but-stuck one stayed stuck for 17 hours until the daily
healthcheck noticed. Per-call timeouts (asyncio.wait_for) are the first
defence; this is the one that does not depend on the stuck call being
cancellable: a plain thread that watches the loop's pulse and, when it
stops, tells the user and exits so systemd (Restart=always) starts a clean
process.
"""

import os
import threading
import time

WATCHDOG_LIMIT_S = 600     # no finished cycle for this long = wedged
WATCHDOG_POLL_S = 30
EXIT_CODE = 70             # EX_SOFTWARE; any non-zero would restart us
HELPER_JOIN_S = 15         # the email / diagnosis may not hold up the exit


class LoopWatchdog:
    def __init__(self, limit_s=WATCHDOG_LIMIT_S, poll_s=WATCHDOG_POLL_S,
                 clock=time.monotonic, exit_fn=os._exit,
                 on_wedge=None, diagnose=None, helper_join_s=HELPER_JOIN_S):
        self._limit = limit_s
        self._poll = poll_s
        self._clock = clock
        self._exit = exit_fn
        self._on_wedge = on_wedge        # callable(age_s): tell the user
        self._diagnose = diagnose        # callable(age_s): log what it was stuck on
        self._helper_join_s = helper_join_s
        self._last = clock()
        self._fired = False
        self._stop = threading.Event()
        self._thread = None

    def pet(self) -> None:
        """The loop is alive. Call at the top and bottom of every cycle."""
        self._last = self._clock()

    def check(self) -> bool:
        """True if the loop has been silent too long (and the exit was taken)."""
        if self._fired:
            return False
        age = self._clock() - self._last
        if age < self._limit:
            return False
        self._fired = True
        self._fire(age)
        return True

    def _fire(self, age: float) -> None:
        print(f"WATCHDOG: no loop cycle finished for {age:.0f}s "
              f"(limit {self._limit}s) - exiting so systemd restarts the runner",
              flush=True)
        # Diagnosis first (it is what makes the next hang debuggable), then
        # the email; each in its own thread with a deadline, because the
        # thing that is stuck may be exactly what they touch.
        for helper in (self._diagnose, self._on_wedge):
            if helper is None:
                continue
            t = threading.Thread(target=self._run_helper, args=(helper, age),
                                 daemon=True)
            t.start()
            t.join(self._helper_join_s)
        self._exit(EXIT_CODE)

    @staticmethod
    def _run_helper(helper, age: float) -> None:
        # SystemExit too: report.send() signals a failed send that way.
        try:
            helper(age)
        except (Exception, SystemExit) as e:
            print(f"WATCHDOG: helper failed: {type(e).__name__}: {e}", flush=True)

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._watch, name="argus-watchdog",
                                        daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _watch(self) -> None:
        while not self._stop.wait(self._poll):
            if self.check():
                return
