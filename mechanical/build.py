import csv, itertools, argparse
from model import *
from suspension import suspension, spring, GUIDE, Y
from chassis import chassis
from dock import landing, cradle
from wheelset import wheelset

CORNERS=[('FL',180,1),('FR',180,-1),('RL',-180,1),('RR',-180,-1)]

def make():
    vehicle=Kit()
    chassis(vehicle)
    landing(vehicle)
    unit=suspension()
    for name,shape,color in wheelset():
        unit.add(name,shape.translate((0,160,60)),color,'wheel')
    for key,x,s in CORNERS:
        vehicle.mount(unit,key,x,s)
    return vehicle,unit

def posed(unit,dz):
    out=Kit()
    for n,q,c,g in unit.items:
        if g=='coil':
            q=spring(dz).val().translate((GUIDE if n.endswith('1') else -GUIDE,Y,0))
            assert q.isValid() and len(q.Solids())==1
        elif g!='body':
            q=q.translate((0,0,dz))
        out.items.append((n,q,c,g))
    return out

def interference(kit,moving=False):
    rows=[(n,s,g,s.BoundingBox()) for n,s,_,g in kit.items]
    for (n,a,g,m),(k,b,h,l) in itertools.combinations(rows,2):
        if moving and (g==h or {g,h}=={'slide','wheel'}):
            continue
        if n[:3]==k[:3] and n[:2] in ('FR','RL','RR') and n[2]=='_':
            continue
        if all(min(getattr(m,j+'max'),getattr(l,j+'max'))-max(getattr(m,j+'min'),getattr(l,j+'min'))>1e-4 for j in 'xyz'):
            v=a.intersect(b).Volume()
            if v>.001:
                print(n,k,round(v,4),flush=True)
                yield n,k

def verify(vehicle,unit):
    errors=list(interference(vehicle))
    for dz in (-50,50):
        pose=posed(unit,dz)
        v=Kit()
        v.items=[p for p in vehicle.items if p[0][:3] not in {key+'_' for key,_,_ in CORNERS}]
        for key,x,s in CORNERS:
            v.mount(pose,key,x,s)
        errors.extend(interference(v,True))
    for opened in [False,True]:
        model=cradle(opened)
        tube_z=404 if opened else 381.5
        model.add('skid',tube(0,0,-43,43,6,4.5).rotate((0,0,0),(0,1,0),90).translate((0,110,tube_z)),steel)
        errors.extend(interference(model))
    assert not errors, errors

def save(vehicle,unit):
    with (OUT/'parts.csv').open('w',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['part','group','length_mm','width_mm','height_mm','volume_mm3'])
        for n,s,c,g in vehicle.items:
            b=s.BoundingBox()
            writer.writerow([n,g,*[round(v,3) for v in (b.xlen,b.ylen,b.zlen,s.Volume())]])
    path=OUT/'pigbear.step'
    vehicle.export(path)
    unit.export(OUT/'corner.step')
    cradle().export(OUT/'dock.step')
    for n,s,_,_ in vehicle.items:
        if n in ('cover','roof','sensor_mount','FL_shoe','FL_carriage','FL_tower','FL_axle_cap','FL_rim','FL_end_cover','FL_top_pin','FL_bottom_pin','FL_guide_0','FL_bushing_0','FL_rod_eye','FL_top_eye','FL_fixed_seat_0','FL_moving_seat_0','dock0_saddle','dock0_arm'):
            stem=n.split('_',1)[-1] if n.startswith(('FL_','dock0_')) else n
            stem=stem.removesuffix("_0")
            part=s.translate(tuple(-v for v in s.BoundingBox().center.toTuple()))
            cq.exporters.export(part,str(OUT/(stem+'.step')))
    imported=cq.importers.importStep(str(path))
    assert len(imported.solids().vals())==sum(len(s.Solids()) for _,s,_,_ in vehicle.items)

if __name__=='__main__':
    args=argparse.ArgumentParser()
    args.add_argument('tasks',nargs='*',default=['check','export','render'])
    tasks=args.parse_args().tasks
    vehicle,unit=make()
    print(len(vehicle.items),flush=True)
    if 'check' in tasks:
        verify(vehicle,unit)
    if 'export' in tasks:
        save(vehicle,unit)
        from drawing import interfaces
        interfaces()
    if 'render' in tasks:
        from render import preview
        preview(vehicle,unit)
