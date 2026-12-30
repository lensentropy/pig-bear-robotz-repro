function [memory,speed]=pb_controller(x,prev,t,active,gains)
A=[.18 .16;.18 -.16;-.18 .16;-.18 -.16];
I=prev(1:2);
J=prev(3:6);
speed=prev(7:10);
if active==0
    memory=zeros(10,1);
    speed=zeros(4,1);
    return
end
if mod(round(1000*t),5)==0
    e=-x(2:3);
    trial=I+.005*e;
    attitude=gains(1)*e+gains(2)*trial-gains(3)*x(9:10);
    target=A*attitude;
    scale=max(1,max(abs(target))/.05);
    if active==2 && scale>1
        d=abs(attitude);
        excess=(.18*d(1)+.16*d(2)-.05)/.34;
        goal=sign(attitude).*min([.05/.18;.05/.16],max(0,d-excess));
        I=trial+.005*(goal-attitude);
        target=A*goal;
        scale=1;
    elseif scale==1
        I=trial;
    end
    I=I+.005*(1/scale-1)*attitude;
    err=target/scale-x(15:18);
    raw=gains(4)*err+gains(5)*J-gains(6)*x(19:22);
    speed=min(.08,max(-.08,raw));
    stop=(x(15:18)>=.05 & speed>0) | (x(15:18)<=-.05 & speed<0);
    speed(stop)=0;
    J=J+.005*(err+(speed-raw)/2);
    J(stop)=0;
end
memory=[I;J;speed];
end
