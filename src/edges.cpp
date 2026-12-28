#include "capture.hpp"
#include <cstdio>
#include <cstdlib>
#include <cmath>

// Only export edge scores. A dense cluster of short, contrasting strokes
// is more likely to be text or a control than a smooth game background.
int main(int argc, char **argv) {
    if (argc < 7 || (argc-5)%2) return 1;
    qg::Capture cap;
    qg::Frame f;
    if (!cap.connect(uint32_t(strtoull(argv[1],nullptr,16))) || !cap.next(f,-1,700)) return 2;
    const int w=atoi(argv[2]), h=atoi(argv[3]), width=atoi(argv[4]);
    if (w<=0 || h<=0 || width<=0 || width>1200) return 1;
    auto lum=[&](int x,int y){return f.at(x*f.w/w,y*f.h/h).y();};
    for(int i=5;i<argc;i+=2) {
        int left=atoi(argv[i]),top=atoi(argv[i+1]),score=0;
        for(int x=left;x<left+width;x+=2)
            for(int y=top;y<top+44;y+=2) {
                int v=lum(x,y);
                int contrast=std::max(abs(v-lum(x+2,y)),abs(v-lum(x,y+2)));
                score+=(contrast>65)+(contrast>130)*3;
            }
        printf("%d ",score);
    }
}
