function trajectory=joint_trace
file=fullfile('..','ros2_ws','src','pigbear_lab','urdf','pigbear_lab.urdf');
robot=importrobot(file);
q=homeConfiguration(robot);
names={'fl','fr','rl','rr'};
car=readtable('combined_allocated.csv');
stroke=car{:,4:7};
xyz=zeros(height(car),12);
for i=1:4
    idx=find(strcmp({q.JointName},['suspension_' names{i} '_joint']));
    assert(isscalar(idx));
    for k=1:height(car)
        q(idx).JointPosition=(70-stroke(k,i))/1000;
        H=getTransform(robot,q,['wheel_' names{i}]);
        xyz(k,3*i-2:3*i)=H(1:3,4)';
    end
end
assert(max(abs(xyz(:,3:3:12)-.060-(70-stroke)/1000),[],'all')<1e-8);
trajectory=array2table([car.t_s xyz],'VariableNames',{'t_s','fl_x','fl_y','fl_z','fr_x','fr_y','fr_z','rl_x','rl_y','rl_z','rr_x','rr_y','rr_z'});
writetable(trajectory,'wheel_centres_m.csv');
end
