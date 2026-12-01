"""Continuous structural measurements, quantized predictive integration for planning.
Trusted simulator; rotating investigator, not distributed consensus.
"""
import argparse,itertools,json,math,random
from functools import lru_cache
import numpy as np
from bridge import Bridge,Condition
from integrated import Network
REGIMES={'balanced':(.5,.25,.25,.25),'healthy':(.1,.1,.1,.1),'damage':(.8,.2,.2,.2),'sensor':(.2,.8,.5,.2),'simultaneous':(.8,.8,.5,.3),'temperature':(.5,.2,.2,.8),'drift':(.5,.2,.8,.2),'multiple':(.7,.3,.3,.3),'ambiguous':(.5,.5,.5,.5),'ood':(.5,.3,.3,.5)}
MODES=('prior','local','greedy','adaptive','random','full','dcic','oracle')
@lru_cache(maxsize=32)
def model(n,regime):
 b=Bridge(n); pd,pc,pr,pt=REGIMES[regime]; hs=[]; weights=[]; means=[]
 locations=[()]+[(i,) for i in range(n+1)]+list(itertools.combinations(range(n+1),2))
 multi=.65 if regime=='multiple' else .2
 for loc,cal,drift,hot in itertools.product(locations,(0,1),(0,1),(0,1)):
  w=(1-pd if not loc else pd*(1-multi)/(n+1) if len(loc)==1 else pd*multi/math.comb(n+1,2))
  for bit,q in [(cal,pc),(drift,pr),(hot,pt)]:w*=q if bit else 1-q
  d=tuple(.25 if i in loc else 0. for i in range(n+1)); c=Condition(d,20+20*hot)
  # Independent reference instrument, temperature probe, calibration and drift checks.
  raw=[b.observe(c,0,'frequency',noise=0),b.observe(c,0,'strain',noise=0),b.observe(c,n-1,'displacement',noise=0)]
  base=[b.observe(Condition((0.,)*(n+1)),0,'frequency',noise=0),b.observe(Condition((0.,)*(n+1)),0,'strain',noise=0),b.observe(Condition((0.,)*(n+1)),n-1,'displacement',noise=0)]
  r=np.array(raw)/np.array(base); means.append([r[0]*(1+.15*cal)+.08*drift,r[1]*(1+.15*cal)+.08*drift,r[2],hot,cal,drift]);hs.append((loc,cal,drift,hot));weights.append(w)
 p=np.array(weights);p/=p.sum();mu=np.array(means).T; sig=np.array([.035,.08,.08,.2,.2,.2])*(2.5 if regime=='ambiguous' else 1)
 labels=np.array([bool(h[0]) for h in hs],int); scopes=[('damage','temperature','calibration','drift'),('damage','temperature','calibration','drift'),('damage','temperature'),('temperature',),('calibration',),('drift',)]
 # Fixed bins from predictive mixture quantiles; continuous outcomes used for posterior.
 bins=[]
 for m,s in zip(mu,sig):
  edges=np.linspace(m.min()-2*s,m.max()+2*s,6)[1:-1];cdf=np.array([[.5*(1+math.erf((e-x)/s/math.sqrt(2))) for x in m] for e in edges]);bins.append(np.diff(np.vstack([np.zeros(len(m)),cdf,np.ones(len(m))]),axis=0))
 return hs,p,mu,sig,labels,scopes,np.array(bins)
def risk(p,l):
 q=p@l;return min(q,1-q,.2)
def entropy(p):return -float(np.sum(p*np.log2(np.maximum(p,1e-300))))
def value(ids,p,l,bins):
 w=p[None,:]
 for i in ids:w=(w[:,None,:]*bins[i][None,:,:]).reshape(-1,len(p))
 q=w@l;t=w.sum(axis=1);return float(risk(p,l)-np.minimum(np.minimum(q,t-q),.2*t).sum())
def choose(ids,p,l,bins,budget):
 return max((c for k in range(min(budget,len(ids))+1) for c in itertools.combinations(sorted(ids),k)),key=lambda c:(round(value(c,p,l,bins),12),-len(c)),default=())
def run(seed,regime,mode,loss=0,retries=2,cap=12000,budget=3,correlated=False):
 n=6 if regime=='ood' else 4;hs,p,mu,sig,l,scopes,bins=model(n,regime);rng=np.random.default_rng(seed);truth=rng.choice(len(p),p=p);y=mu[:,truth]+sig*rng.normal(size=6);root=seed%6;net=Network(seed+991,loss,cap,retries);known={root};front={'damage'};unavailable={int(rng.integers(6))} if correlated else set(); unavailable.discard(root)
 if mode=='oracle':known=set(range(6))-unavailable
 elif mode not in ('prior','local'):
  for i in range(6):
   if i==root or i in unavailable:continue
   if mode=='dcic' and not front.intersection(scopes[i]):continue
   if net.send(root,i,'query',sorted(front)) and net.send(i,root,'offer',[i,scopes[i],mu[i].round(8).tolist(),float(sig[i])]):known.add(i);front.update(scopes[i])
  if mode=='dcic':
   for i in set(range(6))-known-unavailable:
    if front.intersection(scopes[i]) and net.send(root,i,'query',sorted(front)) and net.send(i,root,'offer',[i,scopes[i],mu[i].round(8).tolist(),float(sig[i])]):known.add(i)
 initial=p.copy();plan=() if mode=='prior' else choose(known,p,l,bins,budget) if mode in ('oracle','full','dcic','local') else tuple(sorted(known,key=lambda i:value((i,),p,l,bins),reverse=True)[:budget]) if mode=='greedy' else tuple(random.Random(seed).sample(sorted(known),min(budget,len(known)))) if mode=='random' else ()
 done=[];received=[]
 for k in range(budget):
  if mode=='adaptive':
   rem=known-set(done)
   if not rem:break
   i=max(rem,key=lambda i:value((i,),p,l,bins))
  elif k<len(plan):i=plan[k]
  else:break
  if i!=root and mode!='oracle' and not net.send(root,i,'request',i):continue
  done.append(i)
  if i!=root and mode!='oracle' and not net.send(i,root,'result',[i,float(y[i])]):continue
  received.append(i);p=p*np.exp(-.5*((y[i]-mu[i])/sig[i])**2);p/=p.sum()
 q=float(p@l);decision=0 if q<.2 else 1 if q>.8 else None;actual=int(l[truth]);loc=hs[truth][0];pred=hs[int(np.argmax(p))][0]
 return dict(seed=seed,regime=regime,mode=mode,loss=loss,retries=retries,cap=cap,correlated=correlated,truth=actual,decision=decision,correct=int(decision==actual),abstain=int(decision is None),cost=.2 if decision is None else int(decision!=actual),q=q,brier=(q-actual)**2,localization=int(loc==pred),prior_risk=risk(initial,l),posterior_risk=risk(p,l),entropy_reduction=entropy(initial)-entropy(p),bytes=net.bytes,actions=len(done),received=received,known=sorted(known),planned_value=value(plan,initial,l,bins),oracle_value=value(choose(set(range(6))-unavailable,initial,l,bins,budget),initial,l,bins))
def main():
 a=argparse.ArgumentParser();a.add_argument('--trials',type=int,default=20);a.add_argument('--seed',type=int,default=81000);a.add_argument('--output',default='physical_results.jsonl');a.add_argument('--network',action='store_true');args=a.parse_args()
 with open(args.output,'w') as f:
  configs=[(r,m,0,2,12000,False) for r in REGIMES for m in MODES] if not args.network else [( 'balanced','dcic',loss,retry,12000,cor) for loss in (0,.05,.1,.15,.2,.3) for retry in (0,2) for cor in (False,True)]
  for r,m,loss,retry,cap,cor in configs:
   for i in range(args.trials):f.write(json.dumps(run(args.seed+i,r,m,loss,retry,cap,correlated=cor))+'\n')
   f.flush()
if __name__=='__main__':main()
