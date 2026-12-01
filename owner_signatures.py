"""Opt-in owner-specific signing for the isolated lifecycle and durability profiles."""

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
from tempfile import mkstemp
from types import MappingProxyType

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from experiment_durability import DurableOwner
from experiment_protocol import Operation, digest, valid_measurement


VERSION = 2
ALGORITHM = 'Ed25519'
KEY_ID = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}')
ENVELOPE_FIELDS = {'version', 'algorithm', 'kind', 'owner', 'recipient', 'key_id', 'body'}
BINDING_FIELDS = {'operation', 'eid', 'boot'}
BODY_FIELDS = {
    'ticket': BINDING_FIELDS | {'deadline'},
    'grant': BINDING_FIELDS | {'ticket_digest', 'generation', 'issued', 'deadline'},
    'result': BINDING_FIELDS | {'generation', 'grant_digest', 'execute_digest', 'dispatched',
                                'completed', 'measurement', 'content_digest', 'evidence_id'},
}


class KeyUnavailable(RuntimeError):
    """The registered owner key cannot safely be loaded or used."""


def key_id_valid(value):
    return isinstance(value, str) and KEY_ID.fullmatch(value) is not None


def canonical_bytes(value):
    """Compact sorted UTF-8 JSON over one unambiguous JSON subset."""
    def validate(node):
        kind = type(node)
        if kind is dict:
            for key, val in node.items():
                if type(key) is not str:
                    raise ValueError('JSON object keys must be strings')
                validate(val)
        elif kind is list:
            for val in node:
                validate(val)
        elif kind not in (type(None), bool, int, str):
            raise ValueError('unsupported signed JSON scalar or container')

    validate(value)
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf-8')


def _unique_object(pairs):
    result = {}
    for key, val in pairs:
        if key in result:
            raise ValueError('duplicate JSON member')
        result[key] = val
    return result


def decode_json(raw):
    value = json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_object)
    canonical_bytes(value)
    return value


def _digest(value):
    # SHA-256 is used only to name a canonical protocol object, not to sign it.
    return sha256(canonical_bytes(value)).hexdigest()


def evidence_identity(operation, measurement):
    return _digest(['swarmmind/evidence/v2', operation['owner'],
                    operation['resource'], measurement['id']])


def _binding(kind, owner, recipient, body):
    if type(body) is not dict or set(body) != BODY_FIELDS[kind]:
        return False
    op = Operation(**body['operation'])
    if (op.owner, op.investigator, op.identity) != (owner, recipient, body['eid']):
        return False
    if (type(op.sequence) is not int or op.sequence < 1
            or not all(type(value) is str and value for field, value in asdict(op).items()
                       if field != 'sequence')):
        return False
    if type(body['boot']) is not int or body['boot'] < 1:
        return False
    if kind in ('grant', 'result') and (type(body['generation']) is not int
                                        or body['generation'] < 1):
        return False
    if kind == 'ticket':
        return type(body['deadline']) is int and body['deadline'] >= 0
    if kind == 'grant':
        _hex(body['ticket_digest'], 32)
        return (type(body['issued']) is int and type(body['deadline']) is int
                and 0 <= body['issued'] < body['deadline'])
    if kind == 'result':
        _hex(body['grant_digest'], 32)
        _hex(body['execute_digest'], 32)
        if (type(body['dispatched']) is not int or type(body['completed']) is not int
                or not 0 <= body['dispatched'] <= body['completed']):
            return False
        measurement = body['measurement']
        if not valid_measurement(measurement):
            return False
        if (body['evidence_id'] != evidence_identity(body['operation'], measurement)
                or body['content_digest'] != digest(measurement)):
            return False
    return True


def _hex(value, length):
    if type(value) is not str or len(value) != length * 2:
        raise ValueError('invalid hex length')
    decoded = bytes.fromhex(value)
    if len(decoded) != length or decoded.hex() != value:
        raise ValueError('noncanonical hex')
    return decoded


@dataclass(frozen=True)
class PublicOwnerKey:
    owner: str
    key_id: str
    raw: bytes

    def __post_init__(self):
        if type(self.owner) is not str or not self.owner or not key_id_valid(self.key_id):
            raise ValueError('invalid public key identity')
        if type(self.raw) is not bytes or len(self.raw) != 32:
            raise ValueError('invalid Ed25519 public key')

    def export(self):
        return {'algorithm': ALGORITHM, 'owner': self.owner, 'key_id': self.key_id,
                'public_key': self.raw.hex()}

    @classmethod
    def from_record(cls, record):
        if (not isinstance(record, dict)
                or set(record) != {'algorithm', 'owner', 'key_id', 'public_key'}
                or record['algorithm'] != ALGORITHM):
            raise ValueError('invalid public key record')
        return cls(record['owner'], record['key_id'], _hex(record['public_key'], 32))


class SignatureTrust:
    """Verifier interface for Investigator. Contains only pinned public keys."""

    def __init__(self, *keys):
        bindings, seen_material = {}, set()
        for key in keys:
            if not isinstance(key, PublicOwnerKey):
                raise TypeError('expected public owner key')
            identity = (key.owner, key.key_id)
            if identity in bindings or key.raw in seen_material:
                raise ValueError('duplicate key binding or public key material')
            bindings[identity] = key
            seen_material.add(key.raw)
        self.keys = MappingProxyType(bindings)

    def verifies(self, envelope, kind, owner, recipient):
        try:
            if type(envelope) is not dict or set(envelope) != ENVELOPE_FIELDS | {'signature'}:
                return False
            if (kind not in BODY_FIELDS or type(envelope['version']) is not int
                    or (envelope['version'], envelope['algorithm'], envelope['kind'],
                        envelope['owner'], envelope['recipient'])
                    != (VERSION, ALGORITHM, kind, owner, recipient)):
                return False
            key = self.keys[(owner, envelope['key_id'])]
            payload = {field: envelope[field] for field in ENVELOPE_FIELDS}
            if not _binding(kind, owner, recipient, payload['body']):
                return False
            Ed25519PublicKey.from_public_bytes(key.raw).verify(
                _hex(envelope['signature'], 64), canonical_bytes(payload))
            return True
        except (InvalidSignature, KeyError, TypeError, ValueError, AttributeError, RecursionError):
            return False


class OwnerKeyStore:
    """Owner-local private files with explicit provisioning and atomic key selection."""

    def __init__(self, root, owner):
        if type(owner) is not str or not owner:
            raise ValueError('nonempty owner identity required')
        owner.encode('utf-8')
        self.root = Path(root)
        self.owner = owner

    @classmethod
    def provision(cls, root, owner, key_id):
        if not key_id_valid(key_id):
            raise ValueError('invalid initial key ID')
        store = cls(root, owner)
        try:
            store.root.mkdir(mode=0o700)
            with store._lock() as directory_fd:
                public = store._new_private(key_id)
                store._persist_registry({'owner': owner, 'active': key_id,
                                         'keys': {key_id: public.raw.hex()}}, directory_fd)
        except OSError as error:
            raise KeyUnavailable('owner provisioning failed') from error
        return store

    @contextmanager
    def _lock(self):
        fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            if info.st_uid != os.geteuid() or info.st_mode & 0o077:
                raise KeyUnavailable('unsafe owner key directory permissions')
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield fd
        finally:
            os.close(fd)

    def _read_private_file(self, name, limit):
        fd = os.open(self.root / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, 'rb') as stream:
            info = os.fstat(stream.fileno())
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or info.st_mode & 0o077):
                raise KeyUnavailable('unsafe owner key or registry permissions')
            raw = stream.read(limit + 1)
        if len(raw) > limit:
            raise KeyUnavailable('owner key or registry exceeds size limit')
        return raw

    def _registry(self):
        state = decode_json(self._read_private_file('registry.json', 65_536))
        if (not isinstance(state, dict) or set(state) != {'owner', 'active', 'keys'}
                or state['owner'] != self.owner or not isinstance(state['keys'], dict)
                or not key_id_valid(state['active']) or state['active'] not in state['keys']):
            raise KeyUnavailable('invalid owner key registry')
        materials = set()
        for key_id, raw in state['keys'].items():
            key = PublicOwnerKey(self.owner, key_id, _hex(raw, 32))
            if key.raw in materials:
                raise KeyUnavailable('public key material has more than one ID')
            materials.add(key.raw)
        return state

    def _new_private(self, key_id):
        private = Ed25519PrivateKey.generate()
        path = self.root / f'key-{key_id}.key'
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(private.private_bytes_raw())
            stream.flush()
            os.fsync(stream.fileno())
        return PublicOwnerKey(self.owner, key_id, private.public_key().public_bytes_raw())

    def _persist_registry(self, state, directory_fd):
        payload = canonical_bytes(state)
        if len(payload) > 65_536:
            raise KeyUnavailable('owner registry exceeds size limit')
        # Make the new private file entry durable before publishing its key ID.
        os.fsync(directory_fd)
        fd, name = mkstemp(prefix='.registry-', dir=self.root)
        path = Path(name)
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(path, self.root / 'registry.json')
            os.fsync(directory_fd)
        finally:
            path.unlink(missing_ok=True)

    def _registered_private(self, state):
        key_id = state['active']
        raw = self._read_private_file(f'key-{key_id}.key', 32)
        private = Ed25519PrivateKey.from_private_bytes(raw)
        if private.public_key().public_bytes_raw().hex() != state['keys'][key_id]:
            raise KeyUnavailable('private key does not match registered public identity')
        return private

    def rotate(self, key_id):
        if not key_id_valid(key_id):
            raise ValueError('invalid replacement key ID')
        try:
            with self._lock() as directory_fd:
                state = self._registry()
                self._registered_private(state)
                if key_id in state['keys']:
                    raise KeyUnavailable('key ID is already registered')
                public = self._new_private(key_id)
                state['keys'][key_id] = public.raw.hex()
                state['active'] = key_id
                self._persist_registry(state, directory_fd)
                return public
        except (OSError, ValueError, TypeError) as error:
            raise KeyUnavailable('owner key rotation failed') from error

    def public_key(self, key_id=None):
        try:
            with self._lock():
                state = self._registry()
                selected = state['active'] if key_id is None else key_id
                return PublicOwnerKey(self.owner, selected, _hex(state['keys'][selected], 32))
        except (OSError, KeyError, ValueError, TypeError) as error:
            raise KeyUnavailable('registered public key unavailable') from error

    def _selected_private(self, expected):
        state = self._registry()
        if expected is not None and state['active'] != expected:
            raise KeyUnavailable('owner key selection changed; restart owner')
        return state['active'], self._registered_private(state)

    def _load(self, expected=None):
        try:
            with self._lock():
                return self._selected_private(expected)
        except (OSError, ValueError, TypeError) as error:
            raise KeyUnavailable('registered private key unavailable') from error

    def _sign(self, key_id, payload):
        try:
            with self._lock():
                _, private = self._selected_private(key_id)
                return private.sign(payload)
        except (OSError, ValueError, TypeError) as error:
            raise KeyUnavailable('registered private key unavailable') from error

    def credential(self):
        key_id, _ = self._load()
        return _OwnerSigningCredential(self, key_id)


@dataclass(frozen=True)
class _OwnerSigningCredential:
    store: OwnerKeyStore
    key_id: str

    @property
    def owner(self):
        return self.store.owner

    def sign(self, kind, recipient, body):
        if kind not in BODY_FIELDS:
            raise ValueError('unsupported signed envelope kind')
        body = dict(body)
        if kind == 'result':
            body['evidence_id'] = evidence_identity(body['operation'], body['measurement'])
        if not _binding(kind, self.owner, recipient, body):
            raise ValueError('invalid owner message binding')
        payload = {'version': VERSION, 'algorithm': ALGORITHM, 'kind': kind,
                   'owner': self.owner, 'recipient': recipient, 'key_id': self.key_id, 'body': body}
        return dict(payload, signature=self.store._sign(self.key_id, canonical_bytes(payload)).hex())


class SignatureOwner(DurableOwner):
    """Pick a registered key for one owner boot; reuse the existing durable lifecycle."""

    def __init__(self, path, keys, resource, clock, actuator, permits, authority, **options):
        super().__init__(path, keys.credential(), resource, clock, actuator, permits,
                         authority, **options)

    def handle(self, sender, request, *, fault=None):
        self.signer.store._load(self.signer.key_id)
        return super().handle(sender, request, fault=fault)
