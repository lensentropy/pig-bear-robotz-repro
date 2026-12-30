import json
from pathlib import Path
import cv2
import numpy as np
from .vision import TAG_SIZE_M, TAG_CORNERS_M

def detect(image, K, distortion=None, limit_px=2.0):
    dictionary=cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_36h11)
    params=cv2.aruco.DetectorParameters()
    params.cornerRefinementMethod=cv2.aruco.CORNER_REFINE_SUBPIX
    corners,ids,_=cv2.aruco.ArucoDetector(dictionary,params).detectMarkers(image)
    if ids is None or list(ids.flatten()).count(0)!=1:
        return None
    uv=np.ascontiguousarray(corners[list(ids.flatten()).index(0)].reshape(4,2),dtype=float)
    if min(np.linalg.norm(uv-np.roll(uv,1,axis=0),axis=1))<24:
        return None
    obj=np.c_[TAG_CORNERS_M[[0,3,2,1]],np.zeros(4)]
    K=np.asarray(K,dtype=float)
    ok,rv,tv=cv2.solvePnP(obj,uv,K,distortion,flags=cv2.SOLVEPNP_ITERATIVE)
    if not ok:
        return None
    rot=cv2.Rodrigues(rv)[0]
    centre=(-rot.T@tv).ravel()
    reproj=cv2.projectPoints(obj,rv,tv,K,distortion)[0].reshape(4,2)
    rms=float(np.sqrt(np.mean(np.sum((reproj-uv)**2,axis=1))))
    if not (0 < centre[2] and rms <= limit_px and np.isfinite(centre).all()
            and np.min((rot@obj.T+tv)[2])>0):
        return None
    return {"camera_xyz_m": centre.tolist(),"rms_px":rms,"corners_px":uv.tolist()}

def self_test():
    src=Path(__file__).resolve().parents[1]/'mechanical/export/tag36h11_0.png'
    im=cv2.imread(str(src),cv2.IMREAD_GRAYSCALE)
    K=np.array([[800.,0,480],[0,800.,360],[0,0,1]])
    assert detect(np.full((720,960),255,np.uint8),K) is None

    p=TAG_SIZE_M*5/8
    obj=np.array([[p,p,0],[p,-p,0],[-p,-p,0],[-p,p,0]],float)
    R=np.array([[0.,-1,0],[-1,0,0],[0,0,-1]])
    xy=np.float32([[0,0],[1199,0],[1199,1199],[0,1199]])
    cases=[]
    for centre in [np.array([0,0,.6]),np.array([.07,-.045,.45]),np.array([-.08,.06,.55])]:
        uv=K@R@(obj-centre).T
        M=cv2.getPerspectiveTransform(xy,(uv[:2]/uv[2]).T.astype(np.float32))
        frame=cv2.warpPerspective(im,M,(960,720),borderValue=255)
        result=detect(frame,K)
        assert result is not None
        err=float(np.linalg.norm(centre-result['camera_xyz_m']))
        assert err < .015,err
        cases.append(dict(truth_m=centre.tolist(),error_m=err,**result))
    print(json.dumps(cases,indent=2))

if __name__=='__main__':
    self_test()
