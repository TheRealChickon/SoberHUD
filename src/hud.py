"""One process per visible game. Only public numeric IDs reach Roblox."""
import concurrent.futures
import json
import re
import select
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from sober_session import Log, sober_process

def fetch(url):
    with urllib.request.urlopen(url,timeout=4) as r:
        return json.loads(r.read(256000))

def title(place):
    universe=int(fetch(f'https://apis.roblox.com/universes/v1/places/{place}/universe')['universeId'])
    return fetch(f'https://games.roblox.com/v1/games?universeIds={universe}')['data'][0]['name']

def username(uid):
    return '@'+fetch(f'https://users.roblox.com/v1/users/{uid}')['name']

def clean(name):
    return ' '.join(name.split())[:100]

def layout(w,h,width):
    # Score 24px strips once and reuse them across overlapping intervals.
    rows=list(dict.fromkeys([12,66,h-58,h-112]))
    rows=[y for y in rows if 0<=y<=h-44]
    tiles=[(x,y) for y in rows for x in range(0,w,24)]
    spots=[]
    for y in rows:
        for size in dict.fromkeys([width,min(400,width)]):
            start=264 if y==12 else 12
            for x in range(start,w-size-9,24):
                spots.append((x,y,size))
    return tiles,spots

def rank(tiles,scores,spots,width):
    # Penalize even a small cluster of letters inside an otherwise clear row.
    heat=dict(zip(tiles,scores))
    def cost(rect):
        x,y,size=rect
        values=[heat.get((i,y),0) for i in range((x-8)//24*24,x+size+8,24)]
        return sum(values)+max(values)*3+(0 if y==12 else 180)+(0 if size==width else 190)+x*.018
    return sorted(spots,key=cost),cost

def read(*cmd):
    return subprocess.check_output(cmd,text=True,timeout=2,stderr=subprocess.DEVNULL).strip()

def main(address,pid,w,h,width):
    pid,w,h,width=map(int,(pid,w,h,width))
    if not re.fullmatch('0x[0-9a-f]{1,16}',address): return
    proc=sober_process(pid)
    if not proc: return
    log=None
    pool=concurrent.futures.ThreadPoolExecutor(2)
    jobs={}
    tiles,spots=layout(w,h,width)
    if not spots: return
    position=None
    previous=None
    hold=0
    next_scan=0
    action='read'
    while sober_process(pid)==proc:
        try:
            if log is None: log=Log(proc)
            state=log.read()
            # Keep Stop available on a verified disconnect. A real leave,
            # block or account change clears the session in the parser.
            game=state.game
        except (OSError,ValueError):
            game=None
        now=time.monotonic()
        def label(func,key,fallback):
            entry=jobs.get((func,key))
            if not entry or (entry[0].done() and entry[0].exception() and now-entry[1]>60):
                jobs[func,key]=(pool.submit(func,key),now)
                return fallback
            future=entry[0]
            return clean(future.result()) if future.done() and not future.exception() else fallback
        name=label(title,game.place,f'Place {game.place}') if game else ''
        user=label(username,game.user,f'User {game.user}') if game else ''
        try:
            if not game: action='read'
            flags=read('hyprctl','repl',f'return soberHud("{address}","{action}",{pid})').split()
            if len(flags)!=2 or not all(i in ('On','Off','Waiting','Stopped','Paused') for i in flags): flags=['?','?']
        except (OSError,subprocess.SubprocessError): flags=['?','?']
        if game and now>=next_scan and len(spots)>1:
            next_scan=now+3.5
            try:
                raw=read(str(Path(__file__).with_name('edges')),address,str(w),str(h),'24',
                         *(str(v) for pair in tiles for v in pair))
                scores=list(map(int,raw.split()))
                if len(scores)==len(tiles):
                    # Static HUD lettering stays in the same strips across
                    # frames. Moving terrain usually does not.
                    stable=[min(a,b) for a,b in zip(previous,scores)] if previous else scores
                    previous=scores
                    ranked,cost=rank(tiles,stable,spots,width)
                    if position is None:
                        position=ranked[0]
                        hold=now+7
                    if cost(position)>cost(ranked[0])*1.5+230 and now>=hold:
                        position=ranked[0]
                        hold=now+22
                    spots=[position]+[r for r in ranked if r!=position]
            except (OSError,ValueError,subprocess.SubprocessError): pass
        print(json.dumps(dict(afk=flags[0],rejoin=flags[1],title=name,user=user,
                             spots=spots,live=bool(game))),flush=True)
        action='read'
        if select.select([sys.stdin],[],[],1.3)[0]:
            line=sys.stdin.readline()
            if not line: return
            if line.strip() in ('afk','rejoin'):
                action=line.strip()
                hold=time.monotonic()+12

if __name__=='__main__':
    main(*sys.argv[1:])
