from model import *
from functools import lru_cache

Y=114
GUIDE=36
FOOT=(-40,0,40)

@lru_cache(None)
def spring(dz):
    z0,z1=76+dz,179
    d=1.55
    pitch=(z1-z0-d-2*1.7)/17
    helix=cq.Wire.makeHelix(pitch,17*pitch,10.25)
    path=cq.Workplane("XZ").center(10.25,0).circle(d/2).sweep(helix,isFrenet=True).translate((0,0,z0+d/2+1.7))
    for start in [z0+d/2,z1-d/2-1.7]:
        end=cq.Wire.makeHelix(1.7,1.7,10.25)
        loop=cq.Workplane('XZ').center(10.25,0).circle(d/2).sweep(end,isFrenet=True).translate((0,0,start))
        path=path.union(loop)
    return path

def pin(kit,name,z,y0,y1,group):
    shaft=transverse(0,(y0+y1-1)/2,z,4,y1-y0+1)
    groove=transverse(0,y0+.7,z,4.3,1.5,3.55)
    kit.add(name+'_pin',shaft.cut(groove).union(transverse(0,y1+1.4,z,6.5,2.8)),silver,group)
    clip=transverse(0,y0+.7,z,6,1.4,3.6).cut(box(0,y0,z+6,4.5,6,7))
    kit.add(name+'_retainer',clip,black,group)

def suspension():
    kit=Kit()
    add=kit.add
    shoe=box(0,99,188,104,70,10,5).cut(tube(0,Y,180,196,18))
    spine=box(0,90,260,46,8,134)
    ears=box(0,99,316,30,10,22).union(box(0,129,316,30,10,22))
    bridge=box(0,110,331,46,48,8,3)
    tower=spine.union(bridge).union(ears).cut(transverse(0,110,316,4.1,55))
    for i,x in enumerate(FOOT):
        shoe=shoe.cut(tube(x,76,180,196,2.8))
        add('anchor_'+str(i),screw(x,76,193,5,22),steel)
        add('nut_'+str(i),cq.Workplane().polygon(6,9.24).circle(2.5).extrude(4).translate((x,76,173)),silver)
    for i,x in enumerate([-15,15]):
        shoe=shoe.cut(tube(x,90,180,195,2.2)).cut(tube(x,90,182,187,3.7))
        tower=tower.cut(tube(x,90,192,210,2))
        add('tower_bolt_'+str(i),screw(0,0,0,4,22).rotate((0,0,0),(1,0,0),180).translate((x,90,187)),steel)
    add('tower',tower,graphite)
    pin(kit,'top',316,84,134,'body')
    add('top_eye',transverse(0,Y,316,10,18,4.1).union(tube(0,Y,295,309,8)),steel)
    add('drive',tube(0,Y,271,295,16).edges('%Circle').chamfer(1),graphite)
    add('barrel',tube(0,Y,161,271,15,7.15),silver)
    add('gland',tube(0,Y,156,161,16.5,7.15).edges('%Circle').chamfer(.5),graphite)
    add('wiper',tube(0,Y,153,156,11,7),black)
    add('band',tube(0,Y,261,269,15.6,15),orange)
    pin(kit,'bottom',86,94,132,'slide')
    add('piston',tube(0,Y,100,216,7),'d6dce0','slide')
    add('rod_eye',transverse(0,Y,86,10,16,4.1).union(tube(0,Y,93,100,7.5)),steel,'slide')
    upper=box(0,Y,66,98,38,12,5)
    lower=box(0,Y,53.85,98,38,11.7,5)
    for y in [100.5,127.5]:
        upper=upper.union(box(0,y,84,24,9,24).edges('|Y and >Z').fillet(6))
    axle=transverse(0,Y,60,6,50)
    upper=upper.cut(transverse(0,Y,86,4.1,50)).cut(axle)
    lower=lower.cut(axle)
    for i,(x,y) in enumerate((x,y) for x in [-16,16] for y in [103,125]):
        lower=lower.cut(tube(x,y,46,61,2.75))
        upper=upper.cut(tube(x,y,59,73,2.5))
        add('clamp_bolt_'+str(i),screw(0,0,0,5,22).rotate((0,0,0),(1,0,0),180).translate((x,y,48)),steel,'slide')
    for i,x in enumerate([-GUIDE,GUIDE]):
        suffix='_'+str(i)
        upper=upper.cut(tube(x,Y,59,73,6.1))
        lower=lower.cut(tube(x,Y,46,61,2.75))
        add('guide'+suffix,tube(x,Y,60,282,6).cut(tube(x,Y,59,77,2.5)),silver,'slide')
        add('guide_bolt'+suffix,screw(0,0,0,5,25).rotate((0,0,0),(1,0,0),180).translate((x,Y,48)),steel,'slide')
        shoe=shoe.cut(tube(x,Y,180,195,10))
        add('bushing'+suffix,tube(x,Y,183,220,10,6.05).union(tube(x,Y,193,197,13,10)),steel)
        add('dust_seal'+suffix,tube(x,Y,220,223,9,6),black)
        add('fixed_seat'+suffix,tube(x,Y,179,183,13,6.2).union(tube(x,Y,176,179,8.7,6.2)),graphite)
        add('moving_seat'+suffix,tube(x,Y,72,76,12.5,6.1).union(tube(x,Y,76,79,8.7,6.1)),black,'slide')
        add('coil'+suffix,spring(0).translate((x,Y,0)),orange,'coil')
    add('shoe',shoe,steel)
    add('carriage',upper,graphite,'slide')
    add('axle_cap',lower,steel,'slide')
    return kit
