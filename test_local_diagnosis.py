import unittest
import numpy as np
from local_diagnosis import Agent,run
from transport import Transport
class LocalTests(unittest.TestCase):
 def test_copy(self):
  p=np.array([.5,.5]); o=dict(id=0,mu=[0,1],sigma=1,bins=[[.5,.5]],scope=['x']); a=Agent(0,p,[0,1],o,None); p[0]=0;o['mu'][0]=99;self.assertEqual(a.p[0],.5);self.assertEqual(a.own['mu'][0],0)
 def test_rejected(self):
  n=Transport();s=n.register(0,lambda m:None);n.register(1,lambda m:False);self.assertFalse(s(1,'bad',{}));self.assertEqual(n.last_status,'rejected');self.assertEqual(len(n.events),1)
 def test_replay(self):
  a=run(81000,'balanced','full',.1,cap=30000);b=run(81000,'balanced','full',.1,cap=30000);a.pop('seconds');b.pop('seconds');self.assertEqual(a,b);self.assertLessEqual(a['actions'],3)
 def test_no_remote(self):
  a=run(81000,'balanced','full',1);self.assertTrue(all(x['owner']==0 for x in a['executions']))
