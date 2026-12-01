import json,time
from local_diagnosis import run
from physical_validation import run as old
if __name__=='__main__':
 with open('repair_results/transport_comparison.jsonl','w') as f:
  for loss in (0,.15):
   for mode in ('local','random','greedy','adaptive','full','dcic'):
    for seed in range(81000,81010):
     t=time.perf_counter(); a=old(seed,'balanced',mode,loss);a['seconds']=time.perf_counter()-t
     f.write(json.dumps({'old':a,'new':run(seed,'balanced',mode,loss)})+'\n');f.flush()
