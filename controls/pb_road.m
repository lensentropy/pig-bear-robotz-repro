function z=pb_road(t,profile)
x=[1;1;-1;-1]*.18;
y=[1;-1;1;-1]*.16;
r=.5-.5*cos(pi*min(1,max(0,(t-.5)/3)));
z=x*tand(15)*r;
if profile==2
    z=-y*tand(12)*r;
elseif profile==3
    phase=min(1,max(0,(t-1-[0;0;.6;.6])/.5));
    z=.024*sin(pi*phase).^2;
elseif profile==4
    z=(x*tand(12)+y*tand(10))*r;
end
end
