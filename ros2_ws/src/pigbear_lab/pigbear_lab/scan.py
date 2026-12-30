from math import cos, sin, pi, sqrt, inf
from xml.etree import ElementTree as ET

def scene(path):
    shapes=[]
    for model in ET.parse(path).findall('world/model'):
        x,y,z,roll,pitch,yaw=map(float,model.findtext('pose').split())
        geom=model.find('link/collision/geometry')
        if roll or yaw:
            raise ValueError('This lab assumes zero model roll and yaw')
        if geom.find('box') is not None:
            half=tuple(float(v)/2 for v in geom.findtext('box/size').split())
            shapes.append((x,y,z,pitch,half))
        elif geom.find('cylinder') is not None and not pitch:
            shapes.append((x,y,z,0,(float(geom.findtext('cylinder/radius')),
                                      float(geom.findtext('cylinder/length'))/2)))
        else:
            raise ValueError('Unsupported geometry')
    return shapes

def ray(world,origin,angle):
    dx,dy=cos(angle),sin(angle)
    distance=inf
    for x,y,z,pitch,dims in world:
        a,b,c=origin[0]-x,origin[1]-y,origin[2]-z
        if len(dims)==2:
            if abs(c)>dims[1]:
                continue
            dot=a*dx+b*dy
            det=dot*dot-a*a-b*b+dims[0]**2
            if det<0:
                continue
            near,far=-dot-sqrt(det),-dot+sqrt(det)
        else:
            cp,sp=cos(pitch),sin(pitch)
            near,far=-inf,inf
            for o,d,h in zip((cp*a-sp*c,b,sp*a+cp*c),(cp*dx,dy,sp*dx),dims):
                if abs(d)<1e-12:
                    if abs(o)>h:
                        far=-inf
                        break
                else:
                    t1,t2=(-h-o)/d,(h-o)/d
                    near,far=max(near,min(t1,t2)),min(far,max(t1,t2))
        if near<=far and far>=0:
            distance=min(distance,near if near>=0 else far)
    return distance if .15<=distance<=12 else inf

def sweep(world,x,y,yaw,n=720):
    origin=(x+.2*cos(yaw),y+.2*sin(yaw),.325)
    return [ray(world,origin,yaw-pi+i*2*pi/n) for i in range(n)]

def main():
    import rclpy
    from ament_index_python.packages import get_package_share_path
    from rclpy.node import Node
    from sensor_msgs.msg import LaserScan
    from geometry_msgs.msg import PoseStamped
    from math import atan2
    rclpy.init()
    node=Node('pigbear_synthetic_scan')
    world=scene(get_package_share_path('pigbear_lab')/'worlds/pigbear_inspection.sdf')
    pub=node.create_publisher(LaserScan,'/scan',10)
    last=None
    def publish(pose):
        nonlocal last
        stamp=pose.header.stamp
        t=stamp.sec+stamp.nanosec*1e-9
        if last is not None and 0<=t-last<.18:
            return
        last=t
        p,q=pose.pose.position,pose.pose.orientation
        yaw=atan2(2*(q.w*q.z+q.x*q.y),1-2*(q.y*q.y+q.z*q.z))
        msg=LaserScan()
        msg.header.stamp=stamp
        msg.header.frame_id='laser_link'
        msg.range_min=.15
        msg.range_max=12.0
        msg.angle_min=-pi
        msg.angle_increment=2*pi/720
        msg.angle_max=pi-msg.angle_increment
        msg.ranges=sweep(world,p.x,p.y,yaw)
        pub.publish(msg)
    node.create_subscription(PoseStamped,'/pigbear_telemetry_bridge/pose_estimate',publish,10)
    try:
        rclpy.spin(node)
    finally:
        node.destroy_node()
        if rclpy.ok():
            rclpy.shutdown()
