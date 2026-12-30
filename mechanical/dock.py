import cv2
import numpy as np
from model import *

POSTS=[(x,s*79) for x in (-115,50) for s in (-1,1)]
STATIONS=[(x,s) for x in (-136,36) for s in (-1,1)]

def cradle(opened=False):
    kit=Kit()
    block=box(0,110,377,30,54,24,3)
    throat=[(94,391),(103,381),(103,374),(117,374),(117,381),(126,391)]
    block=block.cut(cq.Workplane('YZ').polyline(throat).close().extrude(34,both=True))
    arm=box(0,109,392.5,11,50,6,5).edges('>Z').chamfer(.7)
    for i,y in enumerate((90,130)):
        block=block.cut(tube(0,y,364,391,2.5))
        arm=arm.cut(tube(0,y,388,398,2.75))
        kit.add('stud_'+str(i),screw(0,0,0,5,20).rotate((0,0,0),(1,0,0),180).translate((0,y,359)),steel)
    kit.add('saddle',block,graphite)
    kit.add('liner',box(0,110,374.75,28,13,1.5,1),black)
    kit.add('thrust',tube(0,90,389,389.5,5,2.6),silver)
    kit.add('pivot',screw(0,90,395.5,5,14),silver)
    if not opened:
        kit.add('lock',screw(0,130,395.5,5,14),black)
    else:
        arm=arm.rotate((0,90,0),(0,90,1),90)
    kit.add('arm',arm,orange)
    return kit

def landing(kit):
    pad=box(-50,0,362,280,280,6,18)
    for i,(x,y) in enumerate(POSTS):
        pad=pad.cut(tube(x,y,358,366,2.75))
        kit.add('deck_bolt_'+str(i),screw(x,y,365,5,18),steel)
    saddle=cradle()
    for j,(x,s) in enumerate(STATIONS):
        for y in (90,130):
            pad=pad.cut(tube(x,s*y,358,366,2.75))
        kit.mount(saddle,'dock'+str(j),x,s)
    for x in [-173,73]:
        for y in [-50,50]:
            pad=pad.cut(box(x,y,362,12,61,12,5.9))
    plate('landing_pad',pad.translate((50,0,-362)))
    kit.add('landing_pad',pad,ivory)
    bits=cv2.aruco.generateImageMarker(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11),0,8)
    img=np.kron(np.pad(bits,1,constant_values=255),np.ones((120,120),np.uint8))
    cv2.imwrite(str(OUT/'tag36h11_0.png'),img)
    squares=[box(-50+(3.5-i)*15,(3.5-j)*15,365.06,15,15,.12).val()
             for (i,j),v in np.ndenumerate(bits) if not v]
    kit.add('tag36h11',cq.Compound.makeCompound(squares),'101112')
