"""An investigator with durable public-key policy and evidence in one SQLite journal."""

from contextlib import contextmanager
from dataclasses import asdict
import sqlite3

from experiment_durability import Quarantined, open_checked
from experiment_protocol import Investigator, command, crash, digest
from owner_signatures import PublicOwnerKey, SignatureTrust, canonical_bytes, decode_json, key_id_valid


PROFILE = 'atomic-owner-trust-v1'


class PolicyUnavailable(RuntimeError):
    """The investigator cannot establish or commit a local trust decision."""


def _message_copy(message):
    try:
        return decode_json(canonical_bytes(message))
    except (TypeError, ValueError, RecursionError):
        return None


def _owner_id(owner):
    if type(owner) is not str or not owner:
        raise ValueError('nonempty owner identity required')
    owner.encode('utf-8')
    return owner


def _fingerprint(key):
    return digest(key.export())


class AtomicInvestigator(Investigator):
    """The local policy revision and evidence commit serialize on the same writer."""

    def __init__(self, path, principal, epoch, clock, *, create=False):
        self.principal, self.epoch, self.clock = principal, epoch, clock
        try:
            self.store = open_checked(path, [PROFILE, principal, epoch], {
                'profile': PROFILE, 'boot': 0, 'sequence': 0, 'operations': {},
                'slots': {}, 'evidence': [], 'last_tick': 0,
                'policy_revision': 0, 'keys': {}, 'owner_revocations': {},
            }, create=create)
        except Quarantined as error:
            raise PolicyUnavailable('cannot open investigator policy journal') from error
        with self._transaction() as state:
            self.boot = state['boot'] = state['boot'] + 1
            state['last_tick'] = clock.now
            for record in state['operations'].values():
                if record['phase'] in ('AWAIT_GRANT', 'AWAIT_RESULT'):
                    record['phase'] = 'RETIRED'

    @contextmanager
    def _transaction(self):
        try:
            with self.store.update() as state:
                if (state.get('profile') != PROFILE
                        or type(state.get('policy_revision')) is not int
                        or state['policy_revision'] < 0
                        or not isinstance(state.get('keys'), dict)
                        or not isinstance(state.get('owner_revocations'), dict)):
                    raise PolicyUnavailable('invalid or incompatible investigator policy')
                yield state
        except (sqlite3.Error, OSError, KeyError, TypeError, ValueError, IndexError) as error:
            raise PolicyUnavailable('cannot read or commit investigator policy journal') from error

    def _admin(self, state):
        if state['boot'] != self.boot:
            raise PolicyUnavailable('stale investigator cannot change trust policy')

    @staticmethod
    def _next_revision(state):
        state['policy_revision'] += 1
        return state['policy_revision']

    def enroll(self, key):
        """Install a public key through a trusted local administrative call."""
        if not isinstance(key, PublicOwnerKey):
            raise TypeError('expected an owner public key')
        _owner_id(key.owner)
        public = key.export()
        with self._transaction() as state:
            self._admin(state)
            if key.owner in state['owner_revocations']:
                raise PolicyUnavailable('owner identity is revoked')
            keys = state['keys'].setdefault(key.owner, {})
            current = keys.get(key.key_id)
            if current is not None:
                if current['revoked_revision'] is not None or current['public'] != public:
                    raise PolicyUnavailable('key identity cannot be reactivated or rebound')
                return state['policy_revision']
            if any(entry['public'] is not None
                   and entry['public']['public_key'] == public['public_key']
                   for entries in state['keys'].values() for entry in entries.values()):
                raise PolicyUnavailable('public key material already has an identity')
            revision = self._next_revision(state)
            keys[key.key_id] = dict(public=public, enrolled_revision=revision, revoked_revision=None)
            return revision

    def revoke_key(self, owner, key_id, *, fault=None):
        _owner_id(owner)
        if not key_id_valid(key_id):
            raise ValueError('invalid key ID')
        with self._transaction() as state:
            self._admin(state)
            keys = state['keys'].setdefault(owner, {})
            entry = keys.get(key_id)
            if entry is not None and entry['revoked_revision'] is not None:
                return entry['revoked_revision']
            revision = self._next_revision(state)
            if entry is None:
                entry = keys[key_id] = dict(public=None, enrolled_revision=None)
            entry['revoked_revision'] = revision
            crash(fault, 'before_revocation_commit')
        crash(fault, 'after_revocation_commit')
        return revision

    def revoke_owner(self, owner):
        """Refuse existing and future keys under this owner identity."""
        _owner_id(owner)
        with self._transaction() as state:
            self._admin(state)
            previous = state['owner_revocations'].get(owner)
            if previous is not None:
                return previous
            revision = self._next_revision(state)
            state['owner_revocations'][owner] = revision
            return revision

    def _verified_key(self, state, envelope, kind, op):
        if not isinstance(envelope, dict) or not key_id_valid(envelope.get('key_id')):
            return None
        if op.owner in state['owner_revocations']:
            return None
        entry = state['keys'].get(op.owner, {}).get(envelope['key_id'])
        if entry is None or entry['revoked_revision'] is not None:
            return None
        key = PublicOwnerKey.from_record(entry['public'])
        revision = entry['enrolled_revision']
        if ((key.owner, key.key_id) != (op.owner, envelope['key_id'])
                or type(revision) is not int or not 1 <= revision <= state['policy_revision']):
            raise PolicyUnavailable('inconsistent public key binding in investigator journal')
        if not SignatureTrust(key).verifies(envelope, kind, op.owner, self.principal):
            return None
        if envelope['body']['operation'] != asdict(op) or envelope['body']['eid'] != op.identity:
            return None
        return key

    def reserve(self, op, ticket, lease):
        if type(lease) is not int or lease <= 0:
            return None
        ticket = _message_copy(ticket)
        with self._transaction() as state:
            key = self._verified_key(state, ticket, 'ticket', op)
            record = self._record(state, op)
            if not key or not self._active(state, record, op) or record['phase'] != 'AWAIT_GRANT':
                return None
            if 'ticket' in record and (record['ticket'] != ticket or record['lease'] != lease):
                return None
            record.update(ticket=ticket, lease=lease, ticket_key_fingerprint=_fingerprint(key))
            return command('reserve', op, ticket=ticket, lease=lease)

    def grant(self, op, grant):
        grant = _message_copy(grant)
        with self._transaction() as state:
            key = self._verified_key(state, grant, 'grant', op)
            record = self._record(state, op)
            if not key or not self._active(state, record, op) or 'ticket' not in record:
                return None
            body = grant['body']
            ticket = record['ticket']
            fingerprint = _fingerprint(key)
            if (body['ticket_digest'] != digest(ticket)
                    or body['boot'] != ticket['body']['boot']
                    or grant['key_id'] != ticket['key_id']
                    or fingerprint != record['ticket_key_fingerprint']
                    or body['deadline'] - body['issued'] > record['lease']
                    or ('grant' in record and record['grant'] != grant)):
                return None
            request = command('execute', op, grant=grant)
            record.update(phase='AWAIT_RESULT', grant=grant, execute_digest=digest(request),
                          grant_key_fingerprint=fingerprint)
            return request

    def accept(self, op, envelope, *, before_commit=None, fault=None):
        envelope = _message_copy(envelope)
        if before_commit is not None:
            # An optional staging check deliberately carries no authority into acceptance.
            with self._transaction() as state:
                if not self._verified_key(state, envelope, 'result', op):
                    return 'INVALID_AUTH_OR_BINDING'
            before_commit()

        with self._transaction() as state:
            key = self._verified_key(state, envelope, 'result', op)
            if not key:
                return 'INVALID_AUTH_OR_BINDING'
            record = self._record(state, op)
            if not record or record['phase'] not in ('AWAIT_RESULT', 'ACCEPTED', 'DUPLICATE_EVIDENCE'):
                return 'INACTIVE'
            fingerprint = _fingerprint(key)
            if fingerprint != record['grant_key_fingerprint'] or not self._matches_result(record, envelope):
                return 'INVALID_PROVENANCE'
            result_digest = digest(envelope)
            if record['phase'] in ('ACCEPTED', 'DUPLICATE_EVIDENCE'):
                return 'DUPLICATE' if record['result_digest'] == result_digest else 'CONFLICT'
            if not self._active(state, record, op):
                return 'INACTIVE'

            body = envelope['body']
            for entry in state['evidence']:
                prior = entry['envelope']['body']
                if (prior['operation']['run'], prior['evidence_id']) == (op.run, body['evidence_id']):
                    if prior['content_digest'] != body['content_digest']:
                        return 'CONFLICT'
                    record.update(phase='DUPLICATE_EVIDENCE', result_digest=result_digest)
                    return 'DUPLICATE'

            record.update(phase='ACCEPTED', result_digest=result_digest)
            state['evidence'].append({
                'order': len(state['evidence']) + 1, 'accepted_tick': state['last_tick'],
                'investigator_boot': self.boot, 'policy_revision': state['policy_revision'],
                'grant_key_fingerprint': fingerprint, 'grant_digest': body['grant_digest'],
                'result_digest': result_digest, 'envelope': envelope,
            })
            crash(fault, 'before_apply_commit')
        crash(fault, 'after_apply_commit')
        return 'ACCEPTED'
