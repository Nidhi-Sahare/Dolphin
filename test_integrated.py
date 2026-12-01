import unittest
from integrated import *
class Integration(unittest.TestCase):
 def test_loss(self):
  n=Network(1,1,1000,2);self.assertFalse(n.send(0,1,'offer',{}));self.assertEqual(len(n.events),3)
 def test_budget(self):
  n=Network(1,0,1,2);self.assertFalse(n.send(0,1,'offer',{}));self.assertEqual(n.bytes,0)
 def test_reservation(self):
  p=Peer(0,Offer(0,0,(),(.5,)));self.assertTrue(p.reserve('a'));self.assertFalse(p.reserve('b'));p.release('a');self.assertTrue(p.reserve('b'))
 def test_private(self):
  offers,*_=physical(1);p=Peer(0,offers[0]);self.assertEqual(len(p.known),1);self.assertFalse(hasattr(p,'truth'))
 def test_run(self):
  r=run(1);self.assertLessEqual(r['actions'],2);self.assertGreaterEqual(r['regret'],-1e-9)
