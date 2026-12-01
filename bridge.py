"""Illustrative linear lumped-mass bridge, not a safety assessment model."""
import numpy as np
from dataclasses import dataclass
@dataclass(frozen=True)
class Condition:
 damage: tuple[float,...]
 temperature: float=20.
 calibration: float=1.
 drift: float=0.
 load: float=1000.
class Bridge:
 def __init__(self,n=4,mass=1000.,stiffness=2e6):
  self.n=n; self.mass=mass; self.stiffness=stiffness
  self.D=np.diff(np.eye(n+2),axis=0)[:,1:-1]
 def matrices(self,c):
  d=np.asarray(c.damage); assert len(d)==self.n+1 and np.all((d>=0)&(d<1))
  k=self.stiffness*(1-d)*max(.5,1-.002*(c.temperature-20))
  K=self.D.T@np.diag(k)@self.D; M=np.eye(self.n)*self.mass; C=.02*M+.0005*K
  return M,C,K
 def observe(self,c,location,modality,seed=0,noise=.02,missing=0.):
  rng=np.random.default_rng(seed)
  if rng.random()<missing:return None
  M,C,K=self.matrices(c); f=np.zeros(self.n);f[location]=c.load; w=2*np.pi*3
  x=np.linalg.solve(K-w*w*M+1j*w*C,f)
  vals={'displacement':abs(x[location]),'acceleration':w*w*abs(x[location]),'vibration':w*abs(x[location]),'strain':abs((self.D@x)[location])/5,'frequency':np.sqrt(np.linalg.eigvalsh(K/self.mass)[0])/(2*np.pi),'temperature':c.temperature}
  v=vals[modality];return float(v*c.calibration+c.drift+rng.normal(0,noise*abs(v)))
