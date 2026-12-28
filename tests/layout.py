import sys
sys.path.insert(0,'src')
from hud import layout,rank
for w,h in [(320,112),(400,300),(768,480),(1280,720),(2560,1440),(3840,2160)]:
    width=min(552,w-24)
    tiles,spots=layout(w,h,width)
    assert spots and all(0<=x<=w-size and 0<=y<=h-44 for x,y,size in spots)
    if w>=1280:
        scores=[400 if y==12 and 670<=x<920 else 0 for x,y in tiles]
        (x,y,size)=rank(tiles,scores,spots,width)[0][0]
        assert y!=12 or x>=920 or x+size<=670
print('PASS narrow, tiled and fullscreen layouts, occupied menu avoidance')
