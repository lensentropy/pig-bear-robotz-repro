import csv
import importlib.util
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
BOARDS=ROOT/'boards'/'rev-g'

def test_production_bundle():
    spec=importlib.util.spec_from_file_location('rev_g',BOARDS/'verify.py')
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.verify()==(248,826)

def test_io_paths():
    def pins(board,ref):
        with (BOARDS/'hardware'/board/'review'/'pinmap.csv').open(encoding='utf8')as f:
            return {int(r['Pin']):r['Net'] for r in csv.DictReader(f) if r['Designator']==ref}
    esp=pins('blue-main','U_ESP32')
    assert (esp[31],esp[32],esp[33])==('UART1_TX','<NC>','<NC>')
    adc=pins('amber-height','U1')
    assert [adc[i]for i in range(1,11)]==['GND','<NC>','GND','A0','A1','A2','A3','3V3','SDA','SCL']
    for i,s in enumerate(['FL','FR','RL','RR']):
        assert pins('amber-height',f'J{i+2}')[2]==s
        assert pins('amber-height',f'R{i+1}')=={1:s,2:f'A{i}'}
        assert pins('motion-interface',f'R{i+1}')=={1:'IN_'+s,2:'PWM_'+s}
        assert pins('wine-bus',f'J{i+2}')=={1:'CANH',2:'CANL',3:'GND'}
    for i in range(1,4):
        assert pins('wine-bus',f'F{i}')=={1:'5V_B',2:f'AUX{i}'}
    assert pins('motion-interface','J9')=={1:'3V3',2:'GND',3:'ESTOP_N',4:'READY_N'}

def test_roof_installation():
    with (ROOT/'mechanical'/'export'/'roof_drill.csv').open()as f:
        holes=list(csv.DictReader(f))
    assert len(holes)==12
    for name,x,dx,dy in [('wine-bus',-154,33.401,18.161),('motion-interface',-64,33.401,18.161),('amber-height',18,23.241,15.621)]:
        actual={(float(r['x_mm']),float(r['y_mm']))for r in holes if r['board']==name}
        assert actual=={(round(x+a,4),b)for a in (dx,-dx)for b in (dy,-dy)}
