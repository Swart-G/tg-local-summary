#!/usr/bin/env python3
"""Deploy a named plugin through AyuGram's already enabled loopback development server."""
import argparse
import ast
import codecs
import json
from pathlib import Path
import socket
import subprocess
import time
import uuid


class DevClient:
    def __enter__(self):
        self.port = subprocess.check_output(["adb", "forward", "tcp:0", "tcp:42690"], text=True).strip()
        try:
            self.connection = socket.create_connection(("127.0.0.1", int(self.port)), timeout=10)
            self.connection.settimeout(30)
            self.buffer = ""
            self.utf8 = codecs.getincrementaldecoder("utf-8")()
            self.decoder = json.JSONDecoder()
            self.request("ping")
            return self
        except Exception:
            subprocess.run(["adb", "forward", "--remove", f"tcp:{self.port}"], check=False)
            raise

    def __exit__(self, *_):
        self.connection.close()
        subprocess.run(["adb", "forward", "--remove", f"tcp:{self.port}"], check=True)

    def request(self, command, **fields):
        key = str(uuid.uuid4())
        self.connection.sendall(json.dumps({"@": command, "#": key, **fields}, ensure_ascii=False).encode())
        while True:
            self.buffer = self.buffer.lstrip()
            try:
                result, end = self.decoder.raw_decode(self.buffer)
                self.buffer = self.buffer[end:]
                if result.get("#") == key:
                    if result.get("error"):
                        raise RuntimeError(str(result["error"]))
                    return result
            except json.JSONDecodeError:
                chunk = self.connection.recv(65536)
                if not chunk:
                    raise ConnectionError("AyuGram closed the connection")
                self.buffer += self.utf8.decode(chunk)
                if len(self.buffer) > 8_000_000:
                    raise RuntimeError("Development server response is too large")

    def wait(self, plugin_id, predicate):
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            state = self.request("get_plugins").get(plugin_id)
            if state and state.get("error"):
                raise RuntimeError(str(state["error"]))
            if predicate(state):
                return state
            time.sleep(0.5)
        raise TimeoutError(f"Plugin {plugin_id} did not reach the expected state")

    def install(self, source):
        metadata = {}
        for node in ast.parse(source).body:
            if isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id in ("__id__", "__version__"):
                        metadata[target.id] = ast.literal_eval(node.value)
        plugin_id, version = metadata["__id__"], metadata["__version__"]
        if self.request("get_plugins").get(plugin_id):
            self.request("disable_plugin", plugin_id=plugin_id)
            self.wait(plugin_id, lambda state: state and not state.get("enabled"))
        self.request("write_plugin", plugin_id=plugin_id, content=source)
        self.wait(plugin_id, lambda state: state and state.get("version") == version)
        self.request("enable_plugin", plugin_id=plugin_id)
        return {plugin_id: self.wait(plugin_id, lambda state: state and state.get("enabled") and state.get("version") == version)}

    def remove(self, plugin_id):
        if self.request("get_plugins").get(plugin_id):
            self.request("disable_plugin", plugin_id=plugin_id)
            self.wait(plugin_id, lambda state: state and not state.get("enabled"))
            self.request("remove_plugin", plugin_id=plugin_id)
            self.wait(plugin_id, lambda state: state is None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--install", type=Path)
    group.add_argument("--status", action="store_true")
    group.add_argument("--remove", action="store_true")
    parser.add_argument("--plugin-id", default="local_summary")
    args = parser.parse_args()
    with DevClient() as client:
        if args.install:
            source = args.install.read_text()
            if "SummaryLoader(" in source and "ENGINE_BASE64 = (" not in source:
                raise SystemExit("Source has no bundled engine. Install artifacts/local_summary.plugin.")
            print(json.dumps(client.install(source), ensure_ascii=False))
        elif args.remove:
            client.remove(args.plugin_id)
            print(json.dumps({args.plugin_id: "removed"}))
        else:
            print(json.dumps({args.plugin_id: client.request("get_plugins").get(args.plugin_id)}, ensure_ascii=False))
