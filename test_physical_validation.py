import unittest,numpy as np
from physical_validation import model,run,value,risk,choose,REGIMES
class PhysicalTests(unittest.TestCase):
 def test_priors(self):
  for r,v in REGIMES.items():
   h,p,m,s,l,sc,b=model(4,r);self.assertAlmostEqual(p@l,v[0]);self.assertTrue(any(len(x[0])==2 for x in h));np.testing.assert_allclose(b.sum(axis=1),1)
 def test_value(self):
  h,p,m,s,l,sc,b=model(4,'balanced');self.assertAlmostEqual(value((),p,l,b),0);self.assertGreaterEqual(value(choose(range(6),p,l,b,3),p,l,b),0)
 def test_loss(self):
  r=run(81000,'balanced','dcic',loss=1);self.assertTrue(set(r['received'])<= {81000%6})
 def test_replay(self):self.assertEqual(run(81000,'balanced','dcic'),run(81000,'balanced','dcic'))
