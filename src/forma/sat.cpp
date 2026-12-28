// Oriented box SAT. When two boxes overlap, report their minimum translation
// vector (direction moves B out of A), plus the local proxy indices.
#include <cmath>
#include <algorithm>
#include <vector>
struct V {
    double x,y,z;
    V operator+(V b)const{return {x+b.x,y+b.y,z+b.z};}
    V operator-(V b)const{return {x-b.x,y-b.y,z-b.z};}
    V operator*(double s)const{return {s*x,s*y,s*z};}
    double dot(V b)const{return x*b.x+y*b.y+z*b.z;}
    V cross(V b)const{return {y*b.z-z*b.y,z*b.x-x*b.z,x*b.y-y*b.x};}
};
struct Box {
    int owner,local,root,active;
    V pos,axis[3],bbox;
    double h[3];
    double project(V v) const {
        return h[0]*std::abs(axis[0].dot(v))+h[1]*std::abs(axis[1].dot(v))+h[2]*std::abs(axis[2].dot(v));
    }
};
static bool hit(const Box &a,const Box &b,double tol,double &best,V &push){
    V d=b.pos-a.pos; V s=a.bbox+b.bbox;
    if(std::abs(d.x)+tol>=s.x||std::abs(d.y)+tol>=s.y||std::abs(d.z)+tol>=s.z)return false;
    best=1e10;
    auto sep=[&](V v){
        double w=d.dot(v),t=a.project(v)+b.project(v)-std::abs(w);
        if(t<=tol)return true;
        if(t<best){best=t;push=v*(w>=0?1:-1);}
        return false;
    };
    for(int i=0;i<3;++i)if(sep(a.axis[i])||sep(b.axis[i]))return false;
    for(auto u:a.axis)for(auto v:b.axis){
        V w=u.cross(v);double r=w.dot(w);
        if(r>1.e-16&&sep(w*(1./std::sqrt(r))))return false;
    }
    return true;
}
static V rot(const double* R,V p){return {R[0]*p.x+R[1]*p.y+R[2]*p.z,R[3]*p.x+R[4]*p.y+R[5]*p.z,R[6]*p.x+R[7]*p.y+R[8]*p.z};}
extern "C" int overlaps(int n,const double* shapes,const double* poses,const int* masks,double tol,int cap,double* out){
    // masks: -1 fixed, 0 not queried, positive selected. Equal nonzero masks
    // move as a group only when the query is a kinematic travel scan.
    std::vector<Box> boxes(n);
    for(int i=0;i<n;++i){
        const double* p=shapes+17*i;
        Box &b=boxes[i]; b.owner=int(p[0]);b.local=int(p[1]);b.active=masks[b.owner];
        const double *T=poses+b.owner*12; const double *R=T+3;
        b.pos=rot(R,{p[2],p[3],p[4]})+V{T[0],T[1],T[2]};
        for(int j=0;j<3;++j){
            b.axis[j]=rot(R,{p[5+j],p[8+j],p[11+j]});
            b.h[j]=p[14+j]*.5;
        }
        b.bbox={b.project({1,0,0}),b.project({0,1,0}),b.project({0,0,1})};
    }
    int count=0;
    for(int i=0;i<n;++i){
        const Box&a=boxes[i];
        if(a.active<=0)continue;
        for(int j=0;j<n;++j){
            const Box&b=boxes[j];
            if(a.owner==b.owner||(b.active>0 && (j<i||a.active==b.active)))continue;
            double h;V v;
            if(hit(a,b,tol,h,v)){
                double *r=out+8*count;
                r[0]=a.owner;r[1]=b.owner;r[2]=a.local;r[3]=b.local;
                r[4]=h;r[5]=v.x;r[6]=v.y;r[7]=v.z;
                if(++count==cap)return count;
            }
        }
    }
    return count;
}
