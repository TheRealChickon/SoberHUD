"""Install a complete, tested release behind one atomic runtime link."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

BASE = Path.home() / ".local/share/sober-hud"
REPO = "https://github.com/TheRealChickon/SoberHUD.git"
LINK = BASE / "runtime"
CONFIG = Path.home() / ".config/hypr/hyprland.lua"
HOOK = 'do local p=os.getenv("HOME").."/.local/share/sober-hud/loader.lua"; local f=loadfile(p); if f then f() end end -- sober-hud'


def run(*cmd, timeout=8):
    return subprocess.check_output(cmd, text=True, timeout=timeout).strip()


def busy():
    # Check launches before the first window maps, and recovery between
    # windows. No desktop titles or application arguments are needed.
    query = ('for _,w in ipairs(hl.get_windows()) do '
             'if w.class=="org.vinegarhq.Sober" then return "active" end end '
             'return soberRecoveryStatus and soberRecoveryStatus() or "off absent"')
    return (not run("hyprctl","repl",query).startswith("off ") or
            "org.vinegarhq.Sober" in run("flatpak","ps","--columns=application").split())


def compatible(path):
    if (path/"version").read_text().strip() != run("hyprctl","repl","return hl.version()"):
        return False
    if not (path/"abi").is_file():  # Releases before the ABI stamp.
        return True
    abi = json.loads(run("hyprctl","version","-j")).get("abiHash","")
    return (path/"abi").read_text().strip() == abi


def switch(release):
    tmp = BASE / f".link-{os.getpid()}"
    tmp.symlink_to(release)
    tmp.replace(LINK)


def launch(path):
    subprocess.run(["qs","-d","--no-duplicate","-p",path/"shell.qml"],check=True,timeout=10)


def stop(path):
    if path:
        subprocess.run(["qs","-p",path/"shell.qml","kill"],timeout=6,check=False)


def verify(stage):
    run("hyprctl","reload")
    launch(stage)
    check = ('local a,p=hl.plugin.sober_afk,hl.plugin.sober_rush '
             'return type(soberHud)=="function" and type(soberKeepPulse)=="function" '
             'and type(soberAfkStart)=="function" and a and p and type(a.poll)=="function" '
             'and type(a.complete)=="function" and type(p.start_hover)=="function" '
             'and type(p.hover_result)=="function" or false')
    for _ in range(12):
        time.sleep(.35)
        try:
            if (not run("hyprctl","configerrors") and run("hyprctl","repl",check)=="true"
                    and run("qs","ipc","-p",stage/"shell.qml","call","soberHud","healthy")=="true"):
                return
        except subprocess.CalledProcessError:
            pass
    raise RuntimeError("HUD or controller failed startup checks")


def deploy(src, rev, old, install=False, *, verify_stage=None):
    stage = Path(tempfile.mkdtemp(dir=BASE,prefix="release."))
    dest = stage / "source"
    try:
        dest.mkdir()
        for name in ("src","anti-afk","tests"):
            shutil.copytree(src/name,dest/name,ignore=shutil.ignore_patterns("build","__pycache__"))
        for name in ("Makefile","update.py","build-runtime","controller-loader.lua"):
            shutil.copyfile(src/name,dest/name)
        (stage/"revision").write_text(rev+"\n")
        (stage/"directory").write_text(stage.name+"\n")
        subprocess.run(["bash",dest/"build-runtime",stage],check=True)
        if not compatible(stage) or run("hyprctl","configerrors") or busy():
            raise RuntimeError("Session busy or config changed; keeping current release")
        if not install and HOOK not in CONFIG.read_text().splitlines():
            raise RuntimeError("HUD disabled during update")
        added = False
        backups = {}
        switched = False
        try:
            if install:
                for name in ("loader.lua","start","uninstall"):
                    path = BASE/name
                    backups[name] = (path.read_bytes(),path.stat().st_mode) if path.exists() else None
                    tmp = stage/(name+".new")
                    shutil.copy2(src/name,tmp)
                    tmp.replace(path)
                if HOOK not in CONFIG.read_text().splitlines():
                    shutil.copy2(CONFIG,BASE/"hyprland.before")
                    with CONFIG.open("a") as f:
                        f.write("\n"+HOOK+"\n")
                    added = True
            switch(stage)
            switched = True
            (verify_stage or verify)(stage)
        except BaseException:
            if switched:
                if old:
                    switch(old)
                else:
                    LINK.unlink()
            for name, backup in backups.items():
                if backup is None:
                    (BASE/name).unlink(missing_ok=True)
                else:
                    data,mode = backup
                    tmp = stage/(name+".restore")
                    tmp.write_bytes(data)
                    tmp.chmod(mode)
                    tmp.replace(BASE/name)
            if added:
                CONFIG.write_text(CONFIG.read_text().replace("\n"+HOOK+"\n",""))
            if switched:
                try:
                    run("hyprctl","reload")
                finally:
                    stop(stage)
            raise
        # The original installer registered Quickshell by the symlink path.
        stop(LINK if old and not (old/"directory").exists() else old)
        print("Activated",rev)
        for previous in BASE.glob("release.*"):
            if previous not in (stage,old) and (previous/"directory").is_file() and not previous.is_symlink():
                shutil.rmtree(previous,ignore_errors=True)
    finally:
        if LINK.resolve()!=stage:
            shutil.rmtree(stage,ignore_errors=True)


def update(old):
    rev=(old/"revision").read_text().strip()
    os.environ["GIT_TERMINAL_PROMPT"]="0"
    remote=run("git","ls-remote","--exit-code",REPO,"refs/heads/main",timeout=20).split()[0]
    if remote==rev:
        print("Up to date",rev)
        return
    if busy():
        return
    with tempfile.TemporaryDirectory(dir=BASE) as tmp:
        run("git","clone","-q","--depth","1","--branch","main",REPO,tmp,timeout=60)
        if run("git","-C",tmp,"rev-parse","HEAD")!=remote:
            raise RuntimeError("Branch changed during download. Retrying next login.")
        deploy(Path(tmp),remote,old)


def main():
    old = LINK.resolve() if LINK.exists() else None
    if sys.argv[1:]==["install"]:
        if busy():
            sys.exit("Close Sober before installing. Your current session is unchanged.")
        src=Path(__file__).resolve().parent
        deploy(src,run("git","-C",src,"rev-parse","HEAD"),old,True)
        return
    if not old or HOOK not in CONFIG.read_text().splitlines():
        return
    matches = compatible(old)
    if matches:
        launch(old)
    if busy():
        print("Active session, deferring until next login")
        return
    try:
        # A newer commit may be the only one that builds on this desktop.
        update(old)
    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
        if matches or LINK.resolve()!=old:
            raise
        print("Update unavailable, trying installed source.",exc)
    if not matches and LINK.resolve()==old and not busy():
        deploy(old/"source",(old/"revision").read_text().strip(),old)


if __name__=="__main__":
    main()
