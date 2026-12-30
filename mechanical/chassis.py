import csv, re, zipfile
import numpy as np
from model import *
from dock import POSTS
from suspension import FOOT

def board_data(folder):
    src=HERE.parent/'boards'/'rev-g'/'hardware'/folder/'exports'
    with zipfile.ZipFile(next(src.glob('*GERBER.zip'))) as z:
        dr=z.read('Drill_NPTH_Through.DRL').decode()
        path=z.read('Gerber_BoardOutlineLayer.GKO').decode()
    tool=re.search(r'(T\d+)C3\.20040',dr)[1]
    points=re.findall(r'X(-?[\d.]+)Y(-?[\d.]+)',dr.split('\n'+tool+'\n')[1].split('\nT')[0])
    assert len(points)==4 and '%FSLAX45Y45*%' in path
    xy=np.array(re.findall(r'G0[12]X(-?[\d.]+)Y(-?[\d.]+)',path),float)/1e5
    center=(xy.min(0)+xy.max(0))/2
    return *np.ptp(xy,axis=0), (np.array(points,float)-center).round(4).tolist()

def electronics(kit,holes):
    for name,x,col in [('blue-main',0,'1963a5'),('green-ctrl',-119,'168773'),('purple-bear-pi',132,'8356ae')]:
        l,w,drills=board_data(name)
        pcb=box(0,0,0,l,w,1.6,3).faces('>Z').workplane().pushPoints(drills).hole(3.2004)
        kit.add(name,pcb.translate((x,0,195.8)),col)
        for i,(a,b) in enumerate(drills):
            p=x+a
            holes.append((name,round(p,4),b,3.4))
            kit.add(name+'_spacer_'+str(i),tube(p,b,183,195,2.6,1.5),silver)
            kit.add(name+'_screw_'+str(i),screw(p,b,196.6,3,18),steel)

def enclosure(kit,holes):
    shell=box(0,0,221,446,124,76,14).cut(box(0,0,221,441,119,80,11.5))
    top=box(0,0,262,448,126,6,15).edges('>Z').chamfer(1.4)
    aux_holes=[]
    for board,x,color in [('wine-bus',-154,'86384e'),('motion-interface',-64,'20757b'),('amber-height',18,'bc721e')]:
        l,w,pts=board_data(board)
        pos=[(dx,-dy) for dx,dy in pts]
        pcb=box(0,0,0,l,w,1.6,2.4892).faces('>Z').workplane().pushPoints(pos).hole(3.2004)
        kit.add('aux_'+board,pcb.translate((x,0,246.2)),color)
        for i,(dx,dy) in enumerate(pos):
            px=round(x+dx,4)
            tag=f'aux_{board}_{i}'
            aux_holes.append([board,px,dy,'M3',4])
            top=top.cut(tube(px,dy,258,263,1.5))
            kit.add(tag+'_post',tube(px,dy,247,259,2.6,1.5),silver)
            kit.add(tag+'_stud',tube(px,dy,255,262.5,1.5),steel)
            bolt=screw(0,0,0,3,8).rotate((0,0,0),(1,0,0),180)
            kit.add(tag+'_screw',bolt.translate((px,dy,245.4)),steel)
    with (OUT/'roof_drill.csv').open('w',newline='') as f:
        csv.writer(f).writerows([('board','x_mm','y_mm','thread','depth_from_underside_mm'),*aux_holes])
    for j,x in enumerate([-201,20,201]):
        for s in [-1,1]:
            label=f'{j}_{s}'
            y=s*54
            holes.append(('cover',x,y,4.4))
            kit.add('cover_tie_'+label,tube(x,y,183,259,4.5,2),graphite)
            kit.add('cover_screw_'+label,screw(x,y,265,4,16),steel)
            kit.add('tie_stud_'+label,tube(x,y,177,193,2),steel)
            top=top.cut(tube(x,y,258,266,2.25))
    for k in range(10):
        cut=box(-79+8*k,0,223,4,132,32).edges('|Y').fillet(1.95)
        shell=shell.cut(cut)
    for s in [-1,1]:
        kit.add('mesh_'+str(s),box(-43,s*58.5,223,88,2,44),black)
        kit.add('rail_'+str(s),box(0,s*63,248,404,2,4,0.8),orange)
        for i in range(3):
            x=83+i*15
            shell=shell.cut(transverse(x,61*s,221,5,10))
            kit.add(f'grommet_{s}_{i}',transverse(x,62*s,221,5,9,3),black)
            kit.add(f'ring_{s}_{i}',transverse(x,64*s,221,6.5,4,5),steel)
    for i,y in enumerate([-26,26]):
        top=top.cut(tube(200,y,258,266,2.2))
        kit.add('sensor_post_'+str(i),tube(200,y,265,296,6,2),steel)
        kit.add('sensor_lower_'+str(i),screw(0,0,0,4,16).rotate((0,0,0),(1,0,0),180).translate((200,y,259)),silver)
    top=top.cut(tube(135,0,258,266,11.1))
    kit.add('stop_body',tube(135,0,236,265,11),black)
    kit.add('stop_bezel',tube(135,0,265,270,22),'edae12')
    kit.add('stop_stem',tube(135,0,270,278,10),graphite)
    kit.add('stop_button',tube(135,0,278,292,18).edges('%Circle').fillet(3),'c33a2b')
    for i,y in enumerate((-31,31)):
        front=lambda a: a.rotate((0,0,0),(0,1,0),90).translate((0,y,222))
        shell=shell.cut(front(tube(0,0,218,226,14.1)))
        kit.add('lamp_case_'+str(i),front(tube(0,0,204,223,14)),graphite)
        kit.add('lamp_bezel_'+str(i),front(tube(0,0,223,230,17,12).edges('>Z').chamfer(1.2)),black)
        kit.add('lamp_lens_'+str(i),front(tube(0,0,223,229,12)),'c9d9db')
        kit.add('lamp_trim_'+str(i),front(tube(0,0,229,230,12,10)),silver)
    kit.add('cover',shell,ivory)
    kit.add('roof',top,graphite)
    mount=box(200,0,300,70,80,8,9)
    for i,y in enumerate([-26,26]):
        mount=mount.cut(tube(200,y,295,305,2.2)).cut(tube(200,y,300,305,3.7))
        kit.add('sensor_upper_'+str(i),screw(200,y,300,4,14),silver)
    kit.add('sensor_mount',mount,steel)
    kit.add('sensor_base',tube(200,0,304,316,32).edges('%Circle').chamfer(1),graphite)
    kit.add('scan_window',tube(200,0,316,334,28),'151a1e')
    kit.add('sensor_cap',tube(200,0,334,339,32).edges('>Z').fillet(2),graphite)
    kit.add('sensor_rim',tube(200,0,312,314,32.3,32),orange)
    for k in range(4):
        a=math.pi*k/2
        kit.add('lidar_screw_'+str(k),socket(200+24*math.cos(a),24*math.sin(a),339,2.2,1.4),steel)

def chassis(kit):
    holes=[('tower',x+i,76*s,5.5) for x in (-180,180) for i in FOOT for s in [-1,1]]
    electronics(kit,holes)
    enclosure(kit,holes)
    for i,(x,y) in enumerate(POSTS):
        holes.append(('pad',x,y,5.5))
        kit.add('pad_post_'+str(i),tube(x,y,183,359,7,2.5),steel)
        kit.add('post_screw_'+str(i),screw(0,0,0,5,18).rotate((0,0,0),(1,0,0),180).translate((x,y,177)),silver)
    kit.add('battery_envelope',box(0,0,143,212,132,68,7),graphite)
    for x in [-75,75]:
        strap=box(x,0,107,15,148,4)
        for s in [-1,1]:
            y=71*s
            strap=strap.union(box(x,y,143,15,6,68)).cut(tube(x,y,161,178,1.5))
            holes.append(('battery',x,y,3.4))
            kit.add(f'strap_screw_{x}_{s}',screw(x,y,183,3,18),steel)
        kit.add('strap_'+str(x),strap,steel)
    base=box(0,0,0,460,180,6,12)
    for d in sorted(set(h[3] for h in holes)):
        base=base.faces('>Z').workplane().pushPoints([(x,y) for _,x,y,dia in holes if dia==d]).hole(d)
    plate('base',base)
    kit.add('base',base.translate((0,0,180)),graphite)
    with (OUT/'drill.csv').open('w',newline='') as f:
        csv.writer(f).writerows([('part','x_mm','y_mm','diameter_mm'),*holes])
