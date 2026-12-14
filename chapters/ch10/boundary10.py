"""Independent lists of acceptable UTC minute offsets from midnight on 11 December."""
from datetime import datetime,timedelta
from period import judge,packet
def census():
    rows=packet()
    correct=[set(range(940,961)),set(range(940,961)),set()]
    for i,days in enumerate([(3,5),(3,5,6)]):
        for d in days:correct[i].update(range(1440*d+540,1440*d+961))
    correct[1].update(range(7*1440+540,7*1440+721))
    correct[2].update(range(3*1440+577,3*1440+961))
    correct[2].update(range(5*1440+540,5*1440+841))
    actual=[set(),set(),set()]
    wrong=set(range(940,961))
    for day in (3,4):wrong.update(range(day*1440+540,day*1440+961))
    for i in range(11*1440):
        t=int((datetime(2026,12,11)+timedelta(minutes=i)).strftime('%d%H%M'))
        for j,r in enumerate([dict(rows['P40'],due=t),dict(rows['Other'],due=t),dict(rows['R44'],trade=t,due=171600)]):
            if judge(r)[1]=='pass':actual[j].add(i)
    assert actual==correct
    return [len(x) for x in actual],len(wrong-correct[0]),len(correct[0]-wrong)
if __name__=='__main__':print(census())
