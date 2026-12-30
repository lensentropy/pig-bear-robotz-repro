function run_study
t=(0:.001:8)'; labels={'pitch15','roll12','ridge24','combined'};
figure('Visible','off','Color','w','Position',[20 20 1260 780]);
layout=tiledlayout(2,2,'TileSpacing','compact','Padding','compact');
results=cell(12,8);
for j=1:4
    nexttile; hold on
    for active=0:2
        x=zeros(32,1); trace=zeros(numel(t),16);
        for k=1:numel(t)
            [x,y]=pb_step(x,t(k),active,j);
            trace(k,:)=y';
        end
        assert(all(isfinite(trace),'all') && all(abs(trace(:,3:6)-70)<=50.00001,'all'));
        tilt=max(abs(trace(:,1:2)),[],2);
        results(3*j-2+active,:)={labels{j},active,max(tilt),max(tilt(t>=7)), ...
            sqrt(mean(trace(:,7).^2)),min(trace(:,8)),min(trace(:,3:6),[],'all'),max(trace(:,3:6),[],'all')};
        if active==2 || (active==1 && j==1)
            T=array2table([t trace],'VariableNames',{'t_s','pitch_deg','roll_deg','fl_mm','fr_mm','rl_mm','rr_mm','az_mps2','min_load_N','zfL_mm','zfR_mm','zrL_mm','zrR_mm','cmdFL_mmps','cmdFR_mmps','cmdRL_mmps','cmdRR_mmps'});
            file='pitch15.csv';
            if active==2, file=[labels{j} '_allocated.csv'];end
            writetable(T(1:20:end,:),file);
        end
        colors=[.78 .36 .13;.17 .29 .53;.02 .54 .45];
        styles={'-','-','--'};
        plot(t,tilt,'Color',colors(active+1,:),'LineWidth',1.8,'LineStyle',styles{active+1});
    end
    grid on; box off; xlabel('Time (s)'); ylabel('Max axis tilt (deg)');
    captions={'Longitudinal ramp, 15 deg','Cross slope, 12 deg','Rounded ridge, 24 mm','Combined grades, 12 and 10 deg'};
    title(captions{j}); legend('Fixed','Cascade PID','PID + constrained allocation','Location','best');
end
title(layout,'PIG-BEAR   /   Vertical dynamics   /   Numerical study, 18 kg');
exportgraphics(gcf,'response.png','Resolution',145); close(gcf);
R=cell2table(results,'VariableNames',{'profile','active','peak_deg','last_second_deg','rms_az_mps2','min_load_N','min_mm','max_mm'});
writetable(R,'metrics.csv');
end
