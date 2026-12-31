import csv
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_current_drawings_and_links():
    page = (ROOT / 'index.html').read_text(encoding='utf8')
    links = re.findall(r'(cad\+|pcb\+|)"([^"<>]+?\.(?:png|html|csv|step|slx|dxf|md|py|sdf|urdf|json|m))"', page)
    assert len(links) >= 40
    for prefix, name in links:
        if name == "/review/top.png":
            assert len(list((ROOT / "boards/rev-g/hardware").glob("*/review/top.png"))) == 6
            continue
        directory = {'cad+': 'mechanical/export', 'pcb+': 'boards/rev-g', '': ''}[prefix]
        assert (ROOT / directory / name).is_file(), name
    for file in (ROOT / 'docs').glob('*.md'):
        for url in re.findall(r'\]\(([^)]+)\)', file.read_text(encoding='utf8')):
            assert (file.parent / url).is_file(), url


def test_power_inputs_match_harness():
    with (ROOT / 'electrical/harness.csv').open(encoding='utf8') as stream:
        rows = list(csv.reader(stream))[1:]
    data = json.loads((ROOT / 'electrical/assumptions.json').read_text(encoding='utf8'))
    for key, board, connector in [('main_board','blue-main','J1'), ('power_5v','purple-bear-pi','J_IN')]:
        supply = data[key]['supply']
        assert {(b, c, pin, net) for wire,b,c,pin,net,_ in rows if wire == supply} == {
            (board, connector, '2', 'VIN_RAW'), (board, connector, '1', 'GND')
        }
