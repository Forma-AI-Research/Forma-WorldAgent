"""An invented mechanical test fixture with no dependence on the target photograph."""
from forma.common import BASE,HERE,Job,read,dump
from forma.assembly import execute,build,summary
from forma.surfaces import bake
from forma.optics import orbit
from pathlib import Path
import sys
shell=dict(id='envelope',mode='shell',origin=[0,0,0],yaw_deg=0)
frame=dict(id='test',mode='movable',origin=[2.,2.3,0],yaw_deg=0)
def bench(root,mode,lifts=False,boom=False,trim=False):
    job=Job(root)
    plan=dict(modules=[shell,frame],room=[4.,3.6,3.2],palette=[],camera=orbit([2,2.35,.52],[1.06,-2.23,1.23],59),exposure=-.55)
    g=execute(job,shell,"""
a=fixed('shell')
material('plank','#98724A','planks',.38,0.,1.9)
box(a,(W/2,D/2,-.055),(W,D,.11),'plank',0)
box(a,(W/2,D+.07,H/2),(W,.14,H),'#E0DACC')
area('panel',(1,1,2.65),(2,2,.5),135,(1.4,1.1))
area('fill',(3.5,1,2.15),(2,2,.8),55,1.3)
""",plan['room'],root/'a')
    m_code="""
material('metal','#B2B5BB','brushed',.24,.83,.16)
material('rubber','#1A1B1D','rubber')
material('birch','#C99764','wood',.4,0,1.3)
material('blue','#1F587A','paint')
material('flax','#AD6D49','linen',.7,0,.34)
case=body('case',mass=46.,support='floor')
for z in (.009,.971):box(case,(0,.012,z),(1.45,.516,.018),'birch')
for x in (-.716,-.239,.239,.716):box(case,(x,.012,.49),(.018,.516,.944),'birch')
box(case,(0,.264,.49),(1.432,.012,.944),'birch')
for sign,suffix in [(-1,'1L'),(1,'3R')]:
    v=hinge(case,'door'+suffix,(sign*.721,-.27,.49),'Z',(-94,0) if sign<0 else (0,94),3.1)
    box(v,(-sign*.238,.0095,0),(.476,.019,.975),'blue')
    box(v,(-sign*.416,-.013,0),(.019,.026,.16),'metal')
for i in range(3):
    u=slide(case,'door2T'+str(i+1),(0,-.27,.49+(i-1)*.314),'Y',(-.382,0),1.6)
    box(u,(0,.0095,0),(.472,.019,.31),'blue')
    box(u,(0,.257,-.142),(.44,.476,.012),'birch')
    for s in (-1,1):box(u,(s*.214,.257,-.025),(.012,.476,.24),'birch')
    box(u,(0,.489,-.025),(.44,.012,.24),'birch')
    box(u,(0,-.013,0),(.14,.026,.016),'metal')
label(case,(0,-.199,.986),'01',.021,'metal')
pad=body('pad',(.09,0,.98),mass=.64,support=case)
soft(pad,(0,0,.082),(.48,.39,.161),'flax',seam='birch')
stand=body('cart',(-1.22,.15,0),mass=5)
box(stand,(0,0,.1270),(.55,.44,.04),'birch')
for i,(x,y) in enumerate([(-.2,-.15),(.2,-.15),(.2,.15),(-.2,.15)]):
    fork=hinge(stand,'hub'+str(i)+'Pivot',(x,y,.089),'Z',(-179,179),.13,damping=.04,hold=False)
    box(fork,(0,-.009,-.007),(.047,.042,.012),'metal')
    for sign in (-1,1):box(fork,(sign*.020,-.016,-.036),(.005,.015,.053),'metal')
    wheel=hinge(fork,'hub'+str(i)+'Axle',(0,-.018,-.055),'X',(-359,359),.12,damping=.004,hold=False)
    cyl(wheel,(0,0,0),.034,.031,'rubber',(0,90,0),False)
    roller(wheel,.031,.034)
cyl(stand,(0,0,.39),.053,.52,'metal')
ball(stand,(0,0,.68),(.21,.21,.08),'blue',col=True)
ring(stand,(0,0,.56),.17,.016,'metal')
tube(stand,[(.015,.02,.43),(.19,.05,.32),(.12,-.18,.20)],.005,'rubber')
"""
    if trim:
        m_code=m_code.replace("label(case,(0,-.199,.986)","label(case,(-.56,-.199,.986)")
        m_code=m_code.replace("pad=body('pad',(.09,0,.98),mass=.64,support=case)", """
mat=body('liner',(.09,0,.98),mass=.38,support=case)
box(mat,(0,0,.002),(.54,.47,.004),'blue',.0006)
pad=body('pad',(.09,0,.984),mass=.64,support=mat)
box(pad,(.244,0,.085),(.019,.032,.002),'blue',.0003,col=False)
""")
    m=execute(job,frame,m_code,plan['room'],root/'b')
    data={'envelope':g,'test':m}
    if lifts:
        loaded=dict(id='loaded',mode='movable',origin=[3.25,1.7,0],yaw_deg=17)
        plan['modules'].append(loaded)
        data['loaded']=execute(job,loaded,"""
base=body('rig',mass=18.,support='floor',com=(0,0,.07))
box(base,(0,0,.07),(.54,.53,.14),'blue')
box(base,(0,0,.28),(.11,.13,.27),'metal')
lift=slide(base,'stage',(0,0,.418),'Z',(0,.155),mass=.74,damping=7.)
box(lift,(0,0,.042),(.20,.22,.078),'metal')
ringpart=hinge(lift,'turntable',(0,0,.087),'Z',(-122,122),mass=2.1,damping=.18,hold=False)
cyl(ringpart,(0,0,.022),.19,.041,'birch')
for q in range(3):
    button=slide(base,'plunger'+str(q),(-.113+.113*q,-.18,.149),'Z',(-.004,0),mass=.0015,damping=.11,stiffness=18.)
    cyl(button,(0,0,.008),.019,.015,'#F09324')
""",plan['room'],root/'c')
    if boom:
        crank=dict(id='scale',mode='movable',origin=[.94,.84,0],yaw_deg=24)
        plan['modules'].append(crank)
        data['scale']=execute(job,crank,"""
base=body('stand',mass=12.,support='floor',com=(0,0,.08))
box(base,(0,0,.065),(.43,.36,.13),'blue')
box(base,(0,0,.274),(.08,.11,.276),'metal')
swing=hinge(base,'beam',(0,0,.462),'Y',(-75,75),mass=1.4,damping=.92,stiffness=25.,hold=False,com=(.011,0,0))
box(swing,(.018,0,0),(.481,.063,.064),'birch')
end=hinge(swing,'head',(.2865,0,0),'Z',(-86,85),mass=.08,damping=.025,stiffness=.07,hold=False,com=(0,0,0))
box(end,(0,0,0),(.048,.121,.045),'metal')
""",plan['room'],root/'d')
    sc=build(plan,data)
    sc['hide_top']=['envelope'];sc['views']=[]
    sc['aspect']=4/3
    print(summary(sc))
    dest=root/'case'
    dump(dest/'scene.json',sc)
    bake(sc,dest,root/'cache')
    job.process('fixture',[sys.executable,HERE/'blender.py',dest,mode])
if __name__=='__main__':bench(Path(sys.argv[1]).resolve(),sys.argv[2],'--lifts' in sys.argv,'--boom' in sys.argv,'--trim' in sys.argv)
