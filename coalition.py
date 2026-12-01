"""Peer-local interface discovery. Simulator routes messages; no global planner."""
from dataclasses import dataclass, field, asdict
from itertools import combinations
import random, json, time, argparse
import numpy as np
from fastsearch import Search
from engine import Experiment, states, likelihood, value, choose, generate, Environment

@dataclass
class Peer:
    id: int
    own: dict
    known: dict = field(default_factory=dict)
    def __post_init__(self): self.known.update(self.own)
    def relevant(self):
        scope={0}; selected={}
        while True:
            new={k:a for k,a in self.known.items() if scope.intersection(a.scope)}
            if new.keys()==selected.keys(): return new
            selected=new
            for a in new.values(): scope.update(a.scope)
    def propose(self,p,s,budget,search):
        return search.choose(list(self.relevant().values()),budget)

class Bus:
    def __init__(self,cap,loss,seed): self.cap=cap; self.loss=loss; self.rng=random.Random(seed); self.bytes=0; self.events=[]
    def send(self,i,j,kind,payload):
        msg=[i,j,kind,payload]; size=len(json.dumps(msg,separators=(',',':')).encode())
        if self.bytes+size>self.cap:return False
        self.bytes+=size; ok=self.rng.random()>=self.loss; self.events.append([msg,ok]); return ok

def run(seed,order=3,budget=3,cap=12000,loss=0,mode='peer',noise=.05,complement=True):
    start=time.perf_counter(); truth,actions=generate(seed,order=order,noise=noise,complement=complement)
    # Randomize ownership and identifiers, preserving experiment semantics.
    rng=random.Random(seed+33); owners=list(range(12));rng.shuffle(owners); ids=list(range(len(actions)));rng.shuffle(ids)
    actions=[Experiment(ids[i],owners[a.owner],a.scope,a.noise,a.modality) for i,a in enumerate(actions)]
    peers=[Peer(i,{a.id:a for a in actions if a.owner==i}) for i in range(12)]
    bus=Bus(cap,loss,seed); s=states(8); p=np.ones(len(s))/len(s); search=Search(); oracle=search.choose(actions,budget)
    if mode=='oracle': plan=oracle
    else:
        # Synchronous rounds, each peer advertises only its own interfaces in response to a received scope.
        for _ in range(budget if mode=='peer' else 1):
            changed=False
            for peer in peers:
                if mode=='peer' and not peer.relevant():continue
                scope={0}; [scope.update(a.scope) for a in peer.relevant().values()]
                for other in peers:
                    if peer.id==other.id:continue
                    if not bus.send(peer.id,other.id,'query',sorted(scope) if mode=='peer' else []):continue
                    offers=[a for a in other.own.values() if a.id not in peer.known and (mode!='peer' or scope.intersection(a.scope))]
                    if offers and bus.send(other.id,peer.id,'offer',[asdict(a) for a in offers]):
                        peer.known.update({a.id:a for a in offers});changed=True
            if not changed:break
        # All peers independently propose; a public reservation token serializes sensing budget.
        # Token holder sees only proposal score and IDs, not models. This is arbitration, not full consensus.
        proposals=[]
        for peer in peers:
            bundle=peer.propose(p,s,budget,Search()) if mode=='peer' else Search().choose(list(peer.known.values()),budget)
            if mode=='greedy':bundle=tuple(sorted(peer.known.values(),key=lambda a:value([a],p,s),reverse=True)[:budget])
            if bundle:proposals.append((value(bundle,p,s),-len(bundle),-peer.id,peer,bundle))
        plan=()
        for score,_,__,peer,bundle in sorted(proposals,key=lambda x:x[:3],reverse=True):
            if not bus.send(peer.id,-1,'proposal',[score,[a.id for a in bundle]]):continue
            if all(a.owner==peer.id or bus.send(peer.id,a.owner,'reserve',a.id) and bus.send(a.owner,peer.id,'ack',a.id) for a in bundle):plan=bundle;break
    env=Environment(truth,actions,seed); posterior=p.copy(); received=[]
    for a in plan:
        y=env.execute(a.owner,a.id)
        if mode=='oracle' or bus.send(a.owner,-1,'result',[a.id,y]):
            l=likelihood(a,s);posterior*=l if y else 1-l;posterior/=posterior.sum();received.append(a.id)
    q=float(posterior@s[:,0]); v=value(plan,p,s); optimum=value(oracle,p,s)
    return dict(correct=int((q>=.5)==truth[0]),regret=float(optimum-v),value=float(v),optimal=int(abs(optimum-v)<1e-9),actions=len(plan),bytes=bus.bytes,seconds=time.perf_counter()-start,selected=[a.id for a in plan],received=received,events=bus.events)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--trials',type=int,default=10);ap.add_argument('--seed',type=int,default=9000);ap.add_argument('--demo',action='store_true');a=ap.parse_args()
    if a.demo:print(json.dumps(run(a.seed),indent=2));return
    out=[]
    for label,kw in [('pair',dict(order=2,budget=2)),('triple',{}),('four',dict(order=4,budget=4)),('loss',dict(loss=.15)),('tight',dict(cap=1800)),('control',dict(complement=False))]:
        for mode in ['peer','full','greedy','oracle']:
            rows=[run(a.seed+i,mode=mode,**kw) for i in range(a.trials)]
            out.append(dict(condition=label,mode=mode,n=a.trials,**{k:float(np.mean([r[k] for r in rows])) for k in ['correct','regret','optimal','actions','bytes','seconds']}))
    print(json.dumps(out,indent=2))
if __name__=='__main__':main()
