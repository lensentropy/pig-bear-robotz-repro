"""Rev E offline verification. Python 3.10+ and the standard library."""
import csv, io, json, subprocess, sys, tempfile, zipfile
from pathlib import Path
from hashlib import sha256

ROOT = Path(__file__).resolve().parent
V = ROOT / "verification"
def check(ok, message):
    if not ok:
        raise ValueError(message)

def read_rows(p):
    with p.open("r",encoding="utf-16",newline="") as f:
        return list(csv.DictReader(f,delimiter="\t"))

def main():
    entries = (ROOT / "SHA256SUMS.txt").read_text(encoding="utf-8").splitlines()
    for line in entries:
        digest, name = line.split("  ",1)
        file = (ROOT / name).resolve()
        check(file.is_relative_to(ROOT) and file.is_file() and sha256(file.read_bytes()).hexdigest()==digest, "Changed / missing: " + name)
    print("SHA-256 OK:",len(entries),"files",flush=True)
    boards = [("b","blue-main","PIGBEAR_MAIN"),("g","green-ctrl","GREEN_CTRL"),("p","purple-bear-pi","BEAR_PI")]
    with tempfile.TemporaryDirectory(prefix="PigBear_check_") as tmp:
        temp = Path(tmp).resolve()
        with zipfile.ZipFile(V/"RevD-reference.zip") as archive:
            for m in archive.infolist():
                dest = (temp/m.filename).resolve()
                check(dest.is_relative_to(temp) and dest.suffix in {".epcb2",".esch2",".sch"},"Unexpected reference file")
                dest.parent.mkdir(exist_ok=True,parents=True)
                dest.write_bytes(archive.read(m))
        for letter,folder,name in boards:
            path=ROOT/"hardware"/folder
            exp=path/"exports"
            proof=json.loads((V/(name+"-checks.json")).read_text(encoding="utf-8"))
            saved=proof["reopened"]
            check(saved["drc"]["state"]=="passed" and saved["drc"]["failedItems"]==saved["drc"]["totalCount"]==saved["rat"]["total"]==0,"Saved checks failed")
            bom=read_rows(exp/(name+"_BOM.csv"))
            pnp=read_rows(exp/(name+"_PNP.csv"))
            refs={r:a["Footprint"] for a in bom for r in a["Designator"].split(",")}
            check(refs=={a["Designator"]:a["Footprint"] for a in pnp},"Footprint mismatch")
            check(len(refs)==len(pnp)==sum(int(a["Quantity"]) for a in bom)==proof["assembly_count"],"Quantity mismatch")
            with (path/"review"/"pinmap.csv").open("r",encoding="utf-8-sig",newline="") as f:
                pins=list(csv.DictReader(f))
            check(len(pins)==proof["pads"] and set(refs)=={a["Designator"] for a in pins},"Pin map mismatch")
            with zipfile.ZipFile(exp/(name+"_GERBER.zip")) as z:
                check(not z.testzip() and sorted(z.namelist())==sorted(proof["gerber_members"]),"Gerber archive mismatch")
            (temp/(letter+".sch")).write_bytes((V/(name+"-netlist.json")).read_bytes())
            print(name,"OK:",len(refs),"parts,",len(pins),"pads",flush=True)
        subprocess.run([sys.executable,"-B","-X","utf8",str(V/"dscheck.py"),"--repo",str(temp),"--design",str(ROOT),"--baseline-dir",str(temp),"--require-final"],check=True,cwd=ROOT)
    print("PASS. File and connectivity checks only. Native EDA results are saved snapshots. Engineering review only.")

if __name__=="__main__":
    main()

