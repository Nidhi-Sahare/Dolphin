"""Controlled necessary-coalition test, using the existing peer discovery protocol."""
import coalition, random, json, argparse
from engine import Experiment

def generate(seed,order=3,noise=.05,complement=True):
 r=random.Random(seed); chain=[0]+r.sample(range(1,8),order-1); unused=list(set(range(1,8))-set(chain)); scopes=[tuple(chain[i:i+2]) for i in range(order-1)]+[(chain[-1],)]
 if not complement: scopes=[(0,)]; unused=list(range(1,8))
 scopes += [tuple(r.sample(unused,r.choice([1,2]))) for _ in range(20-len(scopes))]
 return tuple(r.randrange(2) for _ in range(8)),[Experiment(i,i%12,s,noise,'abstract') for i,s in enumerate(scopes)]
if __name__=='__main__':
 coalition.generate=generate
 coalition.main()
