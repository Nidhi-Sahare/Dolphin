"""Isolated, conservative experiment lifecycle reference simulator."""

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import hashlib
import hmac
import json
from pathlib import Path
import sqlite3


def wire(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def digest(value):
    return hashlib.sha256(wire(value)).hexdigest()


class InjectedCrash(RuntimeError):
    pass


def crash(fault, boundary):
    if fault == boundary:
        raise InjectedCrash(boundary)


class Snapshot:
    """One SQLite transaction per semantic transition, with whole-state JSON."""

    def __init__(self, path, identity, initial, *, create=False):
        if create:
            # Exclusive creation distinguishes fresh provisioning from recovery.
            Path(path).touch(exist_ok=False)
        else:
            connection = sqlite3.connect(Path(path).resolve().as_uri() + '?mode=rw', uri=True)
            connection.close()
        self.path = path
        if create:
            with self.connect() as connection:
                connection.execute('CREATE TABLE state (id INTEGER PRIMARY KEY, body TEXT NOT NULL)')
                connection.execute('INSERT INTO state VALUES (1, ?)',
                                   (wire(dict(initial, identity=identity)).decode(),))
        if self.read()['identity'] != identity:
            raise ValueError('store identity mismatch')

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, isolation_level=None)
        try:
            connection.execute('PRAGMA synchronous=FULL')
            yield connection
        finally:
            connection.close()

    @contextmanager
    def update(self):
        with self.connect() as connection:
            connection.execute('BEGIN IMMEDIATE')
            previous = connection.execute('SELECT body FROM state WHERE id=1').fetchone()[0]
            state = json.loads(previous)
            yield state
            updated = wire(state).decode()
            if updated != previous:
                connection.execute('UPDATE state SET body=? WHERE id=1', (updated,))
            connection.commit()

    def read(self):
        with self.connect() as connection:
            return json.loads(connection.execute('SELECT body FROM state WHERE id=1').fetchone()[0])


class Clock:
    def __init__(self, now=0):
        if type(now) is not int or now < 0:
            raise ValueError('invalid initial tick')
        self._now = now

    @property
    def now(self):
        return self._now

    def advance(self, ticks):
        if type(ticks) is not int or ticks < 0:
            raise ValueError('clock must progress monotonically in its boot')
        self._now += ticks


@dataclass(frozen=True)
class Operation:
    investigator: str
    owner: str
    resource: str
    epoch: str
    sequence: int
    run: str
    slot: str
    spec: str
    capability: str
    model: str
    schema: str = 'binary-v1'
    units: str = 'bit'

    @property
    def identity(self):
        return digest(asdict(self))


@dataclass(frozen=True)
class Credential:
    owner: str
    key_id: str
    secret: bytes

    def sign(self, kind, recipient, body):
        envelope = dict(version=1, kind=kind, owner=self.owner, recipient=recipient,
                        key_id=self.key_id, body=body)
        return dict(envelope, tag=self._tag(envelope))

    def _tag(self, envelope):
        return hmac.new(self.secret, wire(envelope), hashlib.sha256).hexdigest()


class Trust:
    """Explicit historical verifier ring. Keys are trusted simulator inputs."""

    def __init__(self, *credentials):
        self.keys = {(key.owner, key.key_id): key for key in credentials}

    def verifies(self, envelope, kind, owner, recipient):
        try:
            if (envelope['version'], envelope['kind'], envelope['owner'], envelope['recipient']) != (
                    1, kind, owner, recipient):
                return False
            key = self.keys[(owner, envelope['key_id'])]
            unsigned = {field: value for field, value in envelope.items() if field != 'tag'}
            return hmac.compare_digest(key._tag(unsigned), envelope['tag'])
        except (AttributeError, KeyError, TypeError, ValueError):
            return False


def status(code, **fields):
    return dict(kind='status', code=code, **fields)


def command(kind, op, **fields):
    return dict(kind=kind, operation=asdict(op), **fields)


def disposition(record):
    if record is None:
        return status('UNKNOWN')
    phase = record['phase']
    execution = {
        'CANCELLED': 'NEVER_STARTED', 'EXPIRED': 'NEVER_STARTED', 'ABORTED': 'NEVER_STARTED',
        'INTENT': 'MAY_HAVE_STARTED', 'UNCERTAIN': 'MAY_HAVE_STARTED', 'SEALED': 'COMPLETED',
    }.get(phase, 'PENDING')
    return status(phase, execution=execution, reason=record.get('reason'))


class Owner:
    """One resource, one authoritative SQLite journal, synchronous actuator."""

    def __init__(self, path, credential, resource, clock, actuator, permits, *, create=False,
                 max_lease=10, ticket_lifetime=20):
        if min(max_lease, ticket_lifetime) <= 0:
            raise ValueError('nonpositive lifetime')
        self.clock = clock
        self.signer = credential
        self.resource = resource
        self.actuator = actuator
        self.permits = permits
        self.max_lease = max_lease
        self.ticket_lifetime = ticket_lifetime
        self.store = Snapshot(path, [credential.owner, resource], {
            'boot': 0, 'high': 0, 'live': None, 'quarantine': None, 'operations': {},
            'last_tick': 0, 'clock_fault': False,
        }, create=create)
        with self.store.update() as state:
            self.boot = state['boot'] = state['boot'] + 1
            state.update(last_tick=clock.now, clock_fault=False)
            if state['live'] is not None:
                self._close(state, 'ABORTED', 'restart')
            for record in state['operations'].values():
                if record['phase'] == 'TICKET':
                    record.update(phase='ABORTED', reason='restart')
            if not self._quiescent() and state['quarantine'] is None:
                state['quarantine'] = 'device_not_idle'

    def _quiescent(self):
        return self.actuator.quiescent() is True

    def _close(self, state, terminal, reason):
        eid = state['live']
        record = state['operations'][eid]
        if record['phase'] == 'INTENT':
            terminal = 'UNCERTAIN'
            state['quarantine'] = eid
        record.update(phase=terminal, reason=reason)
        state['live'] = None

    def _refresh(self, state):
        if state['boot'] != self.boot or state['clock_fault']:
            return False
        if self.clock.now < state['last_tick']:
            state['clock_fault'] = True
            if state['live'] is not None:
                self._close(state, 'ABORTED', 'clock_regressed')
            if state['quarantine'] is None:
                state['quarantine'] = 'clock_regressed'
            return False
        state['last_tick'] = self.clock.now
        if state['live'] is not None:
            record = state['operations'][state['live']]
            if self.clock.now >= record['grant']['body']['deadline']:
                self._close(state, 'EXPIRED', 'deadline')
        return True

    def reconcile(self):
        """Trusted local operator action. Quiescence does not resolve old intent."""
        with self.store.update() as state:
            if not self._refresh(state) or state['live'] is not None or not self._quiescent():
                return False
            state['quarantine'] = None
            return True

    def _available(self, state):
        if state['quarantine'] is None and not self._quiescent():
            state['quarantine'] = 'device_not_idle'
        return state['quarantine'] is None

    def handle(self, sender, request, *, fault=None):
        """Sender is supplied by the trusted dispatcher, never read from the request."""
        try:
            op = Operation(**request['operation'])
            kind = request['kind']
            if not all(isinstance(value, str) and value for field, value in asdict(op).items()
                       if field != 'sequence'):
                return status('INVALID')
            if type(op.sequence) is not int or op.sequence <= 0:
                return status('INVALID')
        except (KeyError, TypeError):
            return status('INVALID')
        if (sender, op.owner, op.resource) != (op.investigator, self.signer.owner, self.resource):
            return status('FORBIDDEN')
        if kind == 'execute':
            return self._execute(op, request, fault)
        with self.store.update() as state:
            if not self._refresh(state):
                return status('STALE_OWNER')
            record = state['operations'].get(op.identity)
            if (record and record['phase'] == 'TICKET'
                    and self.clock.now >= record['ticket']['body']['deadline']):
                record.update(phase='EXPIRED', reason='ticket_deadline')
            if kind == 'status':
                if not self.permits(op):
                    return status('FORBIDDEN')
                return record['result'] if record and record['phase'] == 'SEALED' else disposition(record)
            if kind == 'cancel':
                return self._cancel(state, record, request, op)
            if not self.permits(op):
                return status('FORBIDDEN')
            if kind == 'ticket':
                return self._ticket(state, record, op)
            if kind == 'reserve':
                return self._reserve(state, record, op, request)
            return status('INVALID')

    def _ticket(self, state, record, op):
        if record is None:
            ticket = self.signer.sign('ticket', op.investigator, {
                'operation': asdict(op), 'eid': op.identity, 'boot': self.boot,
                'deadline': self.clock.now + self.ticket_lifetime,
            })
            state['operations'][op.identity] = dict(phase='TICKET', ticket=ticket)
            return ticket
        ticket = record['ticket']
        if record['phase'] == 'TICKET':
            if ticket['body']['boot'] != self.boot or self.clock.now >= ticket['body']['deadline']:
                record.update(phase='ABORTED', reason='ticket_closed')
                return disposition(record)
            return ticket
        return disposition(record)

    def _reserve(self, state, record, op, request):
        if record is None:
            return status('UNKNOWN')
        if request.get('ticket') != record['ticket']:
            return status('INVALID_TICKET')
        if record['phase'] == 'GRANTED':
            return record['grant'] if request.get('lease') == record['requested_lease'] else status('CONFLICT')
        if record['phase'] != 'TICKET':
            return disposition(record)
        ticket = self._ticket(state, record, op)
        if ticket['kind'] != 'ticket':
            return ticket
        lease = request.get('lease')
        if type(lease) is not int or lease <= 0:
            return status('INVALID')
        if state['live'] is not None:
            return status('BUSY')
        if not self._available(state):
            return status('QUARANTINED')
        state['high'] += 1
        grant = self.signer.sign('grant', op.investigator, {
            'operation': asdict(op), 'eid': op.identity, 'ticket_digest': digest(ticket),
            'boot': self.boot, 'generation': state['high'], 'issued': self.clock.now,
            'deadline': self.clock.now + min(lease, self.max_lease),
        })
        record.update(phase='GRANTED', grant=grant, requested_lease=lease)
        state['live'] = op.identity
        return grant

    def _cancel(self, state, record, request, op):
        if record is None:
            return status('UNKNOWN')
        if 'grant' in request:
            valid = 'grant' in record and request['grant'] == record['grant']
        else:
            valid = request.get('ticket') == record['ticket']
        if not valid:
            return status('FENCE_MISMATCH')
        if record['phase'] == 'TICKET':
            record.update(phase='CANCELLED', reason='pre_grant_cancel')
        elif state['live'] == op.identity:
            self._close(state, 'CANCELLED', 'cancel')
        return disposition(record)

    def _execute(self, op, request, fault):
        eid = op.identity
        with self.store.update() as state:
            if not self._refresh(state):
                return status('STALE_OWNER')
            record = state['operations'].get(eid)
            if not self.permits(op):
                return status('FORBIDDEN')
            if not record or not record.get('grant') or request.get('grant') != record['grant']:
                return status('FENCE_MISMATCH')
            if record['phase'] == 'SEALED':
                return record['result']
            if state['live'] != eid or record['phase'] != 'GRANTED':
                return disposition(record)
            if not self._available(state):
                self._close(state, 'ABORTED', 'device_not_idle')
                return status('QUARANTINED')
            crash(fault, 'before_intent')
            record.update(phase='INTENT', execute_digest=digest(request))

        crash(fault, 'after_intent')
        with self.store.update() as state:
            if not self._refresh(state):
                return status('STALE_OWNER')
            record = state['operations'][eid]
            if state['live'] != eid or record['phase'] != 'INTENT':
                return disposition(record)
            if not self.permits(op) or not self._available(state):
                self._close(state, 'ABORTED', 'dispatch_refused')
                return disposition(record)
            if not self._refresh(state) or state['live'] != eid:
                return disposition(record)
            dispatched = state['last_tick']
            try:
                measurement = self.actuator.invoke(op, fault=fault)
            except InjectedCrash:
                raise
            except Exception:
                # The driver may have triggered the device before returning an error.
                self._close(state, 'ABORTED', 'actuator_error')
                return disposition(record)
            crash(fault, 'after_invocation')
            if not self._refresh(state) or state['live'] != eid:
                return disposition(record)
            if not self.permits(op) or not self._quiescent() or not valid_measurement(measurement):
                self._close(state, 'ABORTED', 'cannot_seal')
                return disposition(record)
            if not self._refresh(state) or state['live'] != eid:
                return disposition(record)
            grant = record['grant']
            result = self.signer.sign('result', op.investigator, {
                'operation': asdict(op), 'eid': eid, 'boot': self.boot,
                'generation': grant['body']['generation'], 'grant_digest': digest(grant),
                'execute_digest': record['execute_digest'], 'dispatched': dispatched,
                'completed': state['last_tick'], 'measurement': measurement,
                'content_digest': digest(measurement),
            })
            record.update(phase='SEALED', result=result)
            state['live'] = None
            crash(fault, 'before_seal_commit')
        crash(fault, 'after_seal')
        return result


def valid_measurement(measurement):
    return (isinstance(measurement, dict)
            and measurement.keys() == {'id', 'value'}
            and isinstance(measurement['id'], str) and bool(measurement['id'])
            and type(measurement['value']) is int and measurement['value'] in (0, 1))


class Investigator:
    """Inspect one local evidence stream using an atomic SQLite state transition."""

    def __init__(self, path, principal, epoch, clock, trust, *, create=False):
        self.principal = principal
        self.epoch = epoch
        self.clock = clock
        self.trust = trust
        self.store = Snapshot(path, [principal, epoch], {
            'boot': 0, 'sequence': 0, 'operations': {}, 'slots': {}, 'evidence': [],
            'last_tick': 0,
        }, create=create)
        with self.store.update() as state:
            self.boot = state['boot'] = state['boot'] + 1
            state['last_tick'] = clock.now
            for record in state['operations'].values():
                if record['phase'] in ('AWAIT_GRANT', 'AWAIT_RESULT'):
                    record['phase'] = 'RETIRED'

    def begin(self, owner, resource, run, slot, *, spec, capability, model, wait):
        if type(wait) is not int or wait <= 0:
            raise ValueError('positive integer wait required')
        with self.store.update() as state:
            if state['boot'] != self.boot:
                raise RuntimeError('stale investigator')
            state['sequence'] += 1
            op = Operation(self.principal, owner, resource, self.epoch, state['sequence'],
                           run, slot, spec, capability, model)
            slot_id = digest([run, slot])
            previous = state['operations'].get(state['slots'].get(slot_id))
            if previous and previous['phase'] in ('AWAIT_GRANT', 'AWAIT_RESULT'):
                previous['phase'] = 'RETIRED'
            state['slots'][slot_id] = op.identity
            state['operations'][op.identity] = {
                'phase': 'AWAIT_GRANT', 'slot_id': slot_id, 'deadline': self.clock.now + wait,
                'operation': asdict(op),
            }
            return op

    def _binding(self, envelope, kind, op):
        if not self.trust.verifies(envelope, kind, op.owner, self.principal):
            return False
        body = envelope.get('body')
        return (isinstance(body, dict) and body.get('operation') == asdict(op)
                and body.get('eid') == op.identity)

    def _record(self, state, op):
        if state['boot'] != self.boot:
            return None
        return state['operations'].get(op.identity)

    def _active(self, state, record, op):
        if not record or record['phase'] not in ('AWAIT_GRANT', 'AWAIT_RESULT'):
            return False
        tick = self.clock.now
        if tick < state['last_tick']:
            record['phase'] = 'RETIRED'
            return False
        state['last_tick'] = tick
        if tick >= record['deadline'] or state['slots'][record['slot_id']] != op.identity:
            record['phase'] = 'RETIRED'
            return False
        return True

    def reserve(self, op, ticket, lease):
        if (not self._binding(ticket, 'ticket', op) or type(lease) is not int or lease <= 0):
            return None
        with self.store.update() as state:
            record = self._record(state, op)
            if not self._active(state, record, op) or record['phase'] != 'AWAIT_GRANT':
                return None
            if 'ticket' in record and (record['ticket'] != ticket or record['lease'] != lease):
                return None
            record.update(ticket=ticket, lease=lease)
            return command('reserve', op, ticket=ticket, lease=lease)

    def grant(self, op, grant):
        if not self._binding(grant, 'grant', op):
            return None
        body = grant['body']
        fields = ('boot', 'generation', 'issued', 'deadline')
        if not all(type(body.get(field)) is int for field in fields):
            return None
        if not (body['boot'] > 0 and body['generation'] > 0 and 0 <= body['issued'] < body['deadline']):
            return None
        with self.store.update() as state:
            record = self._record(state, op)
            if not self._active(state, record, op) or 'ticket' not in record:
                return None
            ticket = record['ticket']
            if (body.get('ticket_digest') != digest(ticket)
                    or body['boot'] != ticket['body'].get('boot')
                    or grant['key_id'] != ticket['key_id']
                    or body['deadline'] - body['issued'] > record['lease']
                    or ('grant' in record and record['grant'] != grant)):
                return None
            request = command('execute', op, grant=grant)
            record.update(phase='AWAIT_RESULT', grant=grant, execute_digest=digest(request))
            return request

    def retire(self, op):
        with self.store.update() as state:
            record = self._record(state, op)
            if not record or record['phase'] not in ('AWAIT_GRANT', 'AWAIT_RESULT', 'RETIRED'):
                return None
            record['phase'] = 'RETIRED'
            if 'grant' in record:
                return command('cancel', op, grant=record['grant'])
            if 'ticket' in record:
                return command('cancel', op, ticket=record['ticket'])
            return None

    def accept(self, op, envelope, *, before_commit=None, fault=None):
        # Validate a private snapshot so an interleaving cannot mutate verified bytes.
        try:
            envelope = json.loads(wire(envelope))
        except (TypeError, ValueError):
            return 'INVALID_AUTH_OR_BINDING'
        if not self._binding(envelope, 'result', op):
            return 'INVALID_AUTH_OR_BINDING'
        if before_commit:
            before_commit()
        body = envelope['body']
        with self.store.update() as state:
            record = self._record(state, op)
            if not record:
                return 'INACTIVE'
            if record['phase'] in ('ACCEPTED', 'DUPLICATE_EVIDENCE'):
                return 'DUPLICATE' if record['result_digest'] == digest(envelope) else 'CONFLICT'
            if not self._active(state, record, op) or record['phase'] != 'AWAIT_RESULT':
                return 'INACTIVE'
            if not self._matches_result(record, envelope):
                return 'INVALID_PROVENANCE'
            measurement = body['measurement']
            for entry in state['evidence']:
                prior = entry['envelope']['body']
                binding = prior['operation']
                if ((binding['run'], binding['owner'], binding['resource'], prior['measurement']['id'])
                        == (op.run, op.owner, op.resource, measurement['id'])):
                    if prior['content_digest'] != body['content_digest']:
                        return 'CONFLICT'
                    record.update(phase='DUPLICATE_EVIDENCE', result_digest=digest(envelope))
                    return 'DUPLICATE'

            record.update(phase='ACCEPTED', result_digest=digest(envelope))
            state['evidence'].append({'order': len(state['evidence']) + 1,
                                      'accepted_tick': state['last_tick'], 'investigator_boot': self.boot,
                                      'result_digest': digest(envelope), 'envelope': envelope})
            crash(fault, 'before_apply_commit')
        crash(fault, 'after_apply_commit')
        return 'ACCEPTED'

    @staticmethod
    def _matches_result(record, envelope):
        body = envelope['body']
        grant = record['grant']
        bounds = grant['body']
        if (envelope['key_id'] != grant['key_id']
                or body.get('boot') != bounds['boot']
                or body.get('generation') != bounds['generation']
                or body.get('grant_digest') != digest(grant)
                or body.get('execute_digest') != record['execute_digest']):
            return False
        dispatched, completed = body.get('dispatched'), body.get('completed')
        measurement = body.get('measurement')
        return (type(dispatched) is int and type(completed) is int
                and bounds['issued'] <= dispatched <= completed < bounds['deadline']
                and valid_measurement(measurement)
                and digest(measurement) == body.get('content_digest'))

    def posterior(self, run):
        """Toy two-state posterior derived solely from committed binary evidence."""
        odds = 0
        for entry in self.store.read()['evidence']:
            body = entry['envelope']['body']
            if body['operation']['run'] == run:
                odds += 1 if body['measurement']['value'] else -1
        if odds >= 0:
            return 1 / (1 + 3.0 ** -odds)
        ratio = 3.0 ** odds
        return ratio / (1 + ratio)


class SimulatedActuator:
    """Independent device state survives a simulated crash of the owner."""

    def __init__(self, measurement=None):
        self.invocations = []
        self.completions = []
        self.busy = False
        self.measurement = measurement

    def quiescent(self):
        return not self.busy

    def invoke(self, op, *, fault=None):
        if self.busy:
            raise RuntimeError('device busy')
        self.busy = True
        self.invocations.append(op.identity)
        crash(fault, 'during_invocation')
        measurement = self.measurement if self.measurement is not None else {
            'id': f'measurement-{len(self.invocations)}', 'value': 1,
        }
        self.completions.append(op.identity)
        self.busy = False
        return dict(measurement)


class MessageQueue:
    """Deterministic serialized queue. Test chooses delivery index or drops it."""

    def __init__(self):
        self.pending = []
        self.bytes_by_kind = {}

    def send(self, sender, recipient, message):
        encoded = wire(message)
        self.pending.append((sender, recipient, encoded))
        kind = message['kind']
        self.bytes_by_kind[kind] = self.bytes_by_kind.get(kind, 0) + len(encoded)

    def take(self, index=0):
        sender, recipient, encoded = self.pending.pop(index)
        return sender, recipient, json.loads(encoded)
