import unittest
import numpy as np
from engine import generate,states,value,choose
from fastsearch import Search
from itertools import combinations
class FastTests(unittest.TestCase):
 def test_exact(self):
  s=states(8); p=np.ones(len(s))/len(s); search=Search()
  for seed in range(4):
   _,a=generate(seed,m=8,order=4)
   for k in range(1,5):
    for b in combinations(a,k): self.assertAlmostEqual(search.score(b),value(b,p,s),places=10)
 def test_optimum(self):
  s=states(8);p=np.ones(len(s))/len(s)
  _,a=generate(4,m=9,order=4)
  self.assertAlmostEqual(value(Search().choose(a,4),p,s),value(choose(a,p,s,4),p,s))
