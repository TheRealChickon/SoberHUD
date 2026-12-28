"""Read the current Sober Flatpak's own connection events, never launcher tickets."""
from __future__ import annotations

import os
import re
import stat
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

APP = "org.vinegarhq.Sober"
LOGDIR = Path.home() / ".var/app" / APP / "data/sober/sober_logs"
ID = r"[1-9][0-9]{0,18}"
JOB = r"[a-fA-F0-9]{8}(?:-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}"
EVENT = re.compile(r"^info: Roblox: [0-9T.:Z-]{20,30},[0-9.]+,[a-fA-F0-9]+,[0-9]+(?:,[A-Za-z]+)? \[([DF]*Log::[A-Za-z0-9_]+)\] (.*)$")
JOIN = re.compile(rf"^! Joining game '({JOB})' place ({ID}) at ")
ACCOUNT = re.compile(rf"^Report game_join_loadtime: .{{0,1500}}?\bplaceid:({ID}), userid:({ID})\b(?:, universeid:({ID})\b)?")
LOADED = re.compile(rf"^debug: rbx\.jni: onGameLoaded\(\) SessionReporterState_GameLoaded placeId:({ID})\b")
# Drop all but transport failures. Account changes, kicks, restrictions,
# moderator removals and intentional exits must never trigger a retry.
TRANSPORT = {260, 261, 262, 266, 277, 279, 529}
BLOCKED = {264, 267, 268, 273, 280, 524, 600}
DISCONNECT = re.compile(
    r"^(?:Client:Disconnect setting replicator disconnect reason to |"
    r"Disconnect(?:ed)? (?:received|reason|code|request|from server)\D{0,30}|"
    r"Sending disconnect with reason\D{0,6}|Connection lost\D{0,12})(\d{2,4})\b", re.I
)


@dataclass(frozen=True)
class Game:
    place: int
    user: int
    job: str
    universe: int = 0

    def same_experience(self, other: Game) -> bool:
        # A match and its lobby can have different place IDs. Require
        # explicit evidence from both game loads before following a move.
        if self.user != other.user:
            return False
        if self.universe and other.universe:
            return self.universe == other.universe
        return self.place == other.place

    def uri(self, same_server=True):
        if not (re.fullmatch(ID, str(self.place)) and re.fullmatch(ID, str(self.user))
                and re.fullmatch(JOB, self.job)):
            raise ValueError("Invalid game")
        instance = "&gameInstanceId=" + self.job if same_server else ""
        return f"roblox://placeId={self.place}{instance}"


@dataclass(frozen=True)
class Process:
    pid: int
    ticks: int
    instance: str

    @property
    def started(self):
        return time.time() - time.clock_gettime(time.CLOCK_BOOTTIME) + self.ticks / os.sysconf('SC_CLK_TCK')


def sober_process(pid: int) -> Process | None:
    """Check the same-UID Sober Flatpak scope and PID birth time."""
    if pid < 2:
        return None
    proc = Path("/proc") / str(pid)
    try:
        if proc.stat().st_uid != os.getuid():
            return None
        match = re.search(r"/app-flatpak-org\.vinegarhq\.Sober-(\d{1,20})\.scope\s*$",
                          (proc / "cgroup").read_text())
        if not match:
            return None
        instance = match[1]
        info = Path(os.environ["XDG_RUNTIME_DIR"]) / ".flatpak" / instance / "info"
        if info.stat().st_uid != os.getuid() or "name=" + APP not in info.read_text().splitlines():
            return None
        fields = (proc / "stat").read_text().rsplit(") ", 1)[1].split()
        if fields[0] in ("X", "Z"):
            return None
        return Process(pid, int(fields[19]), instance)
    except (OSError, KeyError, ValueError, IndexError):
        return None


class Stream:
    """Accumulate game identity only after a matched join + account + load."""

    def __init__(self):
        self.game: Game | None = None
        self.place = self.user = self.universe = 0
        self.job = ""
        self.accepted = False
        self.pending = False
        self.ended = False
        self.fatal = False
        self.blocked = False
        self.lost = 0
        self.server_closed = False
        self.sequence = 0
        self.attempt = 0

    @property
    def connected(self):
        return self.game is not None and not (
            self.pending or self.ended or self.fatal or self.blocked or self.lost
        )

    def leave(self):
        # A Leave and the start of the next join can arrive in one read.
        # Retire the old game at the event itself. It must not be a fallback
        # if shutdown crashes or the next join fails before it loads.
        # Cleanup emitted by an already crashed client is not a user exit.
        if not self.fatal:
            self.game = None
            self.ended = True

    def feed(self, line: str):
        if len(line) > 8192:
            return
        if line.startswith("FATAL: Crash:"):
            self.fatal = True
            return
        if line.startswith("debug: rbx.jni: onGameLeaveBegin() SessionReporterState_GameExitRequested "):
            self.leave()
            return
        load = LOADED.match(line)
        if load:
            if (self.pending and self.place == int(load[1]) and self.user and self.job
                    and self.accepted and not self.blocked and not self.ended):
                self.game = Game(self.place, self.user, self.job, self.universe)
                self.sequence += 1
                self.lost = 0
                self.server_closed = False
                self.pending = False
            return
        event = EVENT.match(line)
        if not event:
            return
        tag, msg = event.groups()
        if tag == "FLog::Output":
            match = JOIN.match(msg)
            if match:
                self.attempt += 1
                self.job, self.place = match[1].lower(), int(match[2])
                self.pending, self.accepted, self.user, self.universe = True, False, 0, 0
                self.lost = 0
                self.ended = self.blocked = self.server_closed = self.fatal = False
        elif tag == "FLog::GameJoinLoadTime" and self.pending:
            match = ACCOUNT.match(msg)
            if match and int(match[1]) == self.place:
                self.user = int(match[2])
                self.universe = int(match[3] or 0)
                if self.game and (self.user != self.game.user or
                                  (self.universe and self.game.universe and self.universe != self.game.universe)):
                    # A crash while changing accounts or experiences must
                    # not send the new player back to the old session.
                    self.game = None
        elif tag in ("DFLog::NetworkClient", "FLog::Network", "FLog::NetworkClient"):
            # Server rejection is distinct from a login, kick, or account error.
            message = msg.lower().removeprefix("client has been disconnected with reason: ").strip()
            if message.startswith(("the server has shut down", "server has shut down",
                                   "the server is full", "game instance is no longer available",
                                   "requested experience is full", "this server is no longer available")):
                self.server_closed = True
                self.lost = 1
            if msg.startswith("Connection accepted from ") and self.pending:
                self.accepted = True
            # Bare Client:Disconnect often refers to the previous connection
            # *after* a teleport already succeeded. Never act on that alone.
            reason = DISCONNECT.match(msg)
            if reason:
                code = int(reason[1])
                if code in TRANSPORT:
                    self.lost = code
                elif code in BLOCKED:
                    self.game = None
                    self.blocked = True
            if msg.lower().startswith(("client has been disconnected with reason: lost connection to the game server",
                                       "lost connection with reason : lost connection to the game server",
                                       "connection lost", "lost connection to", "connection timed out",
                                       "connection timeout", "disconnected from server due to timeout")):
                self.lost = 277
        elif ((tag == "FLog::JNIAppBridge" and msg.startswith(("nativeAppBridgeV2LeaveGame:",
                                                               "nativeAppBridgeV2DestroyApp:")))
              or (tag == "FLog::SingleSurfaceApp" and msg.startswith("leaveUGCGame:"))):
            self.leave()


def launch_log(process: Process, folder: Path):
    """Find one launch log for this process, without following latest.log.

    A second browser launch can replace latest.log even if it exits before
    creating a window. Only examine names from the original start, with
    one second for timestamp rounding and two for logger startup.
    """
    start = int(process.started)
    found = None
    for second in range(start - 1, start + 3):
        path = folder / datetime.fromtimestamp(second).strftime("%Y-%m-%d_%H-%M-%S.log")
        try:
            st = path.lstat()
        except FileNotFoundError:
            continue
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1
                or st.st_mtime < start - 1):
            raise ValueError("Invalid launch log")
        if found is not None:
            raise ValueError("Ambiguous Sober launches")
        found = path, st
    if found is None:
        raise ValueError("No matching Sober launch")
    return found


class Log:
    """Bind the log by process start and keep its descriptor across rotation."""
    def __init__(self, process: Process, folder=LOGDIR):
        path, expected = launch_log(process, folder.resolve(strict=True))
        self.process, self.path, self.state = process, path, Stream()
        self.file = os.fdopen(os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK), "rb")
        st = os.fstat(self.file.fileno())
        if (not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink != 1
                or not os.path.samestat(expected, st)):
            self.file.close()
            raise ValueError("Invalid file")
        self.read()

    def read(self):
        while True:
            pos = self.file.tell()
            line = self.file.readline(65537)
            if not line:
                break
            if not line.endswith(b"\n") and len(line) < 65537:
                self.file.seek(pos)
                break
            if len(line) > 8192:
                while line and not line.endswith(b"\n"):
                    line = self.file.readline(65537)
                continue
            if line.startswith((b"info: Roblox:", b"debug: rbx.jni: onGame", b"FATAL: Crash:")):
                self.state.feed(line.decode("ascii", "replace").rstrip("\r\n"))
        return self.state

    def close(self):
        self.file.close()
