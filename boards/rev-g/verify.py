import csv
import hashlib
import io
import json
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent

def table(file):
    return list(csv.DictReader(io.StringIO(file.read_bytes().decode('utf16')), delimiter='\t'))

def read_pcb(path):
    attrs, pads, footprints = {}, {}, {}
    active = False
    current = None
    for line in path.read_text(encoding='utf8').splitlines():
        if not line:
            continue
        head, data = line.rstrip('|').split('||', 1)
        meta = json.loads(head)
        kind = meta['type']
        if kind == 'DOCHEAD':
            doc = json.loads(data)
            active = doc['docType']=='PCB'
            current = doc['uuid'] if doc['docType']=='FOOTPRINT' else None
        elif current and kind=='PAD' and data:
            pad=json.loads(data)
            footprints.setdefault(current,[]).append(str(pad['num']))
        elif active and kind=='ATTR' and data:
            attr = json.loads(data)
            attrs.setdefault(attr.get('parentId'),{})[attr['key']] = attr['value']
        elif active and kind=='PAD_NET' and data:
            _, key, num, _ = json.loads(meta['id'])
            pads[key,str(num)] = json.loads(data)['padNet'] or '<NC>'
    result = {}
    for key, attr in attrs.items():
        if not attr.get('Designator'):
            continue
        for num in footprints[attr['Footprint']]:
            result[attr['Designator'],num]=pads.get((key,num),'<NC>')
    return result

def verify():
    hashes=ROOT/'SHA256SUMS.txt'
    expected={r[66:]:r[:64] for r in hashes.read_text(encoding='utf8').splitlines()}
    for file, digest in expected.items():
        assert hashlib.sha256((ROOT/file).read_bytes()).hexdigest()==digest,file
    maps={}
    count=0
    for folder in sorted((ROOT/'hardware').iterdir()):
        review, fab = folder/'review', folder/'exports'
        stats=json.loads((review/'checks.json').read_text(encoding='utf8'))
        board=read_pcb(next(folder.rglob('PCB1.epcb2')))
        with (review/'pinmap.csv').open(encoding='utf8',newline='')as f:
            rows=list(csv.DictReader(f))
        pins={(r['Designator'],r['Pin']):r['Net'] for r in rows}
        assert board==pins and len(pins)==stats['pads']==len(rows),folder
        maps[folder.name]=pins
        bom=table(next(fab.glob('*_BOM.csv')))
        pnp=table(next(fab.glob('*_PNP.csv')))
        parts={k:r for r in bom for k in r['Designator'].split(',')}
        assert {k:r['Footprint'] for k,r in parts.items()}=={r['Designator']:r['Footprint'] for r in pnp}
        assert set(parts)=={k for k,p in pins}
        assert all(parts[r['Designator']]['Manufacturer Part']==r['Part'] for r in rows)
        assert len(parts)==stats['components']==len(pnp)==sum(int(r['Quantity'])for r in bom)
        count+=len(parts)
        test=stats['reopened']
        assert test['drc']['state']=='passed' and test['drc']['totalCount']==test['drc']['failedItems']==test['rat']['total']==0
        with zipfile.ZipFile(next(fab.glob('*_GERBER.zip'))) as z:
            assert z.testzip() is None
            for ext in ('GKO','GTL','GBL','GTS','GBS','GTO','DRL','GTP'):
                assert any(n.endswith('.'+ext) and z.getinfo(n).file_size>100 for n in z.namelist()),(folder,ext)
    with (ROOT/'wiring.csv').open(encoding='utf8',newline='')as f:
        for row in list(csv.reader(f))[1:]:
            for i in [1,5]:
                if row[i+1]:
                    assert maps[row[i]][row[i+1],row[i+2]]==row[i+3]!='<NC>',row
    assert len(maps)==6
    return count,sum(map(len,maps.values()))

if __name__=='__main__':
    print(verify())
