from pathlib import Path
import math
import cadquery as cq

HERE = Path(__file__).resolve().parent
OUT = HERE/'export'
OUT.mkdir(exist_ok=True)
graphite, black, orange, silver, ivory, steel = '40494c','202427','ee941e','c2c9c9','e3e5df','808c90'

def box(x,y,z,l,w,h,r=0):
    a=cq.Workplane().box(l,w,h)
    if r:
        a=a.edges('|Z').fillet(r)
    return a.translate((x,y,z))

def tube(x,y,b,t,r,hole=0):
    a=cq.Workplane().circle(r)
    if hole:
        a=a.circle(hole)
    return a.extrude(t-b).translate((x,y,b))

def transverse(x,y,z,r,width,bore=0):
    return tube(0,0,-width/2,width/2,r,bore).rotate((0,0,0),(1,0,0),-90).translate((x,y,z))

def socket(x,y,z,r,h):
    blank=tube(x,y,z,z+h,r).edges('>Z').chamfer(.35)
    key=cq.Workplane().polygon(6,r*1.17).extrude(h*.6).translate((x,y,z+h*.5))
    return blank.cut(key)

def screw(x,y,z,d,length):
    return socket(x,y,z,d*.84,d*.85).union(tube(x,y,z-length,z,d/2))

def plate(name,part):
    cq.exporters.export(part,str(OUT/(name+'.step')))
    face=part.faces('>Z').val()
    cq.exporters.export(cq.Workplane(obj=face).translate((0,0,-face.Center().z)),str(OUT/(name+'.dxf')))

class Kit:
    def __init__(self):
        self.items=[]
    def add(self,name,part,col,group='body'):
        obj=part.val() if isinstance(part,cq.Workplane) else part
        if not obj.isValid() or not obj.Solids() or obj.Volume()<=0:
            raise ValueError(name)
        self.items.append((name,obj,col,group))
    def mount(self,other,prefix,dx,side):
        for name,shape,color,group in other.items:
            s=shape if side>0 else shape.rotate((0,0,0),(0,0,1),180)
            self.items.append((prefix+'_'+name,s.translate((dx,0,0)),color,group))
    def export(self,path):
        a=cq.Assembly(name=path.stem)
        for name,shape,col,_ in self.items:
            a.add(shape,name=name,color=cq.Color(*(int(col[i:i+2],16)/255 for i in (0,2,4)),1))
        a.export(str(path))
