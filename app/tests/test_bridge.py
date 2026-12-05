import unittest
from bridge import Bridge,Condition
class BridgeTests(unittest.TestCase):
 def test_damage(self):
  b=Bridge(); a=Condition((0,)*5); d=Condition((.3,0,0,0,0));self.assertLess(b.observe(d,0,'frequency',noise=0),b.observe(a,0,'frequency',noise=0))
 def test_missing(self):self.assertIsNone(Bridge().observe(Condition((0,)*5),0,'strain',missing=1))
