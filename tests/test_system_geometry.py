import csv
import json
import math
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET
import zipfile

ROOT=Path(__file__).resolve().parents[1]
LAB=ROOT/'ros2_ws/src/pigbear_lab'
sys.path.insert(0,str(LAB))
from pigbear_lab.joints import NAMES, DisplayJoints

def test_board_drills_match_exported_base():
    with (ROOT/'mechanical/export/drill.csv').open() as f:
        rows=list(csv.DictReader(f))
    for board,x0 in [('blue-main',0),('green-ctrl',-119),('purple-bear-pi',132)]:
        path=ROOT/'boards/rev-g/hardware'/board/'exports'
        with zipfile.ZipFile(next(path.glob('*GERBER.zip'))) as z:
            data=z.read('Drill_NPTH_Through.DRL').decode()
        tool=re.search(r'(T\d+)C3\.20040',data)[1]
        points=re.findall(r'X(-?[\d.]+)Y(-?[\d.]+)',data.split('\n'+tool+'\n')[1].split('\nT')[0])
        xoffset=13.97 if board=='blue-main' else 0
        expected={(round(x0+float(x)-xoffset,3),float(y)) for x,y in points}
        found={(round(float(r["x_mm"]),3),float(r["y_mm"])) for r in rows if r["part"]==board}
        assert len(expected)==4 and found==expected

def test_dimensions_and_feedback_direction():
    vehicle=json.loads((ROOT/'electrical/assumptions.json').read_text(encoding='utf8'))['vehicle']
    header=(ROOT/'firmware/include/control.h').read_text(encoding='utf8')
    for key,label in [('wheelbase_m','WHEELBASE_M'),('track_m','TRACK_WIDTH_M'),('wheel_radius_m','WHEEL_RADIUS_M')]:
        assert float(re.search(r'#define CTRL_'+label+r'\s+([.\d]+)f',header)[1])==vehicle[key]
    robot=ET.parse(LAB/'urdf/pigbear_lab.urdf')
    assert set(NAMES)=={e.get('name') for e in robot.findall('joint') if e.get('type')!='fixed'}
    j=DisplayJoints()
    j.set_heights([20,70,70,120])
    j.set_heights([0]*4)
    assert j.heights==[.05,0,0,-.05]
    for stamp in [0,.1,5]:
        j.rotate([60]*4,stamp)
    assert math.isclose(j.angles[0],.2*math.pi)

def test_laser_in_corridor_and_tank_normal():
    from pigbear_lab.scan import ray, scene, sweep
    world = scene(LAB/"worlds/pigbear_inspection.sdf")
    rays = sweep(world,-2,0,0)
    assert len(rays)==720
    assert math.isclose(rays[0], 2.15)
    assert math.isclose(rays[180],.9) and math.isclose(rays[540],.9)
    assert math.isclose(ray(world,(1,1.6,.325),0),1.35)
    assert ray(world,(5,3,.325),0)==math.inf

def test_harness_network_names():
    with (ROOT/"electrical/harness.csv").open(encoding="utf8") as f:
        rows=list(csv.reader(f))[1:]
    for _,board,connector,pin,net,*_ in rows:
        with (ROOT/"boards/rev-g/hardware"/board/"review/pinmap.csv").open(encoding="utf-8-sig") as f:
            matches=[r["Net"] for r in csv.DictReader(f) if r["Designator"]==connector and r["Pin"]==pin]
            assert matches==[net]

def test_slope_study_reports_infeasible_combined_case():
    from controls.limits import evaluate
    with (ROOT/"controls/python_results/metrics.csv").open() as f:
        cases={r["profile"]:evaluate(r) for r in csv.DictReader(f) if r["active"]=="1"}
    assert len(cases)==4
    assert cases["pitch15"]["peak_under_3deg"] and cases["pitch15"]["travel_margin_mm"]>0
    assert cases["combined"]["at_stop"] and not cases["combined"]["peak_under_3deg"]


def test_matlab_and_python_profiles():
    def load(name):
        with (ROOT/'controls'/name).open() as f:
            return {(row['profile'],row['active']):row for row in csv.DictReader(f)}
    m=load('metrics.csv')
    py=load('python_results/metrics.csv')
    assert len(m)==12 and m.keys()==py.keys()
    for key in m:
        for field in list(m[key])[2:]:
            assert abs(float(m[key][field])-float(py[key][field]))<1e-6
    assert float(m['combined','2']['peak_deg'])<3
    assert float(m['combined','2']['peak_deg'])<float(m['combined','1']['peak_deg'])

def test_wheel_positions():
    with (ROOT/'controls/wheel_centres_m.csv').open() as f, (ROOT/'controls/combined_allocated.csv').open() as g:
        samples=list(csv.DictReader(f))
        motion=list(csv.DictReader(g))
    assert len(samples)==len(motion)==401
    for centres,stroke in zip(samples,motion):
        for c in ('fl','fr','rl','rr'):
            assert math.isclose(float(centres[c+'_z']),.13-float(stroke[c+'_mm'])*.001,abs_tol=1e-8)

def test_tank_inspection():
    from sim.inspection import raster, GOALS, ROBOT_RADIUS_M
    from host.pigbear_host.navigation import pose_is_free
    grid=raster()
    with (ROOT/'sim/inspection/route.csv').open() as f:
        data=list(csv.DictReader(f))
    assert {int(float(r['stop'])) for r in data}==set(range(1,len(GOALS)+1))
    for r in data:
        assert pose_is_free(grid,float(r['x_m']),float(r['y_m']),ROBOT_RADIUS_M)
        assert float(r['xy_error_m'])<.1
    for i,goal in enumerate(GOALS,1):
        r=[row for row in data if int(float(row['stop']))==i][-1]
        assert math.dist(goal,(float(r['x_m']),float(r['y_m'])))<.14
