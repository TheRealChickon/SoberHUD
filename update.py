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
    if any(w.get("class") == "org.vinegarhq.Sober" for w in json.loads(run("hyprctl","clients","-j"))):
        return True
    # Recovery can own a relaunch even with no mapped window.
    state = run("hyprctl","repl",'return soberRecoveryStatus and soberRecoveryStatus() or "off absent"')
    return not state.startswith("off ")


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
    check = 'return type(soberHud)=="function" and hl.plugin.sober_afk and hl.plugin.sober_rush and true or false'
    for _ in range(12):
        time.sleep(.35)
        try:
            if (not run("hyprctl","configerrors") and run("hyprctl","repl",check)=="true"
                    and run("qs","ipc","-p",stage/"shell.qml","call","soberHud","healthy")=="true"):
                return
        except subprocess.CalledProcessError:
            pass
    raise RuntimeError("HUD or controller failed startup checks")


def deploy(src, rev, old, install=False):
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
        if busy() or run("hyprctl","configerrors"):
            raise RuntimeError("Session busy or config changed; keeping current release")
        if not install and HOOK not in CONFIG.read_text().splitlines():
            raise RuntimeError("HUD disabled during update")
        added = False
        backups = {}
        if install:
            for name in ("loader.lua","start","uninstall"):
                if (BASE/name).exists():
                    backups[name] = (BASE/name).read_bytes()
                tmp = BASE/(name+".new")
                shutil.copy2(src/name,tmp)
                tmp.replace(BASE/name)
            if HOOK not in CONFIG.read_text().splitlines():
                shutil.copy2(CONFIG,BASE/"hyprland.before")
                with CONFIG.open("a") as f:
                    f.write("\n"+HOOK+"\n")
                added = True
        switch(stage)
        try:
            verify(stage)
        except BaseException:
            if old:
                switch(old)
            else:
                LINK.unlink()
            for name, data in backups.items():
                (BASE/name).write_bytes(data)
            if added:
                CONFIG.write_text(CONFIG.read_text().replace("\n"+HOOK+"\n",""))
            run("hyprctl","reload")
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
    if (old/"version").read_text().strip()==run("hyprctl","repl","return hl.version()"):
        launch(old)
    if busy():
        print("Active session, deferring until next login")
        return
    rev=(old/"revision").read_text().strip()
    if (old/"version").read_text().strip()!=run("hyprctl","repl","return hl.version()"):
        deploy(old/"source",rev,old)
        old=LINK.resolve()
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
            sys.exit("Branch changed during download; retrying next login")
        deploy(Path(tmp),remote,old)


if __name__=="__main__":
    main()
