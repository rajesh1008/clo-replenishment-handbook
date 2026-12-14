"""Generate the two worked loan paths and an empty learner form, in USD."""
from pathlib import Path
from review import interest,M
import csv
DUE='2026-06-12T12:00:00'
CURE='2026-06-17T12:00:00'
END='2026-09-15T09:00:00'
fields=['path','as_of_utc','status','coupon_received','ordinary_principal_received','principal_recovered','principal_claim_open','principal_extinguished_unpaid','total_received','shortfall_final']
def sheet(path,t):
    if path not in ('paid','delayed'): raise ValueError
    principal=10*M
    coupon=interest(principal,200,300,300,'2026-05-13','2026-06-12')//100
    if path=='paid' and t>='2026-06-12T09:58:00':
        return [path,t,'paid',coupon,principal,0,0,0,principal+coupon,0]
    if path=='delayed' and t>=END:
        rec=3500000
        return [path,t,'settled',0,0,rec,0,principal-rec,rec,principal+coupon-rec]
    status='default' if t>CURE else 'overdue' if t>DUE else 'pending'
    return [path,t,status,0,0,0,principal,0,0,'']
if __name__=='__main__':
    dates=['2026-06-12T09:55:00','2026-06-12T10:15:00',DUE,'2026-06-12T12:00:01',CURE,'2026-06-17T12:00:01',END]
    rows=[sheet(p,t) for p in ('paid','delayed') for t in dates]
    assert [r[2] for r in rows[7:]]==['pending','pending','pending','overdue','overdue','default','settled']
    assert rows[1][3:]==[50000,10000000,0,0,0,10050000,0]
    assert rows[-1][3:]==[0,0,3500000,0,6500000,3500000,6550000]
    for r in rows:
        assert sum(r[3:6])==r[-2] and sum(r[4:8])==10*M
    for blank in (True,False):
        name='blank.csv' if blank else 'completed.csv'
        with (Path(__file__).parent/name).open('w',newline='') as f:
            w=csv.writer(f)
            w.writerow(fields)
            w.writerows([r[:2]+['']*8 if blank else r for r in rows])
    print('14 cumulative snapshots reconciled, including both boundary seconds and final settlement.')
