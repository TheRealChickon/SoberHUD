"""Validate one Sober window before input or session-scoped recovery."""
from __future__ import annotations

import http.client
import os
import re
import select
import socket
import struct
import subprocess
import sys
import threading
import time
from pathlib import Path

from sober_session import APP, Game, Log, sober_process


class Finished(Exception):
    pass


def rpc(lease, action, pid=0):
    """Call only the small Lua interface installed with this helper."""
    if not re.fullmatch(r"[a-f0-9]{24}", lease) or not re.fullmatch("[a-z]+", action) or type(pid) is not int:
        raise ValueError("Invalid request")
    runtime = os.environ["XDG_RUNTIME_DIR"]
    session = os.environ["HYPRLAND_INSTANCE_SIGNATURE"]
    if "/" in session or not session:
        raise Finished
    path = str(Path(runtime) / "hypr" / session / ".socket.sock")
    message = f'/repl return soberKeepPulse("{lease}","{action}",{pid})'.encode("ascii")
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(1.3)
        sock.connect(path)
        _, uid, _ = struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
        if uid != os.getuid():
            raise Finished
        sock.sendall(message)
        response = sock.recv(192).decode("ascii", "replace").strip()
    if response in ("off", "stopped"):
        raise Finished
    if not re.fullmatch(r"[a-z]+(?: [1-9][0-9]{0,9})?", response):
        raise ConnectionError("Compositor unavailable")
    return response


def running():
    data = subprocess.run(["/usr/bin/flatpak", "ps", "--columns=application,instance"],
                          capture_output=True, timeout=4, check=True, text=True)
    return {f[1] for l in data.stdout.splitlines() if len(f := l.split()) >= 2 and f[0] == APP}


def reachable():
    # Probe only after a failure. No login, cookies, account ID, or server ID.
    conn = http.client.HTTPSConnection("www.roblox.com", timeout=4)
    try:
        conn.request("HEAD", "/robots.txt", headers={"User-Agent": "SoberSession/1"})
        return 200 <= conn.getresponse().status < 500
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def launch(game: Game, same_server):
    """Obtain the exact Flatpak instance ID, even when the window opens much later."""
    read_fd, write_fd = os.pipe2(os.O_CLOEXEC)
    env = {k: v for k, v in os.environ.items() if k not in (
        "XDG_ACTIVATION_TOKEN", "DESKTOP_STARTUP_ID", "HL_INITIAL_WORKSPACE_TOKEN"
    )}
    try:
        try:
            # A Roblox URI needs no local file grants. A stale document
            # portal mount would otherwise abort the launch in bubblewrap.
            child = subprocess.Popen(
                ["/usr/bin/flatpak", "run", "--no-documents-portal",
                 f"--instance-id-fd={write_fd}", APP, "--", game.uri(same_server)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                pass_fds=(write_fd,), start_new_session=True, env=env, cwd=Path.home())
        finally:
            os.close(write_fd)
        ready, _, _ = select.select([read_fd], [], [], 6)
        value = os.read(read_fd, 80).decode("ascii", "replace").strip() if ready else ""
        return child, value if re.fullmatch(r"\d{1,20}", value) else None
    finally:
        os.close(read_fd)


def match(status, word):
    tag, _, pid = status.partition(" ")
    if tag == word and pid.isdecimal():
        return int(pid)
    return None


class Decision:
    """Let Sober finish its own teleport or reconnect before intervening."""
    def __init__(self):
        self.loss_since = self.gone_since = None
        self.lost_seq = -1
        self.lost_attempt = -1
        self.prompt_at = None
        self.probe_at = 0

    def observe(self, state, alive, now):
        if state.game is None or state.blocked or state.ended:
            return "stop"
        if not alive:
            if self.gone_since is None:
                self.gone_since = now
            return "rejoin" if now - self.gone_since >= 5 else "wait"
        self.gone_since = None
        if not state.lost and not state.fatal:
            self.loss_since = None
            return "online" if state.connected else "wait"
        if (self.loss_since is None or self.lost_seq != state.sequence
                or self.lost_attempt != state.attempt):
            self.loss_since, self.lost_seq = now, state.sequence
            self.lost_attempt = state.attempt
            self.prompt_at, self.probe_at = None, 0
        if (state.lost == 277 and not state.pending and not state.fatal
                and self.prompt_at is None and now - self.loss_since >= 5):
            return "prompt" if now >= self.probe_at else "wait"
        since = self.loss_since if self.prompt_at is None else self.prompt_at
        return "close" if now - since >= 24 else "wait"


class Keeper:
    def __init__(self, lease):
        self.lease = lease
        self.current = None
        self.game = None
        self.child = None
        self.failures = 0
        self.skip_instance = False
        self.next_try = 0
        self.good_since = 0
        self.closing = False
        self.closing_attempt = None
        self.decision = Decision()

    def send(self, action="poll", pid=0):
        # A compositor frame stall during a read or a heartbeat is not a
        # cancellation. Never blindly replay a launch, close or click.
        if action not in {"poll", "online", "waiting", "offline", "launching", "standby",
                          "disconnected", "closing"}:
            return rpc(self.lease, action, pid)
        for delay in (.25, .5, 1, 2):
            try:
                return rpc(self.lease, action, pid)
            except OSError:
                time.sleep(delay)
        return rpc(self.lease, action, pid)

    def done(self, reason="stop"):
        self.send(reason)
        raise Finished

    def network_ready(self):
        # A DNS lookup can outlast the socket timeout when a link is down.
        # Keep the original lease alive during it. A manual stop still wins.
        result = []
        probe = threading.Thread(target=lambda: result.append(reachable()), daemon=True)
        probe.start()
        while probe.is_alive():
            probe.join(4)
            if probe.is_alive():
                self.send()
        return bool(result and result[0])

    def instances(self):
        # Flatpak may temporarily be unavailable while the desktop or
        # session bus is busy. An unknown inventory is never an empty one.
        while True:
            try:
                return running()
            except (OSError, subprocess.SubprocessError):
                self.send()
                time.sleep(2)

    def initial(self):
        # A window can precede a game by minutes. Never run a detector or
        # attempt recovery for a launcher, login screen or deliberate leave.
        for _ in range(60):
            status = self.send()
            pid = match(status, "live")
            if not pid:
                self.done("changed")
            proc = sober_process(pid)
            if not proc:
                time.sleep(2)
                continue
            try:
                log = Log(proc)
            except (OSError, ValueError):
                time.sleep(2)
                continue
            try:
                while True:
                    state = log.read()
                    if (state.game and not (state.ended or state.blocked) and
                            (state.connected or state.lost or state.fatal)):
                        op = "online" if state.connected else "disconnected"
                        if self.send(op, pid) == f"live {pid}":
                            self.current, self.game = log, state.game
                            self.good_since = time.monotonic()
                            return
                        break
                    if self.send("standby", pid) != f"live {pid}":
                        break
                    time.sleep(2)
                    if sober_process(pid) != proc:
                        break
            finally:
                if self.current is not log:
                    log.close()
            time.sleep(2)
        self.done("unsupported")

    def monitor(self):
        log = self.current
        pid = log.process.pid
        status = self.send()
        proc = sober_process(pid)
        alive = proc == log.process
        if proc and not alive:
            self.done("changed")
        state = log.read()
        if self.child is not None:
            self.child.poll()
        if state.game and state.game != self.game:
            if self.closing or not self.game.same_experience(state.game):
                self.done("changed")
            # Log.read can consume a teleport and the next disconnect or
            # crash in one pass. Always select the last completed load.
            self.game = state.game
            self.skip_instance = False
        if state.connected:
            self.skip_instance = False
        elif state.server_closed and not state.pending:
            self.skip_instance = True
        now = time.monotonic()
        if self.closing:
            # After our own addressed close, a normal leave is expected.
            if (state.blocked or self.closing_attempt != state.attempt
                    or (state.pending and state.user and state.user != self.game.user)):
                self.done("changed")
            if alive:
                if now - self.closing > 30:
                    self.done("blocked")
                return
            if now - self.closing < 3:
                return
            return self.recover()
        if status == "many" or (not alive and status == f"live {pid}"):
            # A missing /proc or Flatpak read alone is insufficient proof
            # of exit while the exact same mapped client is still present.
            self.decision.gone_since = None
            self.send("waiting")
            return
        decision = self.decision.observe(state, alive, now)
        if decision == "stop":
            self.done()
        if decision == "online":
            if now - self.good_since > 180:
                self.failures = 0
            if status == f"live {pid}":
                self.send("online", pid)
            elif status == "missing" and self.decision.gone_since is None:
                # A disappearing surface by itself isn't evidence of a crash.
                self.send("waiting")
        elif decision == "wait":
            self.send("waiting")
        elif decision == "prompt":
            self.decision.probe_at = now + 12
            if (status == f"live {pid}" and self.send("check", pid) == status
                    and self.network_ready() and running() == {log.process.instance}
                    and sober_process(pid) == log.process
                    and log.read().lost == 277 and state.game == self.game
                    and state.sequence == self.decision.lost_seq and state.attempt == self.decision.lost_attempt
                    and not state.pending
                    and not state.ended and not state.blocked and not state.fatal):
                result = self.send("retry", pid)
                if result == "checking":
                    self.decision.prompt_at = time.monotonic()
                elif result == "grace":
                    # The standalone controller has no dialog clicker.
                    self.decision.prompt_at = self.decision.loss_since
        elif decision == "close":
            if now < self.decision.probe_at:
                return
            self.decision.probe_at = now + 12
            # Never close a different game or an ambiguous/missing window.
            if status != f"live {pid}" or self.send("check", pid) != status or not self.network_ready():
                return
            if (running() != {log.process.instance} or sober_process(pid) != log.process
                    or self.decision.observe(log.read(), True, time.monotonic()) != "close"):
                return
            try:
                result = self.send("close", pid)
            except OSError:
                # The close may have landed just before a socket timeout.
                # Ask the controller whether it parked this exact window.
                result = self.send("closing", pid)
            if result == "closing":
                self.closing = time.monotonic()
                self.closing_attempt = state.attempt
        elif decision == "rejoin":
            self.recover()

    def recover(self):
        if self.current is not None:
            self.current.close()
            self.current = None
        self.closing = False
        same_server = not self.skip_instance
        waiting = "waiting"
        while True:
            status = self.send(waiting)
            if status != "missing":
                self.done("changed")
            if time.monotonic() < self.next_try:
                time.sleep(1.5)
                continue
            if self.instances():
                # No launch while a user-controlled Sober instance is open.
                for _ in range(6):
                    time.sleep(1)
                    if self.send() != "missing":
                        self.done("changed")
                    if not self.instances():
                        break
                else:
                    self.done("blocked")
            if not self.network_ready():
                # Preserve the reason for the entire backoff. Continue
                # checking for a manual Sober launch on every heartbeat.
                waiting = "offline"
                self.next_try = time.monotonic() + 15
                continue
            waiting = "waiting"
            if self.failures >= 5:
                self.done("blocked")
            if self.instances():
                self.done("changed")
            reserved = self.send("reserve")
            if reserved == "paused":
                self.next_try = time.monotonic() + 15
                continue
            if reserved != "reserved":
                self.done("changed")
            # This is the only launch point. The client must be gone and the
            # same arming lease must still be held after all slow checks.
            self.child, instance = launch(self.game, same_server)
            same_server = False
            self.failures += 1
            if not instance and self.child.poll() is None:
                self.done("blocked")
            if self.await_load(instance):
                return
            # Do not impose a background window rule on a manual launch
            # while we are backing off or waiting for the network.
            if self.send("release") != "missing":
                self.done("changed")
            self.next_try = time.monotonic() + min(120, 8 * 2 ** (self.failures - 1))

    def await_load(self, instance):
        deadline = time.monotonic() + 110
        log = None
        try:
            while time.monotonic() < deadline:
                status = self.send("launching")
                code = self.child.poll()
                if status == "missing":
                    if code is not None:
                        if log and (log.read().ended or log.state.blocked):
                            self.done()
                        return False
                else:
                    pid = match(status, "new")
                    if not pid:
                        self.done("changed")
                    proc = sober_process(pid)
                    if proc is None:
                        # The window can precede Flatpak's instance info.
                        # Wait without attaching or acting on an unknown PID.
                        time.sleep(1)
                        continue
                    if proc.instance != instance:
                        self.done("changed")
                    if log is None:
                        try:
                            log = Log(proc)
                        except (OSError, ValueError):
                            time.sleep(1)
                            continue
                    if log.process != proc:
                        self.done("changed")
                    state = log.read()
                    if state.ended or state.blocked:
                        self.done()
                    if state.server_closed and not state.game:
                        # Only release the exact failed instance we created. Never
                        # dismiss a login, a moderation error, or another user launch.
                        if (state.user and state.user != self.game.user) or (state.place and state.place != self.game.place):
                            self.done("changed")
                        if running() != {instance} or sober_process(pid) != proc:
                            self.done("changed")
                        latest = log.read()
                        if latest.ended or latest.blocked:
                            self.done()
                        if (not latest.server_closed or latest.game or
                                (latest.user and latest.user != self.game.user) or
                                (latest.place and latest.place != self.game.place)):
                            continue
                        result = self.send("retire", pid)
                        if result == "paused":
                            time.sleep(1)
                            continue
                        if result != "closing":
                            self.done("blocked")
                        for _ in range(10):
                            time.sleep(1)
                            self.send("launching")
                            if self.child.poll() is not None:
                                return False
                        self.done("blocked")
                    # A second outage can occur between a successful load
                    # and our first poll. Keep watching that verified client
                    # without arming input on its disconnect dialog.
                    if state.game and not state.pending:
                        if not self.game.same_experience(state.game):
                            self.done("changed")
                        try:
                            result = self.send("attach" if state.connected else "attachlost", pid)
                        except OSError:
                            # The compositor can apply the attach before
                            # the acknowledgement times out. Reconcile
                            # against the live lease and verified PID.
                            result = self.send()
                            if result == f"new {pid}":
                                time.sleep(1)
                                continue
                        if result == "paused":
                            time.sleep(1)
                            continue
                        if result != f"live {pid}":
                            self.done("changed")
                        self.current, self.game = log, state.game
                        self.skip_instance = state.server_closed
                        self.decision = Decision()
                        self.good_since = time.monotonic()
                        return True
                time.sleep(1)
            # Do not close an unfamiliar login prompt, or stack launches.
            self.done("blocked")
        finally:
            if log is not None and log is not self.current:
                log.close()

    def run(self):
        self.initial()
        while True:
            try:
                self.monitor()
            except (OSError, subprocess.SubprocessError):
                # If the outcome of a launch is uncertain, reconcile against
                # the already running instance before allowing another write.
                if self.current is None:
                    self.done("blocked")
            time.sleep(1.5)


if __name__ == "__main__":
    os.umask(0o077)
    if len(sys.argv) != 3 or sys.argv[1] != "--watch":
        sys.exit("This helper is started by the Sober shortcut.")
    try:
        Keeper(sys.argv[2]).run()
    except Finished:
        pass
    except (ValueError, KeyError, OSError, subprocess.SubprocessError):
        sys.exit(1)
