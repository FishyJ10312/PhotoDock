"""Isolated, read-only Sony SDK adapter for explicitly requested verification.

Import and available() never enumerate or connect to a camera. Credentials are
sent to the short-lived native helper through stdin; they are not persisted.
"""
from __future__ import annotations

import hashlib
import ipaddress
import json
import os
from pathlib import Path
import signal
import subprocess
import threading
import time
from typing import Any


class SonySDKError(RuntimeError):
    def __init__(self, message: str, code: str = "sdk_error", details: dict | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}


SDKError = SonySDKError


class SonyBackend:
    def __init__(self, helper: Path | str | None = None, runtime: Path | str | None = None):
        sdk = Path(__file__).resolve().parent / "sdk"
        self.helper = Path(helper) if helper is not None else sdk / "build" / "photodock_sony_readonly"
        self.runtime = Path(runtime) if runtime is not None else sdk / "build"
        self._health_key = None
        self._health_result = None
        self._health_lock = threading.Lock()

    def available(self) -> dict:
        """Load/version probe only; intentionally no Init/EnumCameraObjects."""
        files = [self.helper, self.runtime / "libCr_Core.dylib"]
        key = [(str(self.runtime), self.runtime.is_dir())]
        for path in files:
            try:
                stat = path.stat()
                key.append((str(path), stat.st_mtime_ns, stat.st_size))
            except OSError:
                key.append((str(path), None, None))
        key = tuple(key)
        with self._health_lock:
            if self._health_result is not None and key == self._health_key:
                return dict(self._health_result)
            result = self._health_probe()
            self._health_key, self._health_result = key, dict(result)
            return result

    def _health_probe(self) -> dict:
        installed = self.helper.is_file() and self.runtime.is_dir()
        result = {"available": False, "installed": installed, "hardware_verified": False,
                  "supported_models": ["ILCE-7M5"], "readonly": True}
        if not installed:
            return {**result, "status": "not_installed", "message": "本机索尼 SDK 验证组件尚未构建"}
        try:
            health = self._run({"action": "health"}, timeout=15)
            if health.get("device_access") is not False or health.get("protocol") != 1:
                raise SonySDKError("Unsupported helper protocol", "protocol_error")
            version = int(health["sdk_version"])
            return {**result, "available": True, "status": "ready", "sdk_version": version,
                    "sdk_version_text": f"{version >> 24}.{(version >> 16) & 255:02d}.{(version >> 8) & 255:02d}",
                    "message": "索尼 SDK 验证组件已就绪，等待用户主动连接相机"}
        except (SonySDKError, KeyError, TypeError, ValueError):
            return {**result, "status": "load_failed", "message": "索尼 SDK 组件加载失败，请重新构建本机组件"}

    def discover(self, cancel_event: threading.Event | None = None) -> list[dict]:
        devices = self._run({"action": "discover"}, timeout=45, cancel_event=cancel_event)
        if not isinstance(devices, list):
            raise SonySDKError("Invalid discovery result", "protocol_error")
        for device in devices:
            if not isinstance(device, dict) or not isinstance(device.get("id"), str) or device.get("model") != "ILCE-7M5":
                raise SonySDKError("Invalid discovery result", "protocol_error")
        return devices

    @staticmethod
    def _device_id(device_id: str) -> str:
        if not isinstance(device_id, str) or len(device_id) > 2048:
            raise SonySDKError("Choose a camera or enter its IP address", "invalid_device")
        if device_id.startswith("wifi:"):
            try:
                address = ipaddress.IPv4Address(device_id[5:])
                if address.is_unspecified or address.is_multicast or address.is_loopback or int(address) == 0xFFFFFFFF:
                    raise ValueError("not a camera address")
            except ValueError:
                raise SonySDKError("Enter a valid camera IPv4 address", "invalid_address") from None
            return f"wifi:{address}"
        if device_id.startswith("usb:") and device_id[4:]:
            return device_id
        raise SonySDKError("Choose a discovered USB camera or enter its Wi-Fi IP address", "invalid_device")

    @staticmethod
    def _auth(auth: dict | None) -> dict:
        values = auth or {}
        if not isinstance(values, dict):
            raise SonySDKError("Invalid camera authentication", "invalid_authentication")
        result = {}
        for key in ("username", "password", "fingerprint"):
            value = values.get(key, "")
            if not isinstance(value, str) or len(value) > 4096 or "\x00" in value:
                raise SonySDKError("Invalid camera authentication", "invalid_authentication")
            result[key] = value
        return result

    def scan(self, device_id: str, auth: dict | None = None,
             cancel_event: threading.Event | None = None) -> list[dict]:
        entries = self._run({"action": "scan", "device_id": self._device_id(device_id), "auth": self._auth(auth)},
                            timeout=180, cancel_event=cancel_event)
        if cancel_event is not None and cancel_event.is_set():
            raise SonySDKError("Camera verification cancelled", "cancelled")
        if not isinstance(entries, list):
            raise SonySDKError("Invalid camera inventory", "protocol_error")
        for entry in entries:
            if cancel_event is not None and cancel_event.is_set():
                raise SonySDKError("Camera verification cancelled", "cancelled")
            self._validate_entry(entry, device_id)
            # Fixed-size stable identity avoids enormous path-based manifest keys.
            locator = entry["locator"]
            identity = json.dumps([entry["device_id"], entry["slot"], locator["path"], entry["bytes"],
                                   locator["captured"], locator["captured_utc"],
                                   locator.get("modified", ""), locator.get("modified_utc", "")],
                                  ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            entry["source_key"] = "sony:" + hashlib.sha256(identity).hexdigest()
        return entries

    @staticmethod
    def _validate_entry(entry: Any, device_id: str | None = None) -> None:
        if not isinstance(entry, dict) or not isinstance(entry.get("locator"), dict):
            raise SonySDKError("Invalid camera inventory entry", "protocol_error")
        name = entry.get("name")
        size = entry.get("bytes")
        locator = entry["locator"]
        if not isinstance(name, str) or not name or name in {".", ".."} or "/" in name or "\\" in name or "\x00" in name:
            raise SonySDKError("Invalid camera file name", "protocol_error")
        if not isinstance(size, int) or isinstance(size, bool) or size <= 0 or size > 2**63 - 1:
            raise SonySDKError("Invalid camera file size", "protocol_error")
        if entry.get("kind") not in {"photo", "video", "sidecar"} or entry.get("slot") not in {1, 2}:
            raise SonySDKError("Invalid camera file type or slot", "protocol_error")
        if not isinstance(entry.get("source_key"), str) or not isinstance(entry.get("protected"), bool):
            raise SonySDKError("Invalid camera metadata", "protocol_error")
        rating = entry.get("rating")
        if rating is not None and (not isinstance(rating, int) or isinstance(rating, bool) or not 0 <= rating <= 5):
            raise SonySDKError("Invalid camera rating", "protocol_error")
        if locator.get("bytes") != size or locator.get("slot") != entry["slot"] or not isinstance(locator.get("path"), str):
            raise SonySDKError("Inconsistent camera identity", "protocol_error")
        if not isinstance(entry.get("device_id"), str) or locator.get("device_id") != entry["device_id"]:
            raise SonySDKError("Inconsistent camera identity", "protocol_error")
        if device_id is not None and entry["device_id"] != device_id:
            raise SonySDKError("Inventory belongs to another camera", "protocol_error")
        for field in ("captured", "captured_utc"):
            if not isinstance(locator.get(field), str):
                raise SonySDKError("Invalid camera capture date", "protocol_error")
        for field in ("modified", "modified_utc"):
            if not isinstance(locator.get(field, ""), str):
                raise SonySDKError("Invalid camera modification date", "protocol_error")

    def download(self, entry: dict, dest: Path | str, auth: dict | None = None,
                 cancel_event: threading.Event | None = None) -> dict:
        self._validate_entry(entry)
        device_id = self._device_id(entry["device_id"])
        destination = Path(dest).absolute()
        # Parent import service provides a new staging pathname. Never overwrite.
        if destination.exists() or destination.is_symlink() or not destination.parent.is_dir():
            raise SonySDKError("Download destination must be a new staging file", "invalid_destination")
        result = self._run({"action": "download", "device_id": device_id, "locator": entry["locator"],
                            "destination": str(destination), "auth": self._auth(auth)},
                           timeout=1900, cancel_event=cancel_event)
        if not isinstance(result, dict) or result.get("complete") is not True:
            raise SonySDKError("Camera did not confirm a complete transfer", "download_failed")
        if destination.is_symlink() or not destination.is_file() or destination.stat().st_size != entry["bytes"]:
            raise SonySDKError("Received size differs from camera inventory", "size_mismatch")
        if result.get("bytes") != entry["bytes"] or Path(result.get("path", "")).absolute() != destination:
            raise SonySDKError("SDK returned a different download", "protocol_error")
        if result.get("sha256") is not None:
            hasher = hashlib.sha256()
            with destination.open("rb") as file:
                for block in iter(lambda: file.read(1024*1024), b""):
                    hasher.update(block)
            if hasher.hexdigest() != result["sha256"]:
                raise SonySDKError("Received checksum differs from transfer result", "checksum_mismatch")
        return {"path": str(destination), "bytes": entry["bytes"], "complete": True}

    @staticmethod
    def _stop(process: subprocess.Popen, force_group: bool = False) -> None:
        # An exited helper can leave a child holding its stdout pipe. Until
        # communicate has received the whole reply, that private session must
        # still be stopped and drained, even when the helper PID was reaped.
        if force_group or process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                process.communicate(timeout=2)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                process.communicate(timeout=2)

    def _run(self, request: dict, timeout: float,
             cancel_event: threading.Event | None = None) -> Any:
        if cancel_event is not None and cancel_event.is_set():
            raise SonySDKError("Camera verification cancelled", "cancelled")
        if not self.helper.is_file() or not self.runtime.is_dir():
            raise SonySDKError("Local Sony SDK helper is not built", "not_installed")
        # Avoid inherited debug settings. Sony credentials never enter argv/env.
        env = {key: value for key, value in os.environ.items() if not key.startswith(("DYLD_", "SONY_", "CRSDK_"))}
        try:
            process = subprocess.Popen([str(self.helper)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL, cwd=self.runtime, env=env, text=True,
                                       start_new_session=True)
        except OSError:
            raise SonySDKError("Sony SDK helper could not start", "load_failed") from None
        payload = json.dumps(request, ensure_ascii=False, separators=(",", ":")) + "\n"
        deadline = time.monotonic() + timeout
        received = False
        try:
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    raise SonySDKError("Camera verification cancelled", "cancelled")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise SonySDKError("Sony SDK operation timed out", "timeout")
                try:
                    stdout, _ = process.communicate(input=payload, timeout=min(0.1, remaining))
                    received = True
                    break
                except subprocess.TimeoutExpired:
                    payload = None  # communicate retains the already-written stdin.
            # Only our protocol object is returned; vendor stdout is not logged.
            response = None
            for line in reversed(stdout.splitlines()):
                try:
                    candidate = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if isinstance(candidate, dict) and isinstance(candidate.get("ok"), bool):
                    response = candidate
                    break
            if response is None:
                raise SonySDKError("Sony SDK helper returned no valid response", "protocol_error")
            if not response["ok"]:
                error = response.get("error", {})
                # Native messages are fixed phrases. Do not echo stdout or argv.
                raise SonySDKError(str(error.get("message", "Sony SDK operation failed")),
                                   str(error.get("code", "sdk_error")), error.get("details", {}))
            if process.returncode != 0:
                raise SonySDKError("Sony SDK helper stopped unexpectedly", "native_error")
            return response.get("result")
        finally:
            self._stop(process, force_group=not received)
