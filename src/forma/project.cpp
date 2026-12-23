// Per-pixel nearest body ID for numerical feedback, independent of lighting.
// Input rows are pinhole homogeneous x,y, positive linear depth. Clip the near
// plane first. No orientation culling (the USD meshes are also double-sided).
#include <cmath>
#include <algorithm>
struct Point { double x,y,z; };
static Point cut(const Point &a,const Point &b){
    double alpha=(.015-a.z)/(b.z-a.z);
    return Point{a.x+alpha*(b.x-a.x),a.y+alpha*(b.y-a.y),.015};
}
static void fill(Point a,Point b,Point c,int w,int h,int id,int *who,float *depth) {
    double ax=a.x/a.z,ay=a.y/a.z,bx=b.x/b.z,by=b.y/b.z,cx=c.x/c.z,cy=c.y/c.z;
    double det=(bx-ax)*(cy-ay)-(by-ay)*(cx-ax);
    if(std::abs(det)<1e-10)return;
    double loX=std::min({ax,bx,cx}),loY=std::min({ay,by,cy});
    double hiX=std::max({ax,bx,cx}),hiY=std::max({ay,by,cy});
    if(loX>w||loY>h||hiX<0||hiY<0)return;
    int x0=std::max(0,(int)std::floor(loX)),x1=std::min(w-1,(int)std::ceil(hiX));
    int y0=std::max(0,(int)std::floor(loY)),y1=std::min(h-1,(int)std::ceil(hiY));
    for(int j=y0;j<=y1;j++) for(int i=x0;i<=x1;i++) {
        double u=((i+.5-ax)*(cy-ay)-(j+.5-ay)*(cx-ax))/det;
        double v=((bx-ax)*(j+.5-ay)-(by-ay)*(i+.5-ax))/det;
        if(u<0||v<0||u+v>1)continue;
        double d=1./((1-u-v)/a.z+u/b.z+v/c.z);
        int k=j*w+i;
        if(d<depth[k]){depth[k]=float(d);who[k]=id;}
    }
}
extern "C" void project(int n,const double *pts,const int *f,int w,int h,int id,int *who,float *depth) {
    auto pt=[&](int i){return Point{pts[i*3],pts[i*3+1],pts[i*3+2]};};
    for(int i=0;i<n;i++){
        Point v[3]={pt(f[i*3]),pt(f[i*3+1]),pt(f[i*3+2])},p[6];
        int m=0;
        for(int j=0;j<3;j++){
            Point a=v[j],b=v[(j+1)%3];
            if(a.z>=.015)p[m++]=a;
            if((a.z>=.015)!=(b.z>=.015))p[m++]=cut(a,b);
        }
        for(int j=1;j<m-1;j++)fill(p[0],p[j],p[j+1],w,h,id,who,depth);
    }
}
