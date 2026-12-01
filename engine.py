"""Discrete diagnostic experiment allocation; no physical safety claims."""
from dataclasses import dataclass, asdict
from itertools import combinations, product
import json, random, argparse
import numpy as np

@dataclass(frozen=True)
class Experiment:
    id: int
    owner: int
    scope: tuple[int, ...]
    noise: float
    modality: str

class Agent:
    def __init__(self, index, actions):
        self.index=index; self.actions={a.id:a for a in actions}; self.memory={}; self.observations={}
    def offer(self, scope):
        return [a for a in self.actions.values() if set(a.scope)&set(scope)]

class Environment:
    def __init__(self, truth, actions, seed):
        self.__truth=truth; self.actions={a.id:a for a in actions}; self.seed=seed
    def execute(self, owner, action):
        a=self.actions[action]; assert a.owner==owner
        rng=random.Random(self.seed*100003+action)
        return int(sum(self.__truth[i] for i in a.scope)%2) ^ int(rng.random()<a.noise)

def states(n): return np.array(list(product((0,1),repeat=n)),dtype=int)

def likelihood(a,s):
    return np.where(s[:,a.scope].sum(axis=1)%2==1,1-a.noise,a.noise)

def risk(p,s):
    q=p@s[:,0]; return min(q,1-q)

def value(bundle,p,s):
    # Unnormalized posterior masses sum to predictive probability; binary 0-1 loss.
    joint=p[None,:]
    for a in bundle:
        l=likelihood(a,s); joint=np.concatenate((joint*(1-l),joint*l),axis=0)
    q=joint@s[:,0]; return risk(p,s)-np.minimum(q,joint.sum(axis=1)-q).sum()

def choose(actions,p,s,budget):
    return max((c for k in range(1,min(budget,len(actions))+1) for c in combinations(actions,k)),key=lambda c:(round(value(c,p,s),12),-len(c),tuple(-a.id for a in c)),default=())

class Network:
    def __init__(self,agents,seed,loss,cap):
        self.agents=agents; self.rng=random.Random(seed); self.loss=loss; self.cap=cap; self.bytes=0; self.events=[]
    def send(self,src,dst,kind,payload):
        msg=dict(src=src,dst=dst,kind=kind,payload=payload); size=len(json.dumps(msg,separators=(',',':')).encode())
        if self.bytes+size>self.cap:return False
        self.bytes+=size; ok=self.rng.random()>=self.loss; self.events.append(dict(msg,delivered=ok)); return ok

def discover(agents,net,mode,budget):
    # Rotating local initiator (agent zero in single episode). Requests solicit only overlapping scopes.
    root=agents[0]; known=dict(root.actions); frontier={0}
    if mode=='local':return list(known.values())
    for _ in range(budget if mode=='dcic' else 1):
        old=set(known); expanded=set(frontier)
        for peer in agents[1:]:
            query=sorted(frontier) if mode=='dcic' else None
            if not net.send(root.index,peer.index,'query',query):continue
            offers=peer.offer(frontier) if mode=='dcic' else list(peer.actions.values())
            offers=[a for a in offers if a.id not in known]
            if offers and net.send(peer.index,root.index,'offer',[asdict(a) for a in offers]):
                for a in offers:known[a.id]=a; expanded.update(a.scope)
        frontier=expanded
        if set(known)==old:break
    return list(known.values())

def generate(seed,n=8,m=20,agents=12,order=3,noise=.05,complement=True):
    r=random.Random(seed); perm=list(range(1,n));r.shuffle(perm); chain=[0]+perm[:order-1]
    scopes=[tuple(chain[i:i+2]) for i in range(order-1)]+[(chain[-1],)] if complement else [(0,)]
    scopes += [(0,)] # noisy direct sensor distractor
    while len(scopes)<m:
        scope=tuple(sorted(r.sample(range(1,n),r.choice([1,2]))));scopes.append(scope)
    actions=[Experiment(i,i%agents,scope, .25 if i==(order if complement else 1) else noise,['vibration','calibration','temperature','strain'][i%4]) for i,scope in enumerate(scopes)]
    truth=tuple(r.randrange(2) for _ in range(n));return truth,actions

def trial(seed,mode,order=3,noise=.05,loss=0,cap=100000,budget=3,complement=True):
    truth,actions=generate(seed,order=order,noise=noise,complement=complement); agents=[Agent(i,[a for a in actions if a.owner==i]) for i in range(12)]
    env=Environment(truth,actions,seed); net=Network(agents,seed,loss,cap); s=states(8);p=np.ones(len(s))/len(s)
    known=actions if mode=='oracle' else discover(agents,net,'dcic' if mode=='dcic' else 'local' if mode=='local' else 'full',budget)
    selected=[]; events=[]
    if mode=='random':random.Random(seed).shuffle(known)
    plan=choose(known,p,s,budget) if mode in ('dcic','full','oracle','local') else ()
    for _ in range(budget):
        remaining=[a for a in known if a not in selected]
        if not remaining:break
        if mode=='greedy':a=max(remaining,key=lambda a:value([a],p,s))
        elif mode=='random':a=remaining[0]
        elif len(selected)<len(plan):a=plan[len(selected)]
        else:break
        selected.append(a)
        if a.owner!=0 and mode!='oracle' and not net.send(0,a.owner,'request',a.id):continue
        y=env.execute(a.owner,a.id); agents[a.owner].observations[a.id]=y
        if a.owner!=0 and mode!='oracle' and not net.send(a.owner,0,'result',[a.id,y]):continue
        l=likelihood(a,s);p*=l if y else 1-l;p/=p.sum();events.append(dict(action=a.id,owner=a.owner,outcome=y,posterior=float(p@s[:,0])))
    q=float(p@s[:,0]); decision=int(q>=.5); return dict(correct=int(decision==truth[0]),risk=min(q,1-q),bytes=net.bytes,actions=len(selected),received=len(events),posterior=q,events=events,messages=net.events)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--trials',type=int,default=30);ap.add_argument('--seed',type=int,default=1000);ap.add_argument('--demo',action='store_true');args=ap.parse_args()
    if args.demo:print(json.dumps(trial(args.seed,'dcic'),indent=2));return
    out=[]
    for name,kw in [('pair',dict(order=2,budget=2)),('triple',{}),('limited',dict(cap=1800)),('loss',dict(loss=.15)),('no_synergy',dict(complement=False))]:
        for mode in ('dcic','full','oracle','greedy','random','local'):
            rows=[trial(args.seed+i,mode,**kw) for i in range(args.trials)]; acc=np.mean([r['correct'] for r in rows]);out.append(dict(scenario=name,policy=mode,n=args.trials,accuracy=round(float(acc),4),bytes=round(float(np.mean([r['bytes'] for r in rows])),1),actions=round(float(np.mean([r['actions'] for r in rows])),2)))
    print(json.dumps(out,indent=2))
if __name__=='__main__':main()
