"""Bundled into the .plugin. Isolated, hash-checked DEX; no companion application."""
import base64
import hashlib
import sys
import tempfile
import types
from java.lang import Class, ClassLoader
from android.os import Bundle
from dalvik.system import DexClassLoader


class SummaryLoader:
    def __init__(self, context):
        payload = base64.b64decode(ENGINE_BASE64, validate=True)
        if hashlib.sha256(payload).hexdigest() != ENGINE_SHA256:
            raise RuntimeError("Повреждён встроенный движок сводки")
        root = os.path.join(str(context.getCodeCacheDir().getAbsolutePath()), "local_summary")
        os.makedirs(root, mode=0o700, exist_ok=True)
        path = os.path.join(root, ENGINE_SHA256 + ".jar")
        valid = False
        if os.path.isfile(path):
            with open(path, "rb") as existing:
                valid = hashlib.sha256(existing.read()).hexdigest() == ENGINE_SHA256
            valid = valid and not (os.stat(path).st_mode & 0o222)
        if not valid:
            fd, temporary = tempfile.mkstemp(prefix="summary-", dir=root)
            try:
                # Android 14+ requires read-only code before any bytes are written.
                os.fchmod(fd, 0o400)
                with os.fdopen(fd, "wb") as output:
                    output.write(payload)
                    output.flush()
                    os.fsync(output.fileno())
                os.replace(temporary, path)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
        registry = sys.modules.setdefault("_local_summary_dex_registry",
            types.ModuleType("_local_summary_dex_registry"))
        if not hasattr(registry, "loaders"):
            registry.loaders = {}
        self.loader = registry.loaders.get(ENGINE_SHA256)
        if self.loader is None:
            self.loader = DexClassLoader(path, root, None, ClassLoader.getSystemClassLoader().getParent())
            registry.loaders[ENGINE_SHA256] = self.loader
        cls = self.loader.loadClass("dev.local.summary.SummaryEngine")
        self.remote = cls.getMethod("connect", jarray(Class)([Context])).invoke(None, jarray(Object)([context]))

    def _send(self, kind, token="", path="", reply=None, detailed=False):
        message = Message.obtain()
        message.what, message.replyTo = kind, reply
        data = Bundle()
        data.putString("request_id", token)
        data.putString("path", path)
        data.putBoolean("detailed", detailed)
        message.setData(data)
        self.remote.send(message)

    def start(self, token, path, reply, detailed=False, probe=False):
        self._send(4 if probe else 1, token, path, reply, detailed)

    def cancel(self, token):
        self._send(2, token)

    def close(self):
        self._send(3)
