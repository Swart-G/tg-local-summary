#!/usr/bin/env python3
"""Package a deterministic DEX archive and Python adapter into one installable .plugin."""
import base64
import hashlib
import io
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def bundle(source=None):
    apk = ROOT / "engine/build/outputs/apk/release/engine-release-unsigned.apk"
    inputs = [ROOT / "build.gradle.kts", ROOT / "settings.gradle.kts"]
    inputs += list((ROOT / "engine/src/main").rglob("*"))
    inputs += list((ROOT / "engine").glob("*.kts")) + list((ROOT / "engine").glob("*.pro"))
    if not apk.is_file() or any(p.is_file() and p.stat().st_mtime > apk.stat().st_mtime for p in inputs):
        raise SystemExit("DEX missing/stale. Run ./gradlew :engine:assembleRelease first.")
    archive = io.BytesIO()
    with zipfile.ZipFile(apk) as origin, zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as target:
        for name in sorted(origin.namelist()):
            if name.endswith(".dex") or name.startswith("META-INF/services/") or name.endswith(".properties"):
                info = zipfile.ZipInfo(name, (2026, 1, 1, 0, 0, 0))
                info.compress_type = zipfile.ZIP_DEFLATED
                target.writestr(info, origin.read(name))
    payload = archive.getvalue()
    encoded = base64.b64encode(payload).decode("ascii")
    adapter = source if source is not None else (ROOT / "plugin/local_summary.plugin").read_text()
    # Keep metadata at the top for the client's plugin installer.
    marker = "import json\n"
    adapter = adapter.replace(marker, (ROOT / "plugin/history.py").read_text() + "\n\n" + (ROOT / "plugin/storage.py").read_text() + "\n\n" + marker, 1)
    adapter += "\n\n" + (ROOT / "plugin/loader.py").read_text()
    adapter += "\nENGINE_SHA256 = " + repr(hashlib.sha256(payload).hexdigest()) + "\nENGINE_BASE64 = (\n"
    adapter += "\n".join(repr(encoded[i:i + 120]) for i in range(0, len(encoded), 120)) + "\n)\n"
    compile(adapter, "local_summary.plugin", "exec")
    return adapter


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--probe", action="store_true", help="Build the temporary synthetic phone suite")
    parser.add_argument("--live-probe", action="store_true", help="Test last 100 messages headlessly in the currently open chat")
    parser.add_argument("--unread-probe", action="store_true", help="Test the captured unread range of the currently open chat")
    parser.add_argument("--ui-probe", choices=["menu", "history", "cleanup"], help="Synthetic native UI/archive test")
    args = parser.parse_args()
    output = ROOT / ("artifacts/local_summary_ui_probe.plugin" if args.ui_probe else
                    "artifacts/local_summary_live_probe.plugin" if args.live_probe or args.unread_probe else
                    "artifacts/local_summary_probe.plugin" if args.probe else "artifacts/local_summary.plugin")
    output.parent.mkdir(exist_ok=True)
    source = (ROOT / "tools/device_probe.plugin").read_text() if args.probe else None
    if args.live_probe or args.unread_probe:
        source = (ROOT / "plugin/local_summary.plugin").read_text()
        source = source.replace('__id__ = "local_summary"', '__id__ = "local_summary_live_probe"')
        source = source.replace('__name__ = "Локальная сводка"', '__name__ = "Local summary live adapter test"')
        source = source.replace("class LocalSummaryPlugin(BasePlugin):", "class SummaryAdapter:")
        source += "\n\nLIVE_MODE = " + repr("unread" if args.unread_probe else "latest") + "\n"
        source += (ROOT / "tools/live_probe.py").read_text()
    if args.ui_probe:
        source = (ROOT / "plugin/local_summary.plugin").read_text()
        source = source.replace('__id__ = "local_summary"', '__id__ = "local_summary_ui_probe"')
        source = source.replace('__name__ = "Локальная сводка"', '__name__ = "Summary UI test"')
        source = source.replace("class LocalSummaryPlugin(BasePlugin):", "class SummaryAdapter:")
        source += "\n\nUI_MODE = " + repr(args.ui_probe) + "\n"
        source += (ROOT / "tools/ui_probe.py").read_text()
    output.write_text(bundle(source))
    digest = hashlib.sha256(output.read_bytes()).hexdigest()
    output.with_suffix(".plugin.sha256").write_text(f"{digest}  {output.name}\n")
    print(f"{output}: {output.stat().st_size:,} bytes; sha256={digest}")
