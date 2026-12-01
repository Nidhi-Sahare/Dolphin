"""Synchronous lossy transport. Logical isolation, not a security sandbox."""
import json, random
class Transport:
    def __init__(self, seed=0, loss=0, cap=10000, retries=2, unavailable=(), drop=None):
        self.rng=random.Random(seed); self.loss=loss; self.cap=cap; self.retries=retries
        self.unavailable=set(unavailable); self.drop=drop; self.bytes=0; self.events=[]; self._handlers={}; self._seen=set(); self._seq=0
    def register(self, address, handler):
        if address in self._handlers: raise ValueError('duplicate address')
        self._handlers[address]=handler
        return lambda dst,kind,payload:self._send(address,dst,kind,payload)
    def _packet(self, packet):
        raw=json.dumps(packet,separators=(',',':'),allow_nan=False); size=len(raw.encode())
        if self.bytes+size>self.cap: status='budget'
        else:
            self.bytes+=size
            status='unavailable' if packet['dst'] in self.unavailable or packet['dst'] not in self._handlers else 'loss' if (self.drop(packet) if self.drop else self.rng.random()<self.loss) else 'delivered'
        self.events.append(dict(packet=json.loads(raw),status=status,charged=0 if status=='budget' else size)); return status=='delivered'
    def _send(self,src,dst,kind,payload):
        self._seq+=1; mid=self._seq
        for attempt in range(self.retries+1):
            p=dict(id=mid,src=src,dst=dst,kind=kind,payload=payload,attempt=attempt)
            if not self._packet(p):continue
            if mid not in self._seen:
                self._seen.add(mid); self._handlers[dst](json.loads(json.dumps(p)))
            if self._packet(dict(id=mid,src=dst,dst=src,kind='ack',payload={'received':mid},attempt=attempt)):return True
        return False
