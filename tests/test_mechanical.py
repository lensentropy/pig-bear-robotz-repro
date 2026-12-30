import csv
from pathlib import Path

EXPORT=Path(__file__).resolve().parents[1]/'mechanical'/'export'

def rows(name):
    with (EXPORT/name).open() as f:
        return list(csv.DictReader(f))

def test_corner_interfaces():
    parts={r['part']:r for r in rows('parts.csv')}
    for corner in ('FL','FR','RL','RR'):
        def size(name):
            part=parts[corner+'_'+name]
            return tuple(float(part[d+'_mm']) for d in ('length','width','height'))
        assert size('tire')==(120,40,120)
        assert size('axle')==(12,54,12)
        for i in (0,1):
            assert size('guide_'+str(i))==(12,12,222)
            assert size('coil_'+str(i))==(22.05,22.05,103)
        for i in range(6):
            assert size('motor_bolt_'+str(i))==size('motor_bolt_0')
            assert size('cover_bolt_'+str(i))==size('cover_bolt_0')

def test_base_and_deck():
    holes=rows('drill.csv')
    assert len({(row['x_mm'],row['y_mm']) for row in holes})==len(holes)
    for label,X,Y in [('tower',[-220,-180,-140,140,180,220],76),('pad',[-115,50],79)]:
        coords={(float(r['x_mm']),float(r['y_mm']),float(r['diameter_mm'])) for r in holes if r['part']==label}
        assert coords=={(x,y,5.5) for x in X for y in (-Y,Y)}
    parts={r['part']:r for r in rows('parts.csv')}
    for index in range(4):
        for name in ('arm','saddle','pivot','lock','liner','stud_0','stud_1'):
            assert f'dock{index}_{name}' in parts
    assert float(parts['landing_pad']['height_mm'])==6
