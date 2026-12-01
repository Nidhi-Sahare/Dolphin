# Before repair
- engine.run owns truth, global actions, shared prior and executes on behalf of owners; Network gates direct state writes.
- coalition.run reads other.own, writes peer.known, ranks all proposals centrally, executes global plan and updates central posterior; Bus is a gate rather than receiver dispatch.
- integrated.run receives all outcomes from physical(), reads all offers, passes shared p/labels to each proposal, ranks centrally, calls owner.reserve directly and reads outcomes into central posterior; result destination -1 is not an agent.
- physical_validation.run holds truth, y, mu, bins and scopes globally; discovery inspects remote scopes before sending, known IDs index global likelihood arrays, and root posterior reads y directly after send gate. Oracle intentionally global.
- bridge.py is a forward model, not an ownership boundary. Historical implementations remain untouched.
