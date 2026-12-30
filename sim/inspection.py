from pathlib import Path
import csv
import math
import sys
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
LAB=ROOT/'ros2_ws/src/pigbear_lab'
sys.path.insert(0,str(LAB))
from pigbear_lab.scan import scene, sweep
from host.pigbear_host.navigation import GridMap, NavigationController, DWAConfig, pose_is_free

WORLD=scene(LAB/'worlds/pigbear_inspection.sdf')
ROBOT_RADIUS_M=.32
GOALS=[(1.65,1.25),(3.55,2.65),(4.85,1.45),(5.25,-1.15),(3.95,-2.85),(1.15,-2.45)]

def raster():
    grid=GridMap(120,80,.1,-6,-4)
    grid.set_border()
    for i in range(grid.width):
        for j in range(grid.height):
            x,y=grid.grid_to_world(i,j)
            for cx,cy,cz,pitch,d in WORLD:
                if cz<0: continue
                inside=(math.hypot(x-cx,y-cy)<=d[0]+.07 if len(d)==2
                        else abs(x-cx)<=d[0]+.05 and abs(y-cy)<=d[1]+.05)
                if inside: grid.set_occupied(i,j)
    return grid

def residual(points):
    out=np.full(len(points),np.inf)
    gradients=np.zeros_like(points)
    for x,y,z,pitch,d in WORLD:
        if z<0 or pitch: continue
        vec=points-np.array([x,y])
        if len(d)==2:
            length=np.linalg.norm(vec,axis=1)
            err=length-d[0]
            n=vec/np.maximum(length[:,None],1e-9)
        else:
            delta=np.abs(vec)-np.array(d[:2])
            axis=np.argmax(delta,axis=1)
            n=np.eye(2)[axis]*np.sign(vec)
            err=delta.max(axis=1)
        use=abs(err)<abs(out)
        out[use]=err[use]
        gradients[use]=n[use]
    return out,gradients

def correct(pose,ranges):
    pose=np.array(pose,float)
    angles=np.linspace(-np.pi,np.pi,len(ranges),endpoint=False)
    ok=np.isfinite(ranges)
    for _ in range(4):
        a=angles[ok]+pose[2]
        p=np.column_stack((np.cos(a),np.sin(a)))*ranges[ok,None]
        p+=.2*np.array([np.cos(pose[2]),np.sin(pose[2])])
        err,n=residual(p+pose[:2])
        use=np.abs(err)<.12
        if np.count_nonzero(use)<8:break
        J=np.c_[n,p[:,0]*n[:,1]-p[:,1]*n[:,0]][use]
        weight=np.minimum(1,.025/np.maximum(1e-8,np.abs(err[use])))
        delta=np.linalg.solve((J.T*weight)@J+np.diag([2,2,1]),-(J.T*weight)@err[use])
        pose+=delta
        if np.linalg.norm(delta)<1e-5:break
    return pose

def advance(pose,v,w,dt):
    a=pose[2]+w*dt/2
    return pose+np.array([v*dt*math.cos(a),v*dt*math.sin(a),w*dt])

def drive(seed=42):
    rng=np.random.default_rng(seed)
    dt=.2
    grid=raster()
    cfg=DWAConfig(robot_radius_m=ROBOT_RADIUS_M,goal_tolerance_m=.13,max_speed_mps=.55,
                  linear_speed_samples=6,angular_samples=13,sim_dt_s=.1,heading_lookahead_m=.42,predict_time_s=.8)
    nav=NavigationController(grid,cfg)
    truth=np.array([-3.2,0.,0.])
    estimate=truth+np.array([.038,-.026,.015])
    odom=estimate.copy()
    samples=[]
    for i,goal in enumerate(GOALS):
        assert nav.set_goal(goal)
        for k in range(150):
            t=round(len(samples)*dt,3)
            scan=np.array(sweep(WORLD,*truth,360))
            scan+=rng.normal(0,.012,len(scan))
            scan[rng.random(len(scan))<.04]=np.inf
            estimate=correct(estimate,scan)
            cmd=nav.update(tuple(estimate),t)
            v,w=cmd.linear_mps,cmd.angular_rps
            samples.append([t,i+1,*truth,*estimate,*odom,v,w,np.linalg.norm(estimate[:2]-truth[:2])])
            if nav.status=='reached':break
            assert cmd.safe and cmd.kind!='no_path',(i,nav.status,estimate)
            for _ in range(4):
                truth=advance(truth,v,w,dt/4)
                assert pose_is_free(grid,*truth[:2],cfg.robot_radius_m)
            measured=(v*1.013+rng.normal(0,.005),w+.007+rng.normal(0,.009))
            estimate=advance(estimate,*measured,dt)
            odom=advance(odom,*measured,dt)
        else: raise RuntimeError((i,estimate,nav.status))
    return np.array(samples)

def export(data):
    import matplotlib
    matplotlib.use('Agg')
    from matplotlib import pyplot as plt
    from matplotlib.patches import Rectangle, Circle
    path=ROOT/'sim/inspection'
    path.mkdir(exist_ok=True)
    with (path/'route.csv').open('w',newline='') as f:
        w=csv.writer(f)
        w.writerow('time_s stop x_m y_m yaw_rad est_x est_y est_yaw odom_x odom_y odom_yaw v_mps w_radps xy_error_m'.split())
        w.writerows(data.round(7))
    fig,(ax,err)=plt.subplots(1,2,figsize=(13,5),gridspec_kw=dict(width_ratios=[1.55,1]))
    for x,y,z,pitch,d in WORLD:
        if z<0:continue
        if len(d)==2: shape=Circle((x,y),d[0],color='#304d60')
        else: shape=Rectangle((x-d[0],y-d[1]),2*d[0],2*d[1],color='#a8bac1' if pitch else '#304d60')
        ax.add_patch(shape)
    dist=np.linalg.norm(data[:,8:10]-data[:,2:4],axis=1)
    for start,curve,label,color in [(8,dist,'Odometry','#cf692f'),(5,data[:,-1],'Lidar + odometry','#007b77')]:
        ax.plot(data[:,start],data[:,start+1],c=color,lw=2,label=label)
        err.plot(data[:,0],curve*100,c=color,label=label)
    for i,(x,y) in enumerate(GOALS):
        ax.scatter([x],[y],s=160,c='#007b77',edgecolor='white',zorder=3)
        ax.text(x,y,str(i+1),ha='center',va='center',c='white',fontsize=8,zorder=4)
    ax.set(xlim=(-4.8,6),ylim=(-3.6,3.6),aspect='equal',xlabel='X (m)',ylabel='Y (m)')
    ax.set_title('Inspection route   /   A* and DWA',loc='left')
    err.set_title('Planar position error',loc='left')
    err.set(xlabel='Time (s)',ylabel='Error (cm)',ylim=(0,None))
    err.legend(frameon=False)
    for p in (ax,err):
        p.grid(alpha=.18)
        p.set_axisbelow(True)
        p.spines[['right','top']].set_visible(False)
    fig.tight_layout()
    fig.savefig(path/'route.png',dpi=145)
    plt.close(fig)

if __name__=='__main__':
    export(drive())
