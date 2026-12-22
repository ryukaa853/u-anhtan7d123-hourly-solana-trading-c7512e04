import math,statistics
from research import *
def make_hybrid(init=.2,up=.7,down=-.7,expo_up=.95,expo_down=.05,a_fast=.85,a_slow=.3,thr=.025,H=6,first=6,Ls=(6,18),ebase=.7,eslope=.4,emin=.1,emax=.95,scorew=.4,invvol=.4):
 def strat(t,hist,w,cf):
  if t==0:return {s:init/7 for s in SYMS}
  if t<first or (t-first)%H:return None
  scores={s:sum(mom(hist[s],L) for L in Ls)/len(Ls) for s in SYMS};med=statistics.median(scores.values())
  cur=sum(w.values())
  if med>up:expo,a=expo_up,a_fast
  elif med<down:expo,a=expo_down,a_fast
  else:expo,a=max(emin,min(emax,ebase+eslope*med)),a_slow
  new_total=cur+a*(expo-cur)
  raw={s:(0.008/vol(hist[s]))**invvol*math.exp(scorew*max(-2,min(2,scores[s]-med))) for s in SYMS};tot=sum(raw.values())
  desired={s:raw[s]/tot for s in SYMS}
  comp={s:(w[s]/cur)+.35*(desired[s]-w[s]/cur) for s in SYMS} if cur>1e-6 else desired
  ct=sum(comp.values());out={}
  for s in SYMS:
   tgt=min(.24,new_total*comp[s]/ct)
   if t>=66 and tgt>w[s]:tgt=w[s]
   thr_eff=min(thr,abs(new_total-cur)/14+0.002) if (med>up or med<down) else thr
   if abs(tgt-w[s])<thr_eff:tgt=w[s]
   if tgt>.001:out[s]=tgt
  return out
 return strat
