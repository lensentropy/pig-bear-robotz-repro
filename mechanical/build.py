from pathlib import Path
import csv, re, zipfile, math, itertools
import cadquery as cq
import cv2
import numpy as np

HERE=Path(__file__).resolve().parent
OUT=HERE/"export"
OUT.mkdir(exist_ok=True)
assy=cq.Assembly(name="PigBear")
parts=[]
dark="253447"; tire="202735"; anodized="ed8339"; alloy="afc2cf"; white="f4f8fa"

def add(name,part,col,group='body'):
    shape=part.val()
    assert shape.isValid() and shape.Volume()>0, name
    parts.append((name,shape,col,group))
    assy.add(shape,name=name,color=cq.Color(*(int(col[i:i+2],16)/255 for i in (0,2,4)),1))

def box(x,y,z,l,w,h,r=0):
    a=cq.Workplane().box(l,w,h)
    if r: a=a.edges('|Z').fillet(r)
    return a.translate((x,y,z))

def tube(x,y,b,t,r,hole=0):
    a=cq.Workplane().circle(r)
    if hole: a=a.circle(hole)
    return a.extrude(t-b).translate((x,y,b))

def wheel(x,y,z,r,width,bore=0):
    a=cq.Workplane("XZ").circle(r)
    if bore: a=a.circle(bore)
    return a.extrude(width).translate((x,y+width/2,z))

def board_data(folder):
    src=HERE.parent/'boards'/'rev-e'/'hardware'/folder/'exports'
    with zipfile.ZipFile(next(src.glob('*GERBER.zip'))) as z:
        dr=z.read('Drill_NPTH_Through.DRL').decode()
        path=z.read('Gerber_BoardOutlineLayer.GKO').decode()
    tool=re.search(r'(T\d+)C3\.20040',dr)[1]
    points=re.findall(r'X(-?[\d.]+)Y(-?[\d.]+)',dr.split('\n'+tool+'\n')[1].split('\nT')[0])
    assert len(points)==4 and '%FSLAX45Y45*%' in path
    xy=np.array(re.findall(r'G0[12]X(-?\d+)Y(-?\d+)',path),float)/1e5
    center=(xy.min(0)+xy.max(0))/2
    return *np.ptp(xy,axis=0), (np.array(points,float)-center).round(4).tolist()

def plate(name,part):
    cq.exporters.export(part,str(OUT/(name+'.step')))
    face=part.faces('>Z').val()
    cq.exporters.export(cq.Workplane(obj=face).translate((0,0,-face.Center().z)),str(OUT/(name+'.dxf')))

holes=[]
for name,x,col in [('blue-main',0,'1963a5'),('green-ctrl',-119,'168773'),('purple-bear-pi',132,'8356ae')]:
    l,w,drills=board_data(name)
    pcb=cq.Workplane().box(l,w,1.6).edges('|Z').fillet(3).faces('>Z').workplane().pushPoints(drills).hole(3.2004)
    add(name,pcb.translate((x,0,195.8)),col)
    for i,(a,b) in enumerate(drills):
        holes.append((name,round(x+a,4),b,3.4))
        add(name+'_spacer_'+str(i),tube(x+a,b,183,195,2.6,1.7),alloy)

posts=[(x,y) for x in (-172,72) for y in (-76,76)]
for i,(x,y) in enumerate(posts):
    holes.append(('pad',x,y,5.4))
    add('pad_post_'+str(i),tube(x,y,183,359,7,2.7),dark)
pad=box(0,0,0,280,280,6,18).faces('>Z').workplane().pushPoints([(x+50,y) for x,y in posts]).hole(5.4)
plate('landing_pad',pad)
add('landing_pad',pad.translate((-50,0,362)),white)

bits=cv2.aruco.generateImageMarker(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11),0,8)
img=np.kron(np.pad(bits,1,constant_values=255),np.ones((120,120),np.uint8))
cv2.imwrite(str(OUT/'tag36h11_0.png'),img)
for i,row in enumerate(bits):
    for j,val in enumerate(row):
        if not val: add(f'tag_{i}_{j}',box(-50+(3.5-i)*15,(3.5-j)*15,365.06,15,15,.12),'090a0e')
for sign in [-1,1]:
    add('stripe_'+str(sign),box(-50,sign*121,365.06,188,6,.12,2),anodized)
for i,(x,y) in enumerate([(200,-26),(200,26)]):
    holes.append(('lidar',x,y,4.4))
    add('sensor_post_'+str(i),tube(x,y,183,296,6,2.2),alloy)
add('sensor_mount',box(200,0,300,64,74,8,6),anodized)
add('sensor_base',tube(200,0,304,316,32),dark)
add('scan_window',tube(200,0,316,334,28),'101419')
add('sensor_cap',tube(200,0,334,339,32),anodized)
add('battery_envelope',box(0,0,143,212,132,68,7),dark)
for x in [-75,75]:
    add('tray_'+str(x),box(x,0,107,15,148,4),alloy)
    for s in [-1,1]:
        add('stay_'+str(x)+'_'+str(s),box(x,s*71,143,15,6,68),alloy)
        holes.append(('battery',x,71*s,3.4))
for key,dx,dy in [('FL',1,1),('FR',1,-1),('RL',-1,1),('RR',-1,-1)]:
    x,y=180*dx,160*dy

    add(key+'_barrel',tube(x,113*dy,135,272,16,9),dark)
    add(key+'_cap',tube(x,113*dy,272,284,16),anodized)
    add(key+'_collar',tube(x,113*dy,135,147,18,16),anodized)
    saddle=box(x,100*dy,180,38,20,6).cut(tube(x,113*dy,170,190,16))
    add(key+'_bridge',saddle,alloy)
    add(key+'_rod',tube(x,113*dy,70,200,8),alloy,key)
    add(key+'_knuckle',box(x,121*dy,60,34,38,20,4),anodized,key)
    add(key+'_motor',wheel(x,y,60,32,40),dark,key)
    add(key+'_rim',wheel(x,y,60,43,38,32),alloy,key)
    add(key+'_tyre',wheel(x,y,60,60,40,43).edges('%Circle').fillet(3),tire,key)
    add(key+'_hub',wheel(x,y+22*dy,60,22,4),anodized,key)
    for j in range(6):
        ang=j*math.pi/3
        add(f'{key}_bolt{j}',wheel(x+27*math.cos(ang),y+21*dy,60+27*math.sin(ang),2,2),alloy,key)
base=box(0,0,0,460,180,6,12)
for d in set(h[3] for h in holes):
    base=base.faces('>Z').workplane().pushPoints([(x,y) for _,x,y,dia in holes if dia==d]).hole(d)
plate('base',base)
add('base',base.translate((0,0,180)),alloy)
with (OUT/'drill.csv').open('w',newline='') as f:
    csv.writer(f).writerows([('part','x_mm','y_mm','diameter_mm'),*holes])
with (OUT/'parts.csv').open('w',newline='') as f:
    writer=csv.writer(f); writer.writerow(['part','group','length_mm','width_mm','height_mm','volume_mm3'])
    for n,s,c,g in parts:
        b=s.BoundingBox()
        writer.writerow([n,g,*[round(v,3) for v in (b.xlen,b.ylen,b.zlen,s.Volume())]])
assy.export(str(OUT/'pigbear.step'))
print('STEP parts:',len(parts),flush=True)
imported=cq.importers.importStep(str(OUT/'pigbear.step'))
assert len(imported.solids().vals())==len(parts)
cache={}
for name,shape,_,group in parts:
    for dz in ([0] if group=='body' else [-50,0,50]):
        obj=shape.translate((0,0,dz)) if dz else shape
        cache[name,dz]=(obj,obj.BoundingBox())
for a,b in itertools.combinations(parts,2):
    for dz in ([0] if a[3]==b[3] or 'body' not in (a[3],b[3]) else [-50,0,50]):
        (p,m),(q,l)=[cache[n,dz if g!='body' else 0] for n,s,c,g in (a,b)]
        if all(min(getattr(m,k+'max'),getattr(l,k+'max'))-max(getattr(m,k+'min'),getattr(l,k+'min'))>1e-5 for k in 'xyz'):
            assert p.intersect(q).Volume()<.01,(a[0],b[0],dz)
print('STEP readback and three-position envelope check passed.')
if __name__=='__main__':
    from render import preview
    preview(parts,OUT)
