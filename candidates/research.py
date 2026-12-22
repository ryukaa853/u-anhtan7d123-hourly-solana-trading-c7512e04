import gzip,json,math,random,statistics,sys,itertools
KIT=sys.argv[1]
man=json.load(open(KIT+"/dataset/manifest.json")); SYMS=[];BARS={}
for s in man["symbols"]:
 rows=[json.loads(l) for l in gzip.open(KIT+"/dataset/"+s["file"],"rt")];SYMS.append(s["symbol"])
 BARS[s["symbol"]]=[{"o":int(r["o"])/10**s["price_scale"],"h":int(r["h"])/10**s["price_scale"],"l":int(r["l"])/10**s["price_scale"],"c":int(r["c"])/10**s["price_scale"],"od":1/sum(1/(int(d)/1e6) for d in r["o_depth"]),"cd":1/sum(1/(int(d)/1e6) for d in r["c_depth"])} for r in rows]
FEE,SLIP=.001,.0005
# NOTE hist passed as closes; also global OHLC accessible via closure? strat gets hist only (closes). highs approximated closes.
def run(bars,strat,start=0,length=None):
 n=length or (len(next(iter(bars.values())))-start);cash=10000.;qty={s:0. for s in SYMS};trades=fees=peak=maxdd=0;peak=10000;pending={}
 for t in range(n):
  eq=cash+sum(qty[s]*bars[s][start+t]["c"] for s in SYMS);peak=max(peak,eq);maxdd=max(maxdd,1-eq/peak)
  if t==n-1:break
  hist={s:[bars[s][start+i]["c"] for i in range(t+1)] for s in SYMS}
  w={s:qty[s]*bars[s][start+t]["c"]/eq for s in SYMS}
  target=strat(t,hist,w,cash/eq)
  orders=[(s,"buy",a) for s,a in pending.items()];pending={}
  if target is not None:
   for s in SYMS:
    cur,want=qty[s]*bars[s][start+t]["c"],target.get(s,0)*eq
    if want-cur<-1 and cur>0:orders.append((s,"sell",qty[s]*min(1,(cur-want)/cur)))
    elif want-cur>1:orders.append((s,"buy",want-cur))
  budget,proceeds=cash,0
  for s,side,amt in orders:
   bar=bars[s][start+t+1]
   if side=="sell" and amt>0:
    amt=min(amt,qty[s]);val=amt*bar["o"];gross=amt*bar["o"]*(1-SLIP)/(1+val/bar["od"]);proceeds+=gross*(1-FEE);fees+=gross*FEE;qty[s]-=amt;trades+=1
   elif side=="buy":
    notional=min(amt,budget)
    if notional<amt:pending[s]=pending.get(s,0)+(amt-notional)
    if notional<1:continue
    spend=notional*(1-FEE);fees+=notional-spend;qty[s]+=spend/(bar["o"]*(1+SLIP)*(1+spend/bar["od"]));budget-=notional;trades+=1
  cash=budget+proceeds
 for s in SYMS:
  if qty[s]>0:
   bar=bars[s][start+n-1];val=qty[s]*bar["c"];gross=qty[s]*bar["c"]*(1-SLIP)/(1+val/bar["cd"]);cash+=gross*(1-FEE);fees+=gross*FEE;trades+=1
 return {"pnl":cash-10000,"trades":trades,"fees":fees,"maxdd":maxdd}
def bh(t,h,w,cf):return {s:1/7 for s in SYMS} if t==0 else None
def ema(h,span):
 a=2/(span+1);e=h[0]
 for x in h[1:]:e=a*x+(1-a)*e
 return e
def vol(h,n=24):
 r=[math.log(h[i]/h[i-1]) for i in range(max(1,len(h)-n),len(h))]
 return statistics.pstdev(r) if len(r)>2 else .01
def mom(h,L):
 l=min(L,len(h)-1);return math.log(h[-1]/h[-1-l])/(vol(h)*math.sqrt(l)+1e-9) if l>=1 else 0

# Family A: per-symbol trend gate (EMA / momentum sign), equal or inv-vol sizing, hysteresis via stateful closure factory resets? strat called per run but closure persists across runs -> use t==0 reset
def make_gate(fast=4,slow=12,H=1,expo=.98,init=.3,thr=.01,alpha=1.,invvol=0.,gate='ema',hyst=0.,late=68,scorew=0.):
 on={s:False for s in SYMS}
 def strat(t,hist,w,cf):
  if t==0:
   for s in SYMS:on[s]=False
   return {s:init/7 for s in SYMS} if init>0 else None
  if t%H:return None
  scores={}
  for s in SYMS:
   h=hist[s]
   if gate=='ema':sig=(ema(h,fast)/ema(h,slow)-1)/(vol(h)+1e-9)
   elif gate=='mom':sig=mom(h,slow)
   elif gate=='price_ema':sig=(h[-1]/ema(h,slow)-1)/(vol(h)+1e-9)
   elif gate=='blend':sig=.5*mom(h,6)+.5*mom(h,18)
   scores[s]=sig
   if sig>hyst:on[s]=True
   elif sig<-hyst:on[s]=False
  picks=[s for s in SYMS if on[s]]
  if not picks:target={s:0 for s in SYMS}
  else:
   raw={s:(0.008/vol(hist[s]))**invvol*math.exp(scorew*max(-2,min(2,scores[s]))) for s in picks};tot=sum(raw.values())
   # expo is total if all on; scale by fraction? two modes encoded expo>1 => per-pick fixed expo-1 capped
   if expo>1:target={s:min(.24,(expo-1)) if s in picks else 0 for s in SYMS}
   else:target={s:min(.24,expo*raw[s]/tot) if s in picks else 0 for s in SYMS}
  out={}
  for s in SYMS:
   tgt=w[s]+alpha*(target.get(s,0)-w[s])
   if t>=late and tgt>w[s]:tgt=w[s]
   if abs(tgt-w[s])<thr:tgt=w[s]
   if tgt>.001:out[s]=tgt
  return out
 return strat

# Family B: regime exposure + tilt (prior family, varied)
def make_regime(Ls=(6,18),H=6,first=3,ebase=.8,eslope=.4,emin=.1,emax=.98,invvol=.3,scorew=.2,alpha=.7,thr=.015,init=.3,late=66,topk=7):
 def strat(t,hist,w,cf):
  if t==0:return {s:init/7 for s in SYMS}
  if t<first or (t-first)%H:return None
  scores={s:sum(mom(hist[s],L) for L in Ls)/len(Ls) for s in SYMS};med=statistics.median(scores.values())
  expo=max(emin,min(emax,ebase+eslope*med));picks=sorted(SYMS,key=lambda s:-scores[s])[:topk]
  raw={s:(0.008/vol(hist[s]))**invvol*math.exp(scorew*max(-2,min(2,scores[s]-med))) for s in picks};tot=sum(raw.values())
  out={}
  for s in SYMS:
   want=min(.24,expo*raw[s]/tot) if s in picks else 0;tgt=w[s]+alpha*(want-w[s])
   if t>=late and tgt>w[s]:tgt=w[s]
   if abs(tgt-w[s])<thr:tgt=w[s]
   if tgt>.001:out[s]=tgt
  return out
 return strat

# Family C: dip-buy mean reversion within trend: buy oversold (z of 6h return), exit on recovery/time -- target based
def make_dip(H=3,expo=.9,init=.2,zbuy=-1.,alpha=.8,thr=.02):
 def strat(t,hist,w,cf):
  if t==0:return {s:init/7 for s in SYMS}
  if t%H:return None
  sc={s:-mom(hist[s],6) for s in SYMS} # positive = dipped
  raw={s:math.exp(.5*max(-2,min(2,sc[s]))) for s in SYMS};tot=sum(raw.values());out={}
  for s in SYMS:
   want=min(.24,expo*raw[s]/tot);tgt=w[s]+alpha*(want-w[s])
   if abs(tgt-w[s])<thr:tgt=w[s]
   if tgt>.001:out[s]=tgt
  return out
 return strat

closes={s:[b["c"] for b in BARS[s]] for s in SYMS};rets={s:[math.log(closes[s][i]/closes[s][i-1]) for i in range(1,136)] for s in SYMS};means={s:statistics.mean(rets[s]) for s in SYMS};med_depth={s:statistics.median(b["od"] for b in BARS[s]) for s in SYMS}
def boot(npath=80,drift=0,seed=11,block=6):
 rng=random.Random(seed);paths=[]
 for _ in range(npath):
  idx=[]
  while len(idx)<72:
   st=rng.randrange(0,135-block);idx+=list(range(st,st+block))
  bars={}
  for s in SYMS:
   price=100.;arr=[]
   for i in idx[:72]:
    o=price;price*=math.exp(rets[s][i]-means[s]+drift);arr.append({"o":o,"c":price,"od":med_depth[s],"cd":med_depth[s]})
   bars[s]=arr
  paths.append(bars)
 return paths
import os
PATHS={d:boot(int(os.environ.get('NBOOT','40')),d,seed=int(os.environ.get('SEED','11')),block=int(os.environ.get('BLOCK','6'))) for d in (-.0008,0,.0008)} if os.environ.get('BOOT') else {};BHB={d:[run(p,bh,0,72)["pnl"] for p in ps] for d,ps in PATHS.items()}
BH72=[run(BARS,bh,s,72)["pnl"] for s in range(0,65,4)]
def evaluate(strat,label,bootit=None):
 bootit=bool(PATHS) if bootit is None else bootit
 full=run(BARS,strat,0,136);wins=[run(BARS,strat,s,72) for s in range(0,65,4)];exc=[a["pnl"]-b for a,b in zip(wins,BH72)]
 line=f"{label:38s} dev{full['pnl']:7.0f} tr{full['trades']:3d} dd{full['maxdd']*100:.1f} | 72 pnl{statistics.mean(w['pnl'] for w in wins):6.0f} exc{statistics.mean(exc):6.0f} win{100*sum(x>0 for x in exc)/len(exc):3.0f}% tr{statistics.mean(w['trades'] for w in wins):.0f}"
 if bootit:
  tot=0;parts=[]
  for d,ps in PATHS.items():
   pn=[run(p,strat,0,72)["pnl"] for p in ps];e=[a-b for a,b in zip(pn,BHB[d])];tot+=statistics.mean(e);parts.append(f"{d*100:+.2f}:p{statistics.mean(pn):.0f}/e{statistics.mean(e):.0f}/w{100*sum(x>0 for x in e)/len(e):.0f}%")
  line+=" | "+" ".join(parts)+f" avgExc{tot/3:.0f}"
 print(line);return line

if __name__=="__main__":
 evaluate(bh,"buy-and-hold")
 for fast,slow in [(3,8),(4,12),(6,18),(8,24),(3,12),(5,15)]:
  evaluate(make_gate(fast,slow),f"gate ema{fast}/{slow} H1")
 for H in [2,3,6]:evaluate(make_gate(4,12,H=H),f"gate ema4/12 H{H}")
 for gate in ['mom','price_ema','blend']:evaluate(make_gate(4,12,gate=gate),f"gate {gate}")
 for init in [0,.15,.5,.9]:evaluate(make_gate(4,12,init=init),f"gate ema init{init}")
 for expo in [1.14,1.2,1.24]:evaluate(make_gate(4,12,expo=expo),f"gate perpick{expo-1:.2f}")
 for hyst in [.1,.25]:evaluate(make_gate(4,12,hyst=hyst),f"gate hyst{hyst}")
 for alpha,thr in [(.6,.02),(.5,.015)]:evaluate(make_gate(4,12,alpha=alpha,thr=thr),f"gate alpha{alpha} thr{thr}")
 evaluate(make_gate(4,12,invvol=.5,scorew=.2),"gate invvol.5 scorew.2")
 for kw,label in [({},"regime base"),({"H":3,"first":3},"regime H3"),({"H":12,"first":6},"regime H12"),({"ebase":.65,"eslope":.5,"emin":.05},"regime aggressive"),({"ebase":.9,"eslope":.25,"emin":.35},"regime mild"),({"init":0},"regime init0"),({"init":.6},"regime init.6"),({"Ls":(12,24)},"regime L12/24"),({"Ls":(3,9)},"regime L3/9"),({"topk":5},"regime top5"),({"alpha":1,"thr":.03},"regime alpha1")]:
  evaluate(make_regime(**kw),label)
 evaluate(make_dip(),"dip tilt")
