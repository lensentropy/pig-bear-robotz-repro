function [xn,trace,angles,stroke]=pb_plant(x,road,speed)
dt=.001;
H=[ones(4,1) [.18;.18;-.18;-.18] [.16;-.16;.16;-.16]];
q=x(1:7); v=x(8:14); s=x(15:18); u=x(19:22);
u=u+dt*(speed-u)/.025;
s=min(.05,max(-.05,s+dt*u));
u((s>=.05 & u>0) | (s<=-.05 & u<0))=0;
F=4000*(q(4:7)+s-H*q(1:3))+100*(v(4:7)-H*v(1:3));
pre=18*9.81/4;
N=max(0,pre+42000*(road-q(4:7))-35*v(4:7));
a=[(H'*F)./[14;.48;.32];N-pre-F];
v=v+dt*a; q=q+dt*v;
xn=[q;v;s;u];
angles=atan(q(2:3))*180/pi;
stroke=70+1000*s;
trace=[angles;stroke;a(1);min(N);1000*road;1000*speed];
end
