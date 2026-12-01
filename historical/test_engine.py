import unittest
import numpy as np
from engine import *
class Tests(unittest.TestCase):
 def test_synergy(self):
  s=states(3);p=np.ones(8)/8;a=Experiment(0,0,(0,1),0,'a');b=Experiment(1,1,(1,),0,'b');self.assertAlmostEqual(value([a],p,s),0);self.assertAlmostEqual(value([a,b],p,s),.5)
 def test_triple(self):
  s=states(3);p=np.ones(8)/8;aa=[Experiment(i,i,x,0,'a') for i,x in enumerate([(0,1),(1,2),(2,)])];self.assertAlmostEqual(value(aa,p,s),.5);self.assertTrue(all(value(c,p,s)==0 for c in combinations(aa,2)))
 def test_budget(self):
  r=trial(1,'dcic',cap=300);self.assertLessEqual(r['bytes'],300);self.assertLessEqual(r['actions'],3)
 def test_replay(self):self.assertEqual(trial(3,'dcic'),trial(3,'dcic'))
 def test_owner(self):
  t,a=generate(4);e=Environment(t,a,4)
  with self.assertRaises(AssertionError):e.execute(1,0)
 def test_isolation(self):self.assertFalse(hasattr(Agent(0,[]),'truth'))
if __name__=='__main__':unittest.main()
