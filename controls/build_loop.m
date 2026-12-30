function build_loop
mdl='PB_Suspension';
load_system('simulink');
if bdIsLoaded(mdl),close_system(mdl,0);end
if isfile([mdl '.slx'])
    load_system(mdl);
    Simulink.BlockDiagram.deleteContents(mdl);
else
    new_system(mdl);
end
set_param(mdl,'Solver','FixedStepDiscrete','FixedStep','0.001','StopTime','8','ReturnWorkspaceOutputs','on','ZoomFactor','FitSystem');
b=@(src,id,pos) add_block(['simulink/' src],[mdl '/' id],'Position',pos);
c=@(id,val,pos) set_param(b('Sources/Constant',id,pos),'Value',val);
w=@(from,to) add_line(mdl,from,to,'autorouting','on');
b('Sources/Digital Clock','Time',[50 122 110 158]);
set_param([mdl '/Time'],'SampleTime','0.001');
c('Profile','1',[50 42 110 78]);
c('Mode','2',[50 322 110 358]);
c('PID gains','[1.1;5.5;.06;16;8;.15]',[34 390 183 430]);
set_param(b('Discrete/Unit Delay','Body state',[492 20 555 63]),'Orientation','left','InitialCondition','zeros(22,1)','SampleTime','0.001');
set_param(b('Discrete/Unit Delay','PID memory',[295 479 365 522]),'Orientation','left','InitialCondition','zeros(10,1)','SampleTime','0.001');
block(mdl,'Road input','pb_road.m',[248 91 414 169],'lightBlue');
block(mdl,'Cascade PID','pb_controller.m',[255 212 425 412],'orange');
block(mdl,'Vehicle dynamics','pb_plant.m',[614 114 806 336],'lightBlue');
set_param(b('Sinks/To Workspace','Signals',[899 174 1025 206]),'VariableName','trace','SaveFormat','Timeseries');
b('Sinks/Scope','Pitch and roll (deg)',[939 231 982 267]);
b('Sinks/Scope','Cylinder travel (mm)',[939 303 982 339]);
w('Time/1','Road input/1');w('Profile/1','Road input/2');
w('Time/1','Cascade PID/3');w('Mode/1','Cascade PID/4');w('PID gains/1','Cascade PID/5');
w('PID memory/1','Cascade PID/2');w('Cascade PID/1','PID memory/1');
w('Vehicle dynamics/1','Body state/1');
w('Body state/1','Vehicle dynamics/1');w('Body state/1','Cascade PID/1');
w('Cascade PID/2','Vehicle dynamics/3');w('Road input/1','Vehicle dynamics/2');
w('Vehicle dynamics/2','Signals/1');
w('Vehicle dynamics/3','Pitch and roll (deg)/1');
w('Vehicle dynamics/4','Cylinder travel (mm)/1');
set_param(mdl,'ModelVersionFormat','1.0','ModifiedByFormat','PIG-BEAR');
save_system(mdl);
close_system(mdl,0);
end

function block(mdl,id,file,pos,color)
path=[mdl '/' id];
add_block('simulink/User-Defined Functions/MATLAB Function',path,'Position',pos,'BackgroundColor',color);
root=sfroot;
chart=root.find('-isa','Stateflow.EMChart','Path',path);
chart.Script=fileread(file);
end
