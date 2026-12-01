"""Finite-hypothesis physical diagnosis with peer-local offers and owner consent.
Trusted in-process simulation, not a Byzantine or partition-safe consensus system.
"""
import argparse, itertools, json, random, math
from dataclasses import dataclass, asdict
import numpy as np
from bridge import Bridge, Condition

@dataclass(frozen=True)
class Offer:
    id:int
    owner:int
    scope:tuple
    likelihood:tuple

class Peer:
    def __init__(self,i,offer):
        self.id=i; self.known={offer.id:offer}; self.own=offer; self.lock=None
    def receive(self,offer): self.known[offer.id]=offer
    def reserve(self,proposal):
        if self.lock not in (None,proposal): return False
        self.lock=proposal; return True
    def release(self,proposal):
        if self.lock==proposal:self.lock=None

class Network:
    def __init__(self,seed,loss,cap,retries):
        self.rng=random.Random(seed);self.loss=loss;self.cap=cap;self.retries=retries;self.bytes=0;self.events=[]
    def send(self,src,dst,kind,payload):
        size=len(json.dumps([src,dst,kind,payload],separators=(',',':')).encode()); delivered=False
        for attempt in range(self.retries+1):
            if self.bytes+size>self.cap:break
            self.bytes+=size;ok=self.rng.random()>=self.loss;delivered|=ok
            self.events.append([src,dst,kind,attempt,ok])
            if ok:
                if self.bytes+12>self.cap:break
                self.bytes+=12
                if self.rng.random()>=self.loss:return True
        return delivered

def risk(p,labels):
    return 1-max(np.bincount(labels,weights=p,minlength=2))
def value(bundle,p,labels):
    if not bundle:return 0.
    l=np.array([a.likelihood for a in bundle]); total=0.
    for y in itertools.product((0,1),repeat=len(bundle)):
        w=p*np.prod(np.where(np.array(y)[:,None],l,1-l),axis=0)
        total+=w.sum()-max(np.bincount(labels,weights=w,minlength=2))
    return risk(p,labels)-total

def choose(offers,p,labels,budget,greedy=False):
    offers=list(offers)
    if greedy:return tuple(sorted(offers,key=lambda a:value([a],p,labels),reverse=True)[:budget])
    return max((b for k in range(1,min(budget,len(offers))+1) for b in itertools.combinations(offers,k)),key=lambda b:(round(value(b,p,labels),10),-len(b)),default=())

def physical(seed,n=4):
    bridge=Bridge(n); rng=np.random.default_rng(seed); hypotheses=[]
    for loc,hot,cal,drift in itertools.product(range(-1,n+1),(0,1),(0,1),(0,1)):
        d=[0.]*(n+1)
        if loc>=0:d[loc]=.25
        hypotheses.append((loc,Condition(tuple(d),20+20*hot,1+.2*cal,.00001*drift)))
    labels=np.array([loc>=0 for loc,c in hypotheses],int); p=np.ones(len(labels))/len(labels)
    specs=[(i%n,m) for i,m in enumerate(['acceleration','strain','frequency','temperature','displacement','vibration'])]
    offers=[]; thresholds=[]
    for i,(loc,m) in enumerate(specs):
        means=np.array([bridge.observe(c,loc,m,noise=0) for _,c in hypotheses]); threshold=float(np.median(means)); scale=max(float(np.median(abs(means)))*.04,1e-10)
        probs=tuple(float(.02+.96/(1+math.exp(-max(-60,min(60,(v-threshold)/scale))))) for v in means)
        offers.append(Offer(i,i,('damage','temperature','calibration','drift'),probs));thresholds.append((threshold,scale))
    truth=int(rng.integers(len(hypotheses))); outcomes={a.id:int(rng.random()<a.likelihood[truth]) for a in offers}
    return offers,p,labels,truth,outcomes

def run(seed,mode='peer',loss=0.,cap=100000,retries=2,budget=2,n=4):
    offers,p,labels,truth,outcomes=physical(seed,n); peers=[Peer(a.owner,a) for a in offers]; net=Network(seed+991,loss,cap,retries)
    if mode=='oracle':plan=choose(offers,p,labels,budget)
    else:
        if mode!='local':
            for a in peers:
                for b in peers:
                    if a.id!=b.id and net.send(a.id,b.id,'offer',asdict(a.own)):b.receive(a.own)
        proposals=[]
        for a in peers:
            bundle=choose(a.known.values(),p,labels,budget,mode=='greedy')
            if mode=='random':bundle=tuple(random.Random(seed+a.id).sample(list(a.known.values()),min(budget,len(a.known))))
            proposals.append((value(bundle,p,labels),a.id,bundle))
        # Explicit public budget scheduler sees scores and IDs, not private likelihoods.
        plan=()
        for _,i,bundle in sorted(proposals,key=lambda x:(-x[0],x[1])):
            token=(i,tuple(a.id for a in bundle)); locked=[]
            for a in bundle:
                owner=peers[a.owner]
                if not net.send(i,a.owner,'reserve',token) or not owner.reserve(token):break
                locked.append(owner)
                if not net.send(a.owner,i,'accept',token):break
            else:plan=bundle;break
            for owner in locked:owner.release(token)
    posterior=p.copy(); received=[]
    for a in plan:
        if mode=='oracle' or net.send(a.owner,-1,'result',[a.id,outcomes[a.id]]):
            l=np.array(a.likelihood);posterior*=l if outcomes[a.id] else 1-l;posterior/=posterior.sum();received.append(a.id)
    q=float(posterior@labels);decision=int(q>=.5) if abs(q-.5)>=.15 else None
    return dict(seed=seed,mode=mode,loss=loss,correct=int(decision==labels[truth]),abstain=int(decision is None),decision=decision,truth=int(labels[truth]),probability=q,bytes=net.bytes,actions=len(plan),received=received,regret=value(choose(offers,p,labels,budget),p,labels)-value(plan,p,labels),events=net.events)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--demo',action='store_true');ap.add_argument('--trials',type=int,default=20);ap.add_argument('--seed',type=int,default=50000);ap.add_argument('--output',default='integrated_results.json');a=ap.parse_args()
    if a.demo:print(json.dumps(run(a.seed),indent=2));return
    rows=[]
    for loss in (0,.05,.1,.15,.2,.3):
        for mode,retries in [('peer',2),('peer',0),('local',2),('greedy',2),('random',2),('oracle',0)]:
            for i in range(a.trials):
                r=run(a.seed+i,mode,loss,retries=retries,n=5 if i%2 else 4);r.pop('events');r['retries']=retries;rows.append(r)
        with open(a.output,'w') as f:json.dump(rows,f,indent=2)
if __name__=='__main__':main()
