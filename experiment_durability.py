"""Owner durability profile backed by an independently retained execution journal."""
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3

from experiment_protocol import Investigator, Operation, Owner, Snapshot, crash, digest, wire


class Quarantined(RuntimeError):
    """Durable history is unsafe to use."""


class StaleExecution(RuntimeError):
    """The authority refused an actuator invocation."""


def check(condition, reason):
    if not condition:
        raise Quarantined(reason)


class ExistingSnapshot(Snapshot):
    @contextmanager
    def connect(self):
        uri = Path(self.path).resolve().as_uri() + '?mode=rw'
        connection = sqlite3.connect(uri, uri=True, isolation_level=None)
        try:
            connection.execute('PRAGMA synchronous=FULL')
            yield connection
        finally:
            connection.close()


def open_checked(path, identity, initial, *, create):
    try:
        if create:
            Snapshot(path, identity, initial, create=True)
        store = ExistingSnapshot(path, identity, initial, create=False)
        with store.connect() as db:
            check(db.execute('PRAGMA integrity_check').fetchall() == [('ok',)],
                  'SQLite integrity check failed')
            check(db.execute('SELECT type,name,sql FROM sqlite_schema').fetchall() == [
                ('table', 'state', 'CREATE TABLE state (id INTEGER PRIMARY KEY, body TEXT NOT NULL)')
            ], 'unexpected SQLite schema')
            rows = db.execute('SELECT id,body FROM state').fetchall()
            check(len(rows) == 1 and rows[0][0] == 1, 'invalid snapshot row count')
            check(wire(json.loads(rows[0][1])).decode() == rows[0][1], 'noncanonical snapshot')
        return store
    except (sqlite3.Error, TypeError, ValueError, LookupError, OSError) as error:
        raise Quarantined(f'cannot validate {Path(path).name}: {type(error).__name__}') from error


def current_intent(state):
    eid = state['live']
    record = state['operations'].get(eid)
    if not record or record['phase'] != 'INTENT':
        return None
    grant = record['grant']
    return {'eid': eid, 'boot': grant['body']['boot'], 'generation': grant['body']['generation'],
            'grant_digest': digest(grant), 'execute_digest': record['execute_digest']}


class ExecutionAuthority:
    """Independent journal for exact snapshot witnesses and irrevocable dispatch claims.

    Independence is a deployment assumption. Restoring this ledger together with the owner
    removes the guarantee. It must be accessible only through the trusted authority boundary.
    """

    def __init__(self, path, owner, resource, *, create=False):
        self.path = Path(path)
        self.scope = [owner, resource]
        self.store = open_checked(path, ['authority', *self.scope],
                                  {'head': None, 'intent': None, 'claims': {}, 'quarantine': None}, create=create)

    def _check_head(self, authority, owner_state):
        check(authority['quarantine'] is None, authority['quarantine'])
        check(authority['head'] == digest(owner_state), 'owner snapshot diverges from authority witness')
        check(authority['intent'] == current_intent(owner_state), 'authority intent differs from owner')
        check(isinstance(authority['claims'], dict), 'invalid authority claims')

    def quarantine(self, reason):
        # Trusted administrative stop, including a declared restore of uncertain history.
        if not isinstance(reason, str) or not reason:
            raise ValueError('nonempty quarantine reason required')
        with self.store.update() as state:
            if state['quarantine'] is None:
                state['quarantine'] = reason

    def provision(self, owner_state):
        with self.store.update() as state:
            check(state['head'] is None and not state['claims'] and state['intent'] is None
                  and state['quarantine'] is None, 'authority already provisioned or quarantined')
            state['head'] = digest(owner_state)

    def inspect(self, owner_state):
        state = self.store.read()
        try:
            self._check_head(state, owner_state)
        except Quarantined as error:
            if state['quarantine'] is None:
                self.quarantine(str(error))
            raise
        return state['claims']

    def advance(self, previous, updated):
        # Committing the witness first makes a partial cross-store commit fail closed.
        with self.store.update() as state:
            self._check_head(state, previous)
            check(updated['boot'] >= previous['boot'] and updated['high'] >= previous['high'],
                  'owner counters regressed')
            state.update(head=digest(updated), intent=current_intent(updated))

    def claim(self, op, boot):
        with self.store.update() as state:
            intent = state['intent']
            if [op.owner, op.resource] != self.scope or op.identity in state['claims']:
                raise StaleExecution('wrong resource or operation already claimed')
            check(state['quarantine'] is None, state['quarantine'])
            if not intent or intent['eid'] != op.identity or intent['boot'] != boot:
                raise StaleExecution('operation has no current authoritative intent')
            state['claims'][op.identity] = intent

    def dispatch(self, op, boot, device, *, fault=None):
        self.claim(op, boot)
        crash(fault, 'after_authority_claim')
        return device.invoke(op, fault=fault)


class WitnessedSnapshot(ExistingSnapshot):
    def __init__(self, store, authority):
        self.path = store.path
        self.authority = authority

    @contextmanager
    def update(self):
        try:
            with super().update() as state:
                previous = json.loads(wire(state))
                self.authority.inspect(previous)
                yield state
                if state != previous:
                    self.authority.advance(previous, state)
        except (sqlite3.Error, OSError, ValueError, LookupError, TypeError) as error:
            raise Quarantined('owner journal or authority failed') from error


class GuardedActuator:
    def __init__(self, device, authority, owner):
        self.device = device
        self.authority = authority
        self.owner = owner

    def quiescent(self):
        return self.device.quiescent()

    def invoke(self, op, *, fault=None):
        return self.authority.dispatch(op, self.owner.boot, self.device, fault=fault)


def nonnegative(value):
    return type(value) is int and value >= 0


def envelope_matches(envelope, kind, op):
    body = envelope['body']
    return (envelope['kind'] == kind and envelope['owner'] == op.owner
            and envelope['recipient'] == op.investigator
            and body['operation'] == vars(op) and body['eid'] == op.identity)


def digest_shape(value):
    return isinstance(value, str) and len(value) == 64 and all(c in '0123456789abcdef' for c in value)


def validate_history(state, identity, claims):
    """Check cross-record consistency before any boot or counter is changed."""
    try:
        check(state['identity'] == identity, 'owner identity mismatch')
        boot, high = state['boot'], state['high']
        check(all(nonnegative(value) for value in (boot, high, state['last_tick'])),
              'invalid counters')
        incarnations = state['incarnations']
        check(isinstance(incarnations, dict) and len(incarnations) == boot
              and all(str(i) in incarnations for i in range(1, boot + 1)),
              'noncontiguous owner incarnations')
        starts = [incarnations[str(i)] for i in range(1, boot + 1)]
        check(all(nonnegative(n) and n <= high for n in starts)
              and starts == sorted(starts) and (not starts or starts[0] == 0),
              'invalid incarnation high-water marks')
        check(type(state['clock_fault']) is bool and isinstance(state['operations'], dict)
              and isinstance(claims, dict), 'invalid owner indexes')
        generations, live = [], []
        for eid, record in state['operations'].items():
            ticket = record['ticket']
            body = ticket['body']
            op = Operation(**body['operation'])
            phase = record['phase']
            check(phase in {'TICKET', 'GRANTED', 'INTENT', 'SEALED', 'CANCELLED', 'EXPIRED',
                            'ABORTED', 'UNCERTAIN'}, 'unknown operation phase')
            check([op.owner, op.resource] == identity and op.identity == eid
                  and envelope_matches(ticket, 'ticket', op), 'invalid ticket or operation binding')
            ticket_boot = body['boot']
            check(nonnegative(ticket_boot) and 0 < ticket_boot <= boot
                  and nonnegative(body['deadline']), 'invalid ticket boot or deadline')
            grant = record.get('grant')
            claim = claims.get(eid)
            has_intent = 'execute_digest' in record
            check(has_intent == (phase in {'INTENT', 'SEALED', 'UNCERTAIN'}),
                  'phase and execution intent disagree')
            check(('result' in record) == (phase == 'SEALED'), 'phase and result disagree')
            if phase in {'TICKET', 'GRANTED', 'INTENT'}:
                check(ticket_boot == boot, 'live record from closed incarnation')
            if phase in {'GRANTED', 'INTENT'}:
                live.append(eid)
            if grant is None:
                check(phase not in {'GRANTED', 'INTENT', 'SEALED', 'UNCERTAIN'}
                      and claim is None and 'requested_lease' not in record, 'grant missing')
                continue
            check(phase != 'TICKET', 'ticket already has a grant')
            bounds = grant['body']
            gen = bounds['generation']
            end = starts[ticket_boot] if ticket_boot < boot else high
            check(nonnegative(gen) and starts[ticket_boot - 1] < gen <= end,
                  'generation outside incarnation or high-water mark')
            generations.append(gen)
            check(envelope_matches(grant, 'grant', op)
                  and type(bounds['boot']) is int and bounds['boot'] == ticket_boot
                  and bounds['ticket_digest'] == digest(ticket), 'inconsistent grant binding')
            check(all(nonnegative(v) for v in (bounds['issued'], bounds['deadline'],
                                                record['requested_lease']))
                  and bounds['issued'] < body['deadline']
                  and 0 < bounds['deadline'] - bounds['issued'] <= record['requested_lease'],
                  'impossible lease')
            if has_intent:
                check(digest_shape(record['execute_digest']), 'invalid execution intent digest')
                expected_claim = dict(eid=eid, boot=ticket_boot, generation=gen,
                                      grant_digest=digest(grant),
                                      execute_digest=record['execute_digest'])
                check(claim is None or claim == expected_claim, 'inconsistent execution claim')
            else:
                check(claim is None, 'dispatch claim without intent')
            if phase == 'SEALED':
                result = record['result']
                check(claim is not None and envelope_matches(result, 'result', op)
                      and Investigator._matches_result(record, result), 'invalid sealed result')
        check(len(generations) == high and all(gen == index for index, gen in
              enumerate(sorted(generations), start=1)), 'missing or duplicate generation')
        check(not (set(claims) - state['operations'].keys()), 'orphan execution claim')
        check(live == ([] if state['live'] is None else [state['live']]), 'inconsistent live reservation')
        if live:
            bounds = state['operations'][live[0]]['grant']['body']
            check(bounds['generation'] == high and state['last_tick'] < bounds['deadline'],
                  'live reservation has stale generation or deadline')
        quarantine = state['quarantine']
        check(quarantine is None or (not live and (
            quarantine in ('clock_regressed', 'device_not_idle')
            or state['operations'].get(quarantine, {}).get('phase') == 'UNCERTAIN')),
            'inconsistent quarantine')
        check(not state['clock_fault'] or quarantine is not None, 'clock fault lacks quarantine')
    except (ValueError, LookupError, TypeError, AttributeError) as error:
        raise Quarantined('malformed owner history') from error


class DurableOwner(Owner):
    """Use the existing owner lifecycle with a witnessed journal and guarded actuator."""

    def __init__(self, path, credential, resource, clock, actuator, permits, authority, *,
                 create=False, max_lease=10, ticket_lifetime=20):
        identity = [credential.owner, resource]
        check(authority.scope == identity, 'authority scope mismatch')
        owner_path = Path(path).resolve()
        check(authority.path.is_file(), 'authority database missing')
        check(owner_path != authority.path.resolve()
              and (not owner_path.exists() or not owner_path.samefile(authority.path)),
              'authority is aliased to owner database')
        if min(max_lease, ticket_lifetime) <= 0:
            raise ValueError('nonpositive lifetime')
        self.clock, self.signer, self.resource, self.permits = clock, credential, resource, permits
        self.max_lease, self.ticket_lifetime = max_lease, ticket_lifetime
        try:
            base = open_checked(path, identity, {
                'boot': 0, 'high': 0, 'live': None, 'quarantine': None, 'operations': {},
                'last_tick': 0, 'clock_fault': False, 'incarnations': {},
            }, create=create)
        except Quarantined as error:
            if not create:
                authority.quarantine(str(error))
            raise
        self.store = WitnessedSnapshot(base, authority)
        self.actuator = GuardedActuator(actuator, authority, self)
        if create:
            authority.provision(base.read())
        with self.store.update() as state:
            try:
                validate_history(state, identity, authority.inspect(state))
            except Quarantined as error:
                authority.quarantine(str(error))
                raise
            self.boot = state['boot'] = state['boot'] + 1
            state['incarnations'][str(self.boot)] = state['high']
            state.update(last_tick=clock.now, clock_fault=False)
            if state['live'] is not None:
                self._close(state, 'ABORTED', 'restart')
            for record in state['operations'].values():
                if record['phase'] == 'TICKET':
                    record.update(phase='ABORTED', reason='restart')
            if not self._quiescent() and state['quarantine'] is None:
                state['quarantine'] = 'device_not_idle'
