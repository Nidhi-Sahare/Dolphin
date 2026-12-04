"""SQLite evidence versions and append-only decisions for the synthetic transfer demo."""
from contextlib import contextmanager
import json
from pathlib import Path
import sqlite3


APPLICATION_ID = 0x53574D31
TARGET = "reply:target_pilot"
SCHEMA = (
    """CREATE TABLE scopes (
        name TEXT PRIMARY KEY, revision INTEGER NOT NULL,
        template TEXT NOT NULL, configuration TEXT NOT NULL
    )""",
    """CREATE TABLE evidence_versions (
        id INTEGER PRIMARY KEY, scope TEXT NOT NULL REFERENCES scopes(name),
        slot TEXT NOT NULL, revision INTEGER NOT NULL, payload TEXT NOT NULL,
        reason TEXT NOT NULL, UNIQUE(scope, slot, revision)
    )""",
    """CREATE TABLE cases (
        name TEXT PRIMARY KEY, scope TEXT NOT NULL REFERENCES scopes(name),
        stage TEXT NOT NULL CHECK (stage IN ('initial', 'target')),
        desired_revision INTEGER NOT NULL, current_decision INTEGER REFERENCES decisions(id)
    )""",
    """CREATE TABLE decisions (
        id INTEGER PRIMARY KEY, case_name TEXT NOT NULL REFERENCES cases(name),
        revision INTEGER NOT NULL, predecessor INTEGER REFERENCES decisions(id),
        inputs TEXT NOT NULL, result TEXT NOT NULL, explanation TEXT NOT NULL,
        UNIQUE(case_name, revision)
    )""",
    """CREATE TABLE jobs (
        case_name TEXT NOT NULL REFERENCES cases(name), revision INTEGER NOT NULL,
        status TEXT NOT NULL CHECK (status IN ('pending', 'done', 'superseded')),
        attempts INTEGER NOT NULL DEFAULT 0, last_error TEXT,
        PRIMARY KEY(case_name, revision)
    )""",
)
DECISION_GUARDS = tuple(
    f"""CREATE TRIGGER IF NOT EXISTS decisions_no_{operation.lower()}
        BEFORE {operation} ON decisions
        BEGIN SELECT RAISE(ABORT, 'decision records are append-only'); END"""
    for operation in ("UPDATE", "DELETE")
)


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


class UnknownCase(ValueError):
    """The requested case is absent from the configured store."""


class StructuralEvidenceStore:
    def __init__(self, path, *, create=False):
        self.path = Path(path).resolve()
        if create:
            # Never initialize a pre-existing file, including another SQLite profile.
            try:
                self.path.touch(exist_ok=False)
            except FileExistsError:
                pass
            else:
                with self._connect(check_profile=False) as db:
                    for statement in SCHEMA:
                        db.execute(statement)
                    for statement in DECISION_GUARDS:
                        db.execute(statement)
                    db.execute(f"PRAGMA application_id = {APPLICATION_ID}")
        with self._connect():
            pass

    @contextmanager
    def _connect(self, *, write=False, check_profile=True):
        mode = "rw" if write or not check_profile else "ro"
        db = sqlite3.connect(self.path.as_uri() + "?mode=" + mode, uri=True, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            if check_profile and db.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
                raise ValueError("not a SwarmMind structural evidence store")
            db.execute("PRAGMA foreign_keys = ON")
            db.execute("PRAGMA recursive_triggers = ON")
            db.execute("BEGIN IMMEDIATE" if mode == "rw" else "BEGIN")
            if write and check_profile:
                # Older stores gain the same guards on their next authorized write.
                for statement in DECISION_GUARDS:
                    db.execute(statement)
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _case(db, name):
        row = db.execute("SELECT * FROM cases WHERE name = ?", (name,)).fetchone()
        if row is None:
            raise UnknownCase(f"unknown case: {name}")
        return row

    def add_case(self, name, scope, stage, template, configuration, observations):
        if not name.strip() or not scope.strip():
            raise ValueError("case and scope names must be nonempty")
        if stage not in ("initial", "target"):
            raise ValueError("unknown replay stage")
        with self._connect(write=True) as db:
            existing = db.execute("SELECT revision FROM scopes WHERE name = ?", (scope,)).fetchone()
            if existing is None:
                revision = 1
                db.execute("INSERT INTO scopes VALUES (?, ?, ?, ?)",
                           (scope, revision, encode(template), encode(configuration)))
                db.executemany("""INSERT INTO evidence_versions(scope, slot, revision, payload, reason)
                                   VALUES (?, ?, ?, ?, 'Synthetic fixture baseline')""",
                               ((scope, slot, revision, encode(payload)) for slot, payload in observations.items()))
            else:
                revision = existing["revision"]
            db.execute("INSERT INTO cases(name, scope, stage, desired_revision) VALUES (?, ?, ?, ?)",
                       (name, scope, stage, revision))
            db.execute("INSERT INTO jobs(case_name, revision, status) VALUES (?, ?, 'pending')", (name, revision))

    def correct_target(self, name, change, reason):
        """Version one already revealed pilot and enqueue all dependent case decisions atomically."""
        if not reason.strip():
            raise ValueError("correction reason is required")
        with self._connect(write=True) as db:
            case = self._case(db, name)
            previous = db.execute("SELECT result FROM decisions WHERE id = ?", (case["current_decision"],)).fetchone()
            if (case["stage"] != "target" or previous is None
                    or json.loads(previous["result"])["target"]["observation"] is None):
                raise ValueError("correction requires an already revealed target observation")
            scope = case["scope"]
            latest = db.execute("SELECT * FROM scopes WHERE name = ?", (scope,)).fetchone()
            target = db.execute("""SELECT payload FROM evidence_versions WHERE scope = ? AND slot = ?
                                   ORDER BY revision DESC LIMIT 1""", (scope, TARGET)).fetchone()
            old = json.loads(target["payload"])
            payload = encode(change(old))
            if payload == target["payload"]:
                return latest["revision"]
            revision = latest["revision"] + 1
            db.execute("INSERT INTO evidence_versions(scope, slot, revision, payload, reason) VALUES (?, ?, ?, ?, ?)",
                       (scope, TARGET, revision, payload, reason))
            db.execute("UPDATE scopes SET revision = ? WHERE name = ?", (revision, scope))
            # Target cases read this slot. Initial cases never read it, even in the same scope.
            db.execute("""UPDATE jobs SET status = 'superseded' WHERE status = 'pending' AND case_name IN
                          (SELECT name FROM cases WHERE scope = ? AND stage = 'target')""", (scope,))
            db.execute("UPDATE cases SET desired_revision = ? WHERE scope = ? AND stage = 'target'", (revision, scope))
            db.execute("""INSERT INTO jobs(case_name, revision, status)
                          SELECT name, ?, 'pending' FROM cases WHERE scope = ? AND stage = 'target'""",
                       (revision, scope))
            return revision

    def begin_job(self, name):
        with self._connect(write=True) as db:
            case = self._case(db, name)
            revision = case["desired_revision"]
            updated = db.execute("""UPDATE jobs SET attempts = attempts + 1
                                    WHERE case_name = ? AND revision = ? AND status = 'pending'""", (name, revision))
            if not updated.rowcount:
                return None
            scope = db.execute("SELECT * FROM scopes WHERE name = ?", (case["scope"],)).fetchone()
            versions = db.execute("""SELECT id, slot, revision, payload, reason FROM evidence_versions AS e
                                     WHERE scope = ? AND revision <= ? AND (slot != ? OR ? = 'target')
                                     AND revision = (SELECT MAX(revision) FROM evidence_versions
                                         WHERE scope = e.scope AND slot = e.slot AND revision <= ?)
                                     ORDER BY slot""", (case["scope"], revision, TARGET, case["stage"], revision))
            prior = db.execute("SELECT inputs, result FROM decisions WHERE id = ?", (case["current_decision"],)).fetchone()
            return dict(case=dict(case), template=json.loads(scope["template"]),
                        configuration=json.loads(scope["configuration"]),
                        versions=[{**row, "payload": json.loads(row["payload"])} for row in versions],
                        previous=dict(prior) if prior else None)

    def publish(self, job, inputs, result, explanation):
        with self._connect(write=True) as db:
            prior = job["case"]
            case = self._case(db, prior["name"])
            revision = prior["desired_revision"]
            if case["desired_revision"] != revision or case["current_decision"] != prior["current_decision"]:
                return False
            cursor = db.execute("""INSERT INTO decisions(case_name, revision, predecessor, inputs, result, explanation)
                                   VALUES (?, ?, ?, ?, ?, ?)""",
                                (case["name"], revision, prior["current_decision"],
                                 encode(inputs), encode(result), encode(explanation)))
            db.execute("UPDATE cases SET current_decision = ? WHERE name = ?", (cursor.lastrowid, case["name"]))
            db.execute("""UPDATE jobs SET status = 'done', last_error = NULL
                          WHERE case_name = ? AND revision = ?""", (case["name"], revision))
            return True

    def record_error(self, job, error):
        case = job["case"]
        with self._connect(write=True) as db:
            db.execute("""UPDATE jobs SET last_error = ? WHERE case_name = ? AND revision = ? AND status = 'pending'""",
                       (error, case["name"], case["desired_revision"]))

    @staticmethod
    def _decision(row):
        return {**row, **{key: json.loads(row[key]) for key in ("inputs", "result", "explanation")}}

    def _decisions(self, db, name):
        rows = db.execute("SELECT * FROM decisions WHERE case_name = ? ORDER BY revision", (name,))
        return [self._decision(row) for row in rows]

    def list_decisions(self, name):
        with self._connect() as db:
            self._case(db, name)
            return self._decisions(db, name)

    def select_decision(self, name, decision_id):
        with self._connect() as db:
            self._case(db, name)
            row = db.execute("SELECT * FROM decisions WHERE case_name = ? AND id = ?", (name, decision_id)).fetchone()
            return self._decision(row) if row else None

    def history(self, name):
        with self._connect() as db:
            case = self._case(db, name)
            history = self._decisions(db, name)
            job = db.execute("SELECT * FROM jobs WHERE case_name = ? AND revision = ?",
                             (name, case["desired_revision"])).fetchone()
            corrections = []
            if case["stage"] == "target":
                pilot_versions = db.execute("""SELECT id, revision, reason, payload FROM evidence_versions
                                               WHERE scope = ? AND slot = ? AND revision <= ?
                                               ORDER BY revision""", (case["scope"], TARGET, case["desired_revision"]))
                previous = None
                for version in pilot_versions:
                    pilot = json.loads(version["payload"])["reading"][1]
                    if previous is not None:
                        corrections.append(dict(
                            evidence_id=version["id"], revision=version["revision"], reason=version["reason"],
                            acquisition=pilot["acquisition"], previous_evidence_id=previous["id"],
                            previous_after_mm=previous["after_mm"], after_mm=pilot["after_mm"],
                        ))
                    previous = dict(id=version["id"], after_mm=pilot["after_mm"])
            return dict(case=dict(case), status="pending_reassessment" if job["status"] == "pending" else "current",
                        job=dict(job), decisions=history, corrections=corrections)
