"""Private, atomic summary archive. No Android dependencies or automatic eviction."""
import hashlib
import json
import os
import re
import tempfile
import time
import uuid


class SummaryStore:
    SCHEMA = 1
    MAX_BYTES = 2 * 1024 * 1024

    def __init__(self, root):
        self.root = os.path.abspath(root)

    def _directory(self, key):
        if len(key) != 4 or any(type(value) is not int for value in key):
            raise ValueError("Invalid summary scope")
        scope = hashlib.sha256(json.dumps(list(key)).encode()).hexdigest()
        return os.path.join(self.root, scope)

    def _path(self, key, identity):
        if not isinstance(identity, str) or not re.fullmatch(r"[0-9a-f]{32}", identity):
            raise ValueError("Invalid summary ID")
        return os.path.join(self._directory(key), identity + ".json")

    def save(self, result):
        record = dict(result, schema=self.SCHEMA,
                      id=result.get("id") or uuid.uuid4().hex,
                      created=result.get("created") or time.time())
        path = self._path(record["key"], record["id"])
        payload = json.dumps(record, ensure_ascii=False).encode("utf-8")
        if len(payload) > self.MAX_BYTES:
            raise ValueError("Summary too large")
        directory = os.path.dirname(path)
        os.makedirs(directory, mode=0o700, exist_ok=True)
        os.chmod(directory, 0o700)
        descriptor, temporary = tempfile.mkstemp(prefix=".writing-", dir=directory)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return self.load(record["key"], record["id"])

    def load(self, key, identity):
        with open(self._path(key, identity), "rb") as stream:
            payload = stream.read(self.MAX_BYTES + 1)
        if len(payload) > self.MAX_BYTES:
            raise ValueError("Summary too large")
        record = json.loads(payload)
        if (record.get("schema") != self.SCHEMA or record.get("id") != identity
                or record.get("key") != list(key)
                or not isinstance(record.get("text"), str)
                or not isinstance(record.get("title"), str)
                or not isinstance(record.get("created"), (int, float))
                or not isinstance(record.get("sources"), dict)):
            raise ValueError("Invalid summary")
        record["key"] = tuple(record["key"])
        record["sources"] = {int(mid): str(label) for mid, label in record["sources"].items()}
        return record

    def list(self, key):
        directory = self._directory(key)
        if not os.path.isdir(directory):
            return [], 0
        records, damaged = [], 0
        for name in os.listdir(directory):
            if not re.fullmatch(r"[0-9a-f]{32}\.json", name):
                continue
            try:
                record = self.load(key, name[:-5])
                # History retains metadata, not the full text of every saved summary.
                records.append({field: record[field] for field in
                    ("id", "title", "created", "key", "count", "detailed") if field in record})
            except (OSError, ValueError, TypeError, KeyError, OverflowError):
                damaged += 1
        records.sort(key=lambda item: (item["created"], item["id"]), reverse=True)
        return records, damaged

    def delete(self, key, identity):
        try:
            os.unlink(self._path(key, identity))
        except FileNotFoundError:
            pass
