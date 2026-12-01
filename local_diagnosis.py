"""Owner-dispatched physical benchmark; trusted process, rotating investigator."""
import json, itertools, random, time, math
import numpy as np
from transport import Transport
from physical_validation import model, risk, entropy

class Agent:
    def __init__(self,i,prior,labels,offer,execute):
        self.id=i; self.p=np.array(prior,copy=True); self.labels=np.array(labels,copy=True)
        self.own=json.loads(json.dumps(offer)); self.known={i:self.own}; self.execute=execute
        self.evidence={}; self.reservation=None; self.clock=0; self.send=None; self.executions={}; self.accepted=set()
    def receive(self,m):
        src,k,d=m['src'],m['kind'],m['payload']
        if k=='query':
            if not isinstance(d,list): return False
            if not d or set(d)&set(self.own['scope']): self.send(src,'offer',{k:v for k,v in self.own.items() if k!='bins'})
        elif k=='offer':
            if d['id']!=src or len(d['mu'])!=len(self.p) or d['sigma']<=0:return False
            m=np.array(d['mu']); sigma=d['sigma']; edges=np.linspace(m.min()-2*sigma,m.max()+2*sigma,6)[1:-1]; cdf=np.array([[.5*(1+math.erf((e-x)/sigma/math.sqrt(2))) for x in m] for e in edges]); d['bins']=np.diff(np.vstack([np.zeros(len(m)),cdf,np.ones(len(m))]),axis=0).tolist(); self.known[src]=d
        elif k=='reserve':
            token,expiry=d
            if expiry<=self.clock:return False
            if self.reservation and self.reservation[2]>self.clock and self.reservation[:2]!=(src,token):return False
            self.reservation=(src,token,expiry); self.send(src,'accept',token)
        elif k=='accept': self.accepted.add((src,d))
        elif k=='cancel':
            if self.reservation and self.reservation[:2]==(src,d):self.reservation=None
        elif k=='request':
            if not self.reservation or self.reservation[:2]!=(src,d) or self.reservation[2]<=self.clock:return False
            key=(src,d)
            if key not in self.executions:self.executions[key]=self.execute(src,d)
            self.send(src,'result',self.executions[key])
        elif k=='result':
            if src not in self.known or d['owner']!=src or (src,d['token']) not in self.accepted:return False
            self.update(src,d)
        else:return False
    def update(self,i,d):
        key=(i,d['token'])
        if key in self.evidence:return
        a=self.known[i]; z=(d['value']-np.array(a['mu']))/a['sigma']; w=np.log(np.maximum(self.p,1e-300))-.5*z*z; w-=w.max(); self.p=np.exp(w);self.p/=self.p.sum();self.evidence[key]=d
    def value(self,ids):
        w=self.p[None,:]
        for i in ids:w=(w[:,None,:]*np.array(self.known[i]['bins'])[None,:,:]).reshape(-1,len(self.p))
        q=w@self.labels;t=w.sum(axis=1);return float(risk(self.p,self.labels)-np.minimum(np.minimum(q,t-q),.2*t).sum())
    def plan(self,mode,budget,seed):
        ids=sorted(self.known)
        if mode=='random':return tuple(random.Random(seed).sample(ids,min(budget,len(ids))))
        if mode=='greedy':return tuple(sorted(ids,key=lambda i:self.value((i,)),reverse=True)[:budget])
        return max((c for k in range(min(budget,len(ids))+1) for c in itertools.combinations(ids,k)),key=lambda c:(round(self.value(c),12),-len(c)))
    def measure(self,i,token):
        if i==self.id:self.update(i,self.execute(self.id,token));return
        self.send(i,'reserve',[token,100])
        if (i,token) in self.accepted:self.send(i,'request',token)
        self.send(i,'cancel',token)

def run(seed,regime,mode,loss=0,retries=2,cap=12000,budget=3,correlated=False):
    start=time.perf_counter(); n=6 if regime=='ood' else 4; hs,p,mu,sig,l,scopes,bins=model(n,regime)
    rng=np.random.default_rng(seed); truth=rng.choice(len(p),p=p); y=mu[:,truth]+sig*rng.normal(size=6); root=seed%6
    unavailable={int(rng.integers(6))} if correlated else set(); unavailable.discard(root)
    net=Transport(seed+991,loss,cap,retries,unavailable); agents=[]; executions=[]
    def sensor(i):
        value=float(y[i])
        def execute(requester,token):
            record=dict(owner=i,requester=requester,token=token,value=value,sequence=len(executions));executions.append(record);return record.copy()
        return execute
    for i in range(6):
        a=Agent(i,p,l,dict(id=i,scope=list(scopes[i]),mu=mu[i].tolist(),sigma=float(sig[i]),bins=bins[i].tolist()),sensor(i));a.send=net.register(i,a.receive);agents.append(a)
    a=agents[root]; initial=a.p.copy()
    if mode not in ('prior','local'):
        for i in range(6):
            if i!=root:a.send(i,'query',sorted(set().union(*(set(x['scope']) for x in a.known.values()))) if mode=='dcic' else [])
    plan=() if mode=='prior' else a.plan(mode,budget,seed)
    for k in range(budget):
        if mode=='adaptive':
            remaining=set(a.known)-{i for i,t in a.evidence}
            if not remaining:break
            i=max(sorted(remaining),key=lambda i:a.value((i,)))
        elif k<len(plan):i=plan[k]
        else:break
        a.measure(i,k)
    q=float(a.p@l); decision=0 if q<.2 else 1 if q>.8 else None; actual=int(l[truth]); pred=hs[int(np.argmax(a.p))][0]
    return dict(seed=seed,regime=regime,mode=mode,loss=loss,correct=int(decision==actual),abstain=int(decision is None),cost=.2 if decision is None else int(decision!=actual),localization=int(pred==hs[truth][0]),bytes=net.bytes,actions=len(executions),received=len(a.evidence),retries=sum(e['packet']['attempt']>0 and e['packet']['kind']!='ack' for e in net.events),duplicates=net.duplicates,seconds=time.perf_counter()-start,trace=net.events,executions=executions)
