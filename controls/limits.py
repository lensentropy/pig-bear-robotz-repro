from pathlib import Path
import csv


def evaluate(row):
    margin=min(float(row['min_mm'])-20,120-float(row['max_mm']))
    peak=float(row['peak_deg'])
    return dict(profile=row['profile'],active=row['active'],
                peak_under_3deg=peak<3, travel_margin_mm=round(margin,4),
                at_stop=margin<=1e-6, tire_contact=float(row['min_load_N'])>0)

if __name__=='__main__':
    root=Path(__file__).resolve().parent/'python_results'
    with (root/'metrics.csv').open() as src:
        results=[evaluate(row) for row in csv.DictReader(src)]
    with (root/'limits.csv').open('w',newline='') as out:
        writer=csv.DictWriter(out,fieldnames=results[0].keys())
        writer.writeheader()
        writer.writerows(results)
