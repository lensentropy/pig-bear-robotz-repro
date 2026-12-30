import ezdxf
from ezdxf import units
from ezdxf.addons.drawing import Frontend, RenderContext, layout, pymupdf, config
from model import *

def interfaces():
    doc=ezdxf.new("R2010",setup=True,units=units.MM)
    m=doc.modelspace()
    for name,rgb,w in [('PROFILE',(39,50,60),40),('DATUM',(126,143,155),18),('DIM',(16,88,111),25),('PART',(191,103,8),35)]:
        layer=doc.layers.add(name,lineweight=w)
        layer.rgb=rgb

    def line(a,b,layer='DATUM'):
        m.add_line(a,b,dxfattribs={'layer':layer})

    def text(x,y,value,height=4,layer='PROFILE'):
        m.add_text(value,height=height,dxfattribs={'layer':layer,'style':'OpenSans'}).set_placement((x,y))

    def size(a,b,d,vertical=False):
        dim=m.add_linear_dim(base=(d,0) if vertical else (0,d),p1=a,p2=b,angle=90 if vertical else 0,
            dxfattribs={'layer':'DIM'},override={'dimlfac':1.0,'dimtxt':4.4,'dimasz':3,'dimexo':1.5,'dimexe':2,'dimgap':1,'dimdec':1,'dimzin':8})
        dim.render()

    def profile(file,center,normal,offset):
        plane=cq.Face.makePlane(650,650,center,normal)
        for solid in cq.importers.importStep(str(OUT/file)).solids().vals():
            b=solid.BoundingBox()
            if normal[1] and not b.ymin<114<b.ymax:
                continue
            layer='PART' if normal[1] and (102<b.zlen<104 or 115<b.zlen<117) else 'PROFILE'
            for e in solid.intersect(plane).Edges():
                pts,_=e.sample(.02)
                points=[(p.x+offset[0],(p.z if normal[1] else p.y)+offset[1]) for p in pts]
                m.add_lwpolyline(points,close=e.IsClosed(),dxfattribs={'layer':layer})

    text(16,397,'PIG-BEAR',7)
    text(85,397,'MECHANICAL INTERFACES',6,'DIM')
    text(478,397,'PB-M01    /    1:1    /    mm',4.6)
    line((16,388),(578,388),'PROFILE')
    text(16,374,'01    SUSPENSION   /   SECTION',5)
    text(249,374,'02    DOCKING PLATE   /   TOP',5)
    line((225,18),(225,378))
    profile('corner.step',(0,114,180),(0,1,0),(115,2))
    profile('landing_pad.step',(0,0,0),(0,0,1),(402,194))
    for x in (79,115,151):
        line((x,43),(x,342))
    for y in (62,88,318):
        line((105,y),(125,y))
    size((79,284),(151,284),354)
    size((115,88),(115,318),28,True)
    size((79,62),(79,284),49,True)
    size((151,78),(151,181),184,True)
    size((164,50),(138,337),207,True)
    size((66,50),(164,50),34)
    text(20,15,'2 x DIA 12 GUIDE     /     DIA 8 PIN     /     100 TRAVEL',3.65,'DIM')
    for x in (316,488):
        line((x,50),(x,338))
    for y in (84,304):
        line((276,y),(528,y),'PART')
        for x in (316,488):
            m.add_lwpolyline([(x-15,y-27),(x+15,y-27),(x+15,y+27),(x-15,y+27)],close=True,dxfattribs={'layer':'PART'})
    size((316,324),(488,324),345)
    size((262,316),(542,316),360)
    size((528,84),(528,304),558,True)
    size((524,54),(524,334),575,True)
    size((316,64),(316,104),248,True)
    size((337,115),(502,115),36)
    text(250,15,'8 x DIA 5.5 SADDLE      /      4 x DIA 5.5 POST      /      DIA 12 SKID      /      PLATE 6',3.9,'DIM')
    doc.saveas(OUT/'interfaces.dxf')
    backend=pymupdf.PyMuPdfBackend()
    cfg=config.Configuration(background_policy=config.BackgroundPolicy.WHITE)
    Frontend(RenderContext(doc),backend,config=cfg).draw_layout(m)
    page=layout.Page(594,420,layout.Units.mm,margins=layout.Margins.all(10))
    (OUT/'interfaces.png').write_bytes(backend.get_pixmap_bytes(page,fmt='png',dpi=110))

if __name__=='__main__':
    interfaces()
