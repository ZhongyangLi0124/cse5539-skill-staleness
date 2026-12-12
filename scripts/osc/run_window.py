#!/usr/bin/env python3
"""Run run_final7b.sh for at most CAP seconds, then kill its whole process
group (the run_batch python + its episode.py subprocesses + node/chromium).

Used by roll_debug.sh to bound each 1-hour debug-serve window. The batch is
resumable, so a killed window loses nothing: the next window skips the
cleanly-finished episodes and re-runs the rest.

argv: <cap_seconds> <runout_log_path>
prints  NATURAL rc=<n>   if run_final7b.sh finished on its own, or
        KILLED cap       if we hit the cap and killed the group.
"""
import os
import signal
import subprocess
import sys
import time

SCR = os.path.dirname(os.path.abspath(__file__))
cap = int(sys.argv[1])
runout_path = sys.argv[2]
driver = sys.argv[3] if len(sys.argv) > 3 else os.path.join(SCR, "..", "run_study2.sh")

with open(runout_path, "a") as runout:
    runout.write(f"\n----- window run start {time.strftime('%F %T')} -----\n")
    runout.flush()
    p = subprocess.Popen(
        ["bash", driver],
        stdout=runout,
        stderr=subprocess.STDOUT,
        start_new_session=True,   # new session/group so os.killpg hits the whole tree
        env=os.environ.copy(),
    )

t0 = time.time()
while True:
    rc = p.poll()
    if rc is not None:
        print(f"NATURAL rc={rc}")
        sys.exit(0)
    if time.time() - t0 >= cap:
        try:
            pgid = os.getpgid(p.pid)
            os.killpg(pgid, signal.SIGTERM)
            time.sleep(6)
            os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            pass
        print("KILLED cap")
        sys.exit(0)
    time.sleep(10)
