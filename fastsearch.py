"""Exact uniform-prior parity experiment valuation via Walsh/syndrome enumeration."""
from itertools import combinations
from functools import lru_cache
import numpy as np

class Search:
    def __init__(self):
        self.evaluations=0
        self.value=lru_cache(maxsize=65536)(self._value)
    def _value(self, factors):
        self.evaluations+=1
        # Fourier coefficients of P(y,F=0)-P(y,F=1).
        k=len(factors); coeff=np.zeros(1<<k); masks=[0]*(1<<k); weights=[1.]*(1<<k)
        for j in range(1,1<<k):
            bit=j&-j; i=bit.bit_length()-1; prev=j^bit
            masks[j]=masks[prev]^factors[i][0]; weights[j]=weights[prev]*(1-2*factors[i][1])
            if masks[j]==1: coeff[j]=weights[j]
        if not np.any(coeff): return 0.
        h=1
        while h<len(coeff):
            v=coeff.reshape(-1,2*h); a=v[:,:h].copy(); b=v[:,h:].copy(); v[:,:h]=a+b; v[:,h:]=a-b; h*=2
        return float(np.abs(coeff).mean()/2)
    def score(self,bundle):
        return self.value(tuple(sorted((sum(1<<i for i in a.scope),a.noise) for a in bundle)))
    def choose(self,actions,budget):
        # Exact: disconnected factors cannot improve target inference under independent uniform prior.
        scope={0}; relevant=[]; remaining=list(actions)
        while True:
            added=[a for a in remaining if scope.intersection(a.scope)]
            if not added: break
            for a in added: scope.update(a.scope); remaining.remove(a)
            relevant.extend(added)
        return max((c for k in range(1,min(budget,len(relevant))+1) for c in combinations(relevant,k)),key=lambda c:(round(self.score(c),12),-len(c),tuple(-a.id for a in c)),default=())
