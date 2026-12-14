"""Standalone application of the commission oracle to two fixtures. Imports no operating functions."""
from fractions import Fraction as F
def pair(par,values,rest,debt):
    lowest=min(values)
    stacked=max(0,par-sum(par-value for value in values))
    return [(v,F(rest+v,debt),F(rest+v,debt)>=F(110,100)) for v in [lowest,stacked]]
def search(c,s,m,pot,unit):
    for x in range(0,min(pot,s)+1,unit):
        if s>x and F(c,s-x)<F(6,5):continue
        if m and F(c,s-x+m)<F(11,10):continue
        return x,pot-x,0
    x=min(pot,s)//unit*unit
    return x,0,pot-x
if __name__=='__main__':
    for inp in [(10,[6,7],93,90),(12,[8,5],84,80)]:print(pair(*inp))
