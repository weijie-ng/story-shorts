"""Run one command, and end it when the process that started this one ends, however it ends.

    python -I tether.py <command> [argument...]

The starter holds the other end of this process's stdin and writes nothing to it. The system closes that pipe when the
starter dies, a kill included, which runs no `finally`; the starter closes it to ask for the end. The command writes
where this process writes. It runs as a plain script, on the standard library only."""
import contextlib
import os
import signal
import subprocess
import sys
import threading

STOP_WAIT_S = 10  # then the command is killed


def main(command: list) -> int:
    try:
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL)
    except OSError as e:
        print(f"it could not be started ({e})", file=sys.stderr)
        return 1
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # after the start: Ctrl+C reaches the starter, which closes the pipe

    def end_with_the_starter():
        with contextlib.suppress(OSError):
            while os.read(0, 1024):  # not sys.stdin: a thread left in its buffer's lock would break the exit
                pass
        child.terminate()
        try:
            child.wait(STOP_WAIT_S)
        except subprocess.TimeoutExpired:
            child.kill()

    threading.Thread(target=end_with_the_starter, daemon=True).start()
    code = child.wait()
    return code - (1 << 32) if code >= 1 << 31 else code  # a Windows crash code, as sys.exit can pass it on


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
