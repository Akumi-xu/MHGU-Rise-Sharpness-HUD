#include "mod_native.h"
#include <string.h>
#include <stdio.h>
#include <math.h>

typedef uint32_t U;
enum { DRAW=0xc4fc9c, RECT=0xc4fb58, LOCAL=0x476278, COLOR=0x49cdfc };
static const RmHostApi *host;
static U scratch;
static int hook, event;
typedef struct { int index; float age; } Clip;
typedef struct {
    U player, weapon, current, maximum, end[7], fill;
    Clip light, tip;
} Gauge;
static Gauge g;

static U read32(U address) {
    U value;
    return host->guest_read_u32(host,address,&value) ? UINT32_MAX : value;
}
static int tier(U n) {
    int i=0;
    while(i<6 && n>g.end[i]) ++i;
    return i;
}
static void advance(Clip *clip,float dt,int count) {
    if (clip->index>=0 && (clip->age+=dt)>=count) clip->index=-1;
}
static void update(const RmHostApi *api,void *user,const char *name,double delta) {
    // Absolute GU 1.4.0 guest addresses. Only melee player vtables are valid.
    static const U melee[]={0x1949a88,0x194a354,0x194ac20,0x194b4f0,0x194cf64,
        0x194d838,0x194e110,0x194f2b4,0x194fb80,0x1950450,0x1950d20};
    U singleton=read32(0x1a85b58),p;
    if(singleton<65536 || singleton==UINT32_MAX || api->guest_call(api,LOCAL,&singleton,1,&p)
        || p<65536 || p>UINT32_MAX-0x2778) goto hide;
    U weapon=read32(p);
    unsigned i=0;
    while(i<sizeof melee/sizeof *melee && melee[i]!=weapon) ++i;
    if(i==sizeof melee/sizeof *melee) goto hide;
    U now=read32(p+0x2774), max=read32(p+0x2778);
    if(!max || max>1024 || now>max || read32(p+0x13f0)>7) goto hide;
    if(p!=g.player || weapon!=g.weapon || max!=g.maximum) {
        Gauge next={.player=p,.weapon=weapon,.current=now,.maximum=max,.light={-1,0},.tip={-1,0}};
        for(U n=1;n<=max;n++) {
            U args[]={p,n}, c;
            if(api->guest_call(api,COLOR,args,2,&c)) goto hide;
            next.end[(int32_t)c<0?0:c>6?6:c]=n;
        }
        for(int j=1;j<7;j++) if(next.end[j]<next.end[j-1]) next.end[j]=next.end[j-1];
        g=next;
        char msg[160];
        snprintf(msg,sizeof msg,"sharpness %u/%u bands %u %u %u %u %u %u %u",now,max,
            g.end[0],g.end[1],g.end[2],g.end[3],g.end[4],g.end[5],g.end[6]);
        api->log(api,1,msg);
        return;
    }
    float dt=!isfinite(delta)||delta<0?0:delta>4?4:(float)delta;
    advance(&g.light,dt,47);
    advance(&g.tip,dt,36);
    if(now>g.current && (read32(p+0x2508)>>16)==90) {
        g.fill=g.current;
        g.light=(Clip){0,0};
        g.tip.index=-1;
        api->log(api,1,"recovery");
    } else if(now<g.current) {
        int before=tier(g.current),after=tier(now);
        g.tip=(Clip){after>5?5:after,0};
        if(after<before) {
            g.light=(Clip){before>5?5:before,0};
            api->log(api,1,"tier down");
        }
    }
    g.current=now;
    return;
hide:
    g=(Gauge){0};
}

static int set_rect(U node,int x,int y,int w,int h) {
    float uv[]={x,y,x+w,y+h};
    U args[]={node,scratch},result;
    return host->guest_write_bytes(host,scratch,uv,sizeof uv) ||
           host->guest_call(host,RECT,args,2,&result);
}
static void draw(RmCallHandle *call,const RmHostApi *api,void *user) {
    U node;
    if(api->call_arg(api,call,0,&node) || node<65536 || node>UINT32_MAX-0x100) goto pass;
    U id=read32(node+0x100);
    if(id<0x5201 || id>0x520a) goto pass;
    if(!g.maximum) goto skip;
    float w, shift=0,scale=1;
    if(api->guest_read_bytes(api,node+0xb4,&w,4) || !isfinite(w)) goto skip;
    if(id<=0x5207) {
        U i=id-0x5201, start=i?g.end[i-1]:0, end=g.end[i]<g.current?g.end[i]:g.current;
        if(end<=start) goto skip;
        shift=w*start/g.maximum;
        scale=(float)(end-start)/g.maximum;
    } else if(id==0x5208) {
        if(g.light.index<0) goto skip;
        int cell=g.light.index*47+(int)g.light.age;
        if(set_rect(node,2+cell%8*228,2+cell/8*44,224,40)) goto skip;
        goto pass;
    } else if(id==0x5209) {
        if(g.tip.index<0) goto skip;
        int cell=g.tip.index*36+(int)g.tip.age;
        if(set_rect(node,2+cell%72*28,1602+cell/72*44,24,40)) goto skip;
        shift=5*w*g.current/g.maximum;
    } else {
        if(g.light.index!=0 || g.light.age>=24 || g.fill>=g.current) goto skip;
        if(set_rect(node,2+(int)g.light.age*8,1778,4,4)) goto skip;
        shift=w*g.fill/g.maximum;
        scale=(float)(g.current-g.fill)/g.maximum;
    }
    // Restore the original affine transform after the rest of the draw chain.
    float old[16],matrix[16];
    if(api->guest_read_bytes(api,node+16,old,sizeof old)) goto skip;
    memcpy(matrix,old,sizeof old);
    for(int i=0;i<3;i++) {
        matrix[i]*=scale;
        matrix[12+i]+=old[i]*shift;
    }
    if(api->guest_write_bytes(api,node+16,matrix,sizeof matrix)) goto skip;
    api->call_next(api,call);
    if(api->guest_write_bytes(api,node+16,old,sizeof old)) api->log(api,3,"matrix restore failed");
    return;
pass:
    api->call_next(api,call);
    return;
skip:
    api->call_skip(api,call,0);
}

RM_NATIVE_EXPORT int rmod_init(const RmHostApi *api) {
    if(!api || api->version!=17 || api->size!=992) return -1;
    host=api;
    if(read32(DRAW)!=0xe92d47f0 || read32(RECT)!=0xe92d4010) {
        api->log(api,3,"unsupported GUI draw or UV entry");
        return -1;
    }
    scratch=api->guest_alloc(api,16);
    if(!scratch) return -1;
    if(!api->hook_add_addr(api,DRAW,RM_HOOK_AROUND,0,draw,NULL,0,&hook)) {
        if(!api->event_add(api,"host.frame",0,update,NULL,&event)) return 0;
        api->hook_remove(api,hook);
    }
    api->guest_free(api,scratch);
    scratch=0;
    return -1;
}
RM_NATIVE_EXPORT void rmod_shutdown(void) {
    if(scratch) host->guest_free(host,scratch);
    scratch=0;
    g=(Gauge){0};
}
