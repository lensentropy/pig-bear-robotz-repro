function T=sweep_loop
mdl='PB_Suspension';
load_system(mdl);
cleaner=onCleanup(@() close_system(mdl,0));
labels=["pitch15","roll12","ridge24","combined"];
rows=cell(12,8);
for j=1:4
    for active=0:2
        in=Simulink.SimulationInput(mdl);
        in=in.setBlockParameter([mdl '/Profile'],'Value',num2str(j));
        in=in.setBlockParameter([mdl '/Mode'],'Value',num2str(active));
        out=sim(in);
        y=squeeze(out.trace.Data);
        if size(y,1)==16,y=y';end
        t=out.trace.Time;
        assert(isequal(size(y),[8001 16]) && all(isfinite(y),'all'));
        tilt=max(abs(y(:,1:2)),[],2);
        rows(3*j-2+active,:)={char(labels(j)),active,max(tilt),max(tilt(t>=7)),...
            sqrt(mean(y(:,7).^2)),min(y(:,8)),min(y(:,3:6),[],'all'),max(y(:,3:6),[],'all')};
    end
end
T=cell2table(rows,'VariableNames',{'profile','active','peak_deg','last_second_deg','rms_az_mps2','min_load_N','min_mm','max_mm'});
ref=readtable(fullfile(fileparts(mfilename('fullpath')),'metrics.csv'));
assert(max(abs(T{:,2:end}-ref{:,2:end}),[],'all')<1e-6);
end
