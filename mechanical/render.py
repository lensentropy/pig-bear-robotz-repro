import os, tempfile
from collections import defaultdict
import numpy as np
import cv2
import mitsuba as mi
from model import *
mi.set_variant('scalar_rgb')
T=mi.ScalarTransform4f

def coil_mesh(shape):
    b=shape.BoundingBox()
    a=np.linspace(0,19,19*60+1)
    z=np.interp(a,[0,1,18,19],[b.zmin+.775,b.zmin+2.475,b.zmax-2.475,b.zmax-.775])
    theta=a[:,None]*2*np.pi+(np.pi if b.center.y<0 else 0)
    phi=np.arange(16)*2*np.pi/16
    r=10.25+.775*np.cos(phi)
    v=np.stack([b.center.x+r*np.cos(theta),b.center.y+r*np.sin(theta),z[:,None]+.775*np.sin(phi)],axis=2)
    i=np.arange((len(a)-1)*16)
    j=i+1-(i%16==15)*16
    return v.reshape((-1,3)),np.vstack([np.stack([i,i+16,j],1),np.stack([j,i+16,j+16],1)])

def mesh_set(items,tmp):
    groups=defaultdict(list)
    repeated={}
    for name,shape,c,g in items:
        if g=='coil':
            groups[c].append(coil_mesh(shape))
            continue
        if name[:3] in ('FL_','FR_','RL_','RR_'):
            if name[3:] not in repeated:
                v,f=shape.tessellate(.09,.17)
                repeated[name[3:]]=(np.array([p.toTuple() for p in v])-[180,0,0],np.array(f))
            v,f=repeated[name[3:]]
            groups[c].append(((v*([-1,-1,1] if name[1]=='R' else [1,1,1])+[180 if name[0]=='F' else -180,0,0]),f))
        else:
            v,f=shape.tessellate(.09,.17)
            groups[c].append((np.array([p.toTuple() for p in v]),np.array(f)))
    objects={}
    for c,chunks in groups.items():
        color=[(int(c[i:i+2],16)/255)**2.2 for i in (0,2,4)]
        metal=c in (silver,steel,'d6dce0','bfc6c9')
        props=mi.Properties()
        props['bsdf']=mi.load_dict({'type':'principled','base_color':{'type':'rgb','value':color},
                 'metallic':.72 if metal else .12,'roughness':.28 if metal else .45})
        V,F=[],[]
        offset=0
        for v,f in chunks:
            V.append(v)
            F.append(f+offset)
            offset+=len(v)
        target=Path(tmp)/(c+'.ply')
        triangles=np.empty(sum(map(len,F)),dtype=[('n','u1'),('p','<i4',(3,))])
        triangles['n']=3
        triangles['p']=np.vstack(F)
        with target.open('wb') as fp:
            fp.write(f"ply\nformat binary_little_endian 1.0\nelement vertex {offset}\nproperty float x\nproperty float y\nproperty float z\nelement face {len(triangles)}\nproperty list uchar int vertex_indices\nend_header\n".encode())
            np.vstack(V).astype('<f4').tofile(fp)
            triangles.tofile(fp)
        objects['p'+c]={'type':'ply','filename':str(target),'bsdf':props['bsdf']}
    return objects

def render(items,name,center,direction,span,size,floor=False,spp=24):
    print(name,flush=True)
    ratio=float(os.getenv('PB_SCALE','1'))
    width,height=[round(i*ratio) for i in size]
    pos=np.array(center)+np.array(direction)*1000
    transform=T().look_at(origin=pos.tolist(),target=center,up=[0,0,1]) @ T().scale([span*.5,span*.5,1])
    def light(pos,w,h,e):
        return {'type':'rectangle','to_world':T().look_at(origin=pos,target=center,up=[0,0,1]) @ T().scale([w,h,1]),
                'emitter':{'type':'area','radiance':{'type':'rgb','value':e}}}
    data={'type':'scene','integrator':{'type':'path','max_depth':5,'hide_emitters':True},
          'sensor':{'type':'orthographic','to_world':transform,
            'film':{'type':'hdrfilm','width':width,'height':height,'pixel_format':'rgba','filter':{'type':'gaussian'}}},
          'sky':{'type':'constant','radiance':{'type':'rgb','value':.55}},
          'key':light([450,-520,920],510,490,3.0),
          'rim':light([-540,370,760],440,270,3.5),
          'fill':light([710,580,360],170,500,2.0)}
    if floor:
        data['floor']={'type':'rectangle','to_world':T().translate([0,0,-.2]) @ T().scale(4000),
                       'bsdf':{'type':'diffuse','reflectance':{'type':'rgb','value':[.68,.695,.705]}}}
    with tempfile.TemporaryDirectory() as tmp:
        scene=mi.load_dict({**data,**mesh_set(items,tmp)})
    print("tracing",flush=True)
    pixels=np.array(mi.render(scene,spp=int(os.getenv('PB_SPP',spp))))
    rgb=pixels[:,:,:3]
    if not floor:
        rgb+=np.array([.97,.97,.97])*(1-pixels[:,:,3:])
    rgb=np.where(rgb<.78,rgb,.78+.25*(1-np.exp(-4*(rgb-.78))))
    srgb=np.clip(rgb**(1/2.2)*255+.5,0,255).astype('uint8')
    result=cv2.bilateralFilter(srgb,7,55,2)
    cv2.imwrite(str(OUT/(name+'.png')),result[:,:,::-1])

def preview(vehicle,unit):
    from dock import cradle
    targets=os.getenv("PB_VIEWS","assembly exploded suspension docking_detail enclosure").split()
    if 'assembly' in targets:
        render(vehicle.items,'assembly',[0,0,191],[.82,-1.32,.82],784,(1800,1500),True,48)
    if 'exploded' in targets:
        items=[]
        for n,q,c,g in unit.items:
            if g!='wheel':
                continue
            shift={'axle':-120,'hub_motor':-78,'rim':2,'tire':176,'end_cover':273}
            dy=shift.get(n,78 if n.startswith('motor') else 324)
            items.append((n,q.translate((0,dy,0)),c,g))
        render(items,'exploded',[0,226,60],[1.25,.78,.69],577,(2000,880))
    if 'suspension' in targets:
        items=[p for p in unit.items if p[3]!='wheel' or p[0]=='axle']
        items=[(n,s.translate((92,0,0)),c,g) for n,s,c,g in items]
        for n,q,c,g in unit.items:
            if g=='wheel' and n!='axle':
                continue
            q=q.cut(box(0,165,189,130,102,380).val()) if g!='coil' else q
            if q.Solids():
                items.append((n,q.translate((-92,0,0)),c,g))
        render(items,'suspension',[0,110,185],[.54,1.8,.49],385,(1550,1440))
    if 'docking_detail' in targets:
        items=[]
        for x,open_ in [(-66,True),(66,False)]:
            for n,q,c,g in cradle(open_).items:
                items.append((n,q.translate((x,0,0)),c,g))
            items.append(('skid',tube(0,0,-43,43,6,4.5).rotate((0,0,0),(0,1,0),90).translate((x,110,404 if open_ else 381.5)).val(),steel,'body'))
            pad=box(x,110,362,100,78,6,6)
            for y in [90,130]:
                pad=pad.cut(tube(x,y,357,366,2.75))
            items.append(('pad',pad.val(),ivory,'body'))
        render(items,'docking_detail',[0,110,379],[.66,-1.55,1.25],262,(1800,880))
    if 'enclosure' in targets:
        items=[]
        for n,q,c,g in vehicle.items:
            if n.startswith(('FL_','FR_','RL_','RR_','dock','pad_','deck','post','landing','tag','sensor','scan','lidar')):
                continue
            if n.startswith(('roof','cover_screw','stop_')):
                dz=267
            elif n.startswith('aux_'):
                dz=174
            elif n=='cover' or n.startswith(('lamp_','grommet','ring','mesh','rail')):
                dz=100
            elif n.startswith(('blue','green','purple')):
                dz=27
            else:
                dz=0
            items.append((n,q.translate((0,0,dz)),c,g))
        render(items,'enclosure',[0,0,329],[.85,-1.8,1.12],665,(1750,1780))
