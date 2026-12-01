import unittest
from transport import Transport
class TransportTests(unittest.TestCase):
 def setup_net(self,**kw):
  n=Transport(**kw); received=[]; send=n.register('a',lambda p:None); n.register('b',received.append); return n,send,received
 def test_loss_no_ack(self):
  n,s,r=self.setup_net(loss=1); self.assertFalse(s('b','data',1)); self.assertEqual(r,[]); self.assertEqual(len(n.events),3); self.assertTrue(all(e['packet']['kind']=='data' for e in n.events))
 def test_ack_loss_dedup(self):
  n,s,r=self.setup_net(drop=lambda p:p['kind']=='ack' and p['attempt']==0); self.assertTrue(s('b','data',1)); self.assertEqual(len(r),1); self.assertEqual(len(n.events),4); self.assertEqual(n.bytes,sum(e['charged'] for e in n.events))
 def test_unavailable(self):
  n,s,r=self.setup_net(unavailable=['b']); self.assertFalse(s('b','data',1)); self.assertEqual(r,[]); self.assertEqual(n.events[0]['status'],'unavailable')
 def test_budget(self):
  n,s,r=self.setup_net(cap=1); self.assertFalse(s('b','data',1)); self.assertEqual(n.bytes,0); self.assertEqual(r,[])
 def test_payload_copy(self):
  n,s,r=self.setup_net(); x={'v':[1]}; s('b','data',x); x['v'].append(2); self.assertEqual(r[0]['payload'],{'v':[1]})
