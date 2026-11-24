import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sony_sdk import SonyBackend, SonySDKError


def entry():
    return {"device_id": "wifi:192.168.1.12", "source_key": "camera|slot1|DCIM/photo|2026-10-14",
            "name": "DSC00001.ARW", "bytes": 4, "captured": "2026-10-14T10:00:00.000",
            "captured_utc": "2026-10-13T23:00:00.000Z", "date_source": "sony_sdk_creation_local",
            "kind": "photo", "rating": 3, "protected": True, "slot": 1,
            "locator": {"device_id": "wifi:192.168.1.12", "slot": 1, "path": "DCIM/100MSDCF/DSC00001.ARW",
                        "bytes": 4, "captured": "2026-10-14T10:00:00.000", "captured_utc": "2026-10-13T23:00:00.000Z"}}


class StubBackend(SonyBackend):
    def __init__(self, output):
        self.output = output
        self.requests = []

    def _run(self, request, timeout, cancel_event=None):
        self.requests.append(copy.deepcopy(request))
        if request["action"] == "download":
            Path(request["destination"]).write_bytes(self.output)
            return {"complete": True, "path": request["destination"], "bytes": len(self.output)}
        return copy.deepcopy(self.output)


class SonyAdapterTests(unittest.TestCase):
    def test_scan_preserves_capture_time_rating_protection_and_hashes_stable_key(self):
        backend = StubBackend([entry()])
        result = backend.scan("wifi:192.168.1.12", {"username": "camera-user", "password": "dummy-test-secret", "fingerprint": "confirmed"})
        self.assertEqual(result[0]["rating"], 3)
        self.assertIs(result[0]["protected"], True)
        self.assertEqual(result[0]["captured"], entry()["captured"])
        self.assertTrue(result[0]["source_key"].startswith("sony:"))
        self.assertEqual(result[0]["source_key"], backend.scan("wifi:192.168.1.12")[0]["source_key"])
        self.assertNotIn("content_id", result[0]["locator"])

    def test_hand_entered_wifi_address_is_passed_to_helper(self):
        backend = StubBackend([])
        backend.scan("wifi:192.168.1.99")
        self.assertEqual(backend.requests[-1]["device_id"], "wifi:192.168.1.99")

    def test_rejects_invalid_addresses_before_any_camera_access(self):
        backend = StubBackend([])
        for device in ["wifi:127.0.0.1", "wifi:localhost", "wifi:0.0.0.0", "wifi:999.1.1.1", "wifi:224.1.1.1", "usb:", "arbitrary"]:
            with self.subTest(device=device), self.assertRaises(SonySDKError):
                backend.scan(device)
        self.assertFalse(backend.requests)

    def test_does_not_send_ftp_or_extra_authentication_fields(self):
        backend = StubBackend([])
        backend.scan("usb:camera", {"username": "sdk-user", "password": "dummy", "fingerprint": "fp", "ftp_password": "not-sdk"})
        self.assertEqual(set(backend.requests[0]["auth"]), {"username", "password", "fingerprint"})

    def test_refuses_mismatched_device_and_unsafe_names(self):
        for field, value in [("name", "../source.ARW"), ("name", "a\\b.ARW"), ("bytes", 0), ("rating", 6),
                             ("protected", "yes"), ("device_id", "usb:another")]:
            row = entry()
            row[field] = value
            with self.subTest(field=field), self.assertRaises(SonySDKError):
                StubBackend([row]).scan("wifi:192.168.1.12")

    def test_null_rating_remains_unknown(self):
        row = entry(); row["rating"] = None
        self.assertIsNone(StubBackend([row]).scan("wifi:192.168.1.12")[0]["rating"])

    def test_modified_file_gets_a_new_source_key(self):
        row = entry()
        first = StubBackend([row]).scan("wifi:192.168.1.12")[0]["source_key"]
        row["locator"]["modified_utc"] = "2026-10-14T00:00:00.000Z"
        second = StubBackend([row]).scan("wifi:192.168.1.12")[0]["source_key"]
        self.assertNotEqual(first, second)

    def test_download_checks_received_size(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "new.part"
            result = StubBackend(b"raw!").download(entry(), target, {})
            self.assertTrue(result["complete"])
            self.assertEqual(target.read_bytes(), b"raw!")
            short = Path(directory) / "short.part"
            with self.assertRaises(SonySDKError) as error:
                StubBackend(b"raw").download(entry(), short, {})
            self.assertEqual(error.exception.code, "size_mismatch")

    def test_download_never_overwrites_existing_original(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "original.ARW"
            target.write_bytes(b"original")
            backend = StubBackend(b"raw!")
            with self.assertRaises(SonySDKError):
                backend.download(entry(), target, {})
            self.assertEqual(target.read_bytes(), b"original")
            self.assertFalse(backend.requests)

    def test_download_rejects_dangling_symlink(self):
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "link.ARW"
            target.symlink_to(Path(directory) / "missing.ARW")
            with self.assertRaises(SonySDKError):
                StubBackend(b"raw!").download(entry(), target, {})
            self.assertTrue(target.is_symlink())


class SonyProcessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.helper = self.root / "helper"
        self.backend = SonyBackend(self.helper, self.root)

    def tearDown(self):
        self.temp.cleanup()

    def script(self, body):
        self.helper.write_text(f"#!{sys.executable}\nimport json,sys,time,os\nfrom pathlib import Path\n{body}\n")
        self.helper.chmod(0o700)

    def test_credentials_arrive_only_on_stdin_and_are_not_in_error(self):
        self.script("request=json.loads(sys.stdin.readline())\n"
                    "assert len(sys.argv)==1\n"
                    "assert request['auth']['password']=='dummy-test-secret'\n"
                    "print(json.dumps({'ok':False,'error':{'code':'fingerprint_required','message':'Confirm camera fingerprint','details':{'fingerprint':'public-fingerprint'}}}))")
        with self.assertRaises(SonySDKError) as error:
            self.backend.scan("usb:camera", {"password": "dummy-test-secret"})
        self.assertEqual(error.exception.code, "fingerprint_required")
        self.assertNotIn("dummy-test-secret", str(error.exception))
        self.assertEqual(error.exception.details["fingerprint"], "public-fingerprint")

    def test_timeout_terminates_helper_without_echoing_stdout(self):
        self.script("json.loads(sys.stdin.readline())\nprint('vendor output',flush=True)\ntime.sleep(30)")
        start = time.monotonic()
        with self.assertRaises(SonySDKError) as error:
            self.backend._run({"action": "scan"}, timeout=0.2)
        self.assertEqual(error.exception.code, "timeout")
        self.assertLess(time.monotonic()-start, 3)
        self.assertNotIn("vendor output", str(error.exception))

    def test_running_cancel_terminates_helper(self):
        self.script("json.loads(sys.stdin.readline())\ntime.sleep(30)")
        cancel = threading.Event()
        timer = threading.Timer(0.15, cancel.set); timer.start()
        try:
            with self.assertRaises(SonySDKError) as error:
                self.backend._run({"action": "scan"}, timeout=10, cancel_event=cancel)
            self.assertEqual(error.exception.code, "cancelled")
        finally:
            timer.cancel()

    def test_pre_cancel_does_not_spawn(self):
        cancel = threading.Event(); cancel.set()
        with self.assertRaises(SonySDKError) as error:
            self.backend.discover(cancel)
        self.assertEqual(error.exception.code, "cancelled")

    def test_health_requests_only_version_probe(self):
        self.script("request=json.loads(sys.stdin.readline())\n"
                    "assert request=={'action':'health'}\n"
                    "print(json.dumps({'ok':True,'result':{'sdk_version':33685504,'device_access':False,'protocol':1}}))")
        status = self.backend.available()
        self.assertTrue(status["available"])
        self.assertFalse(status["hardware_verified"])
        self.assertEqual(status["sdk_version_text"], "2.02.00")

    def test_health_is_cached_until_helper_changes(self):
        marker = self.root / "probes"
        body = ("request=json.loads(sys.stdin.readline())\n"
                "assert request=={'action':'health'}\n"
                "marker=Path('probes')\nmarker.write_text(marker.read_text()+'x' if marker.exists() else 'x')\n"
                "print(json.dumps({'ok':True,'result':{'sdk_version':33685504,'device_access':False,'protocol':1}}))")
        self.script(body)
        for _ in range(5):
            self.assertTrue(self.backend.available()["available"])
        self.assertEqual(marker.read_text(), "x")
        self.script(body + "\n# changed helper")
        self.assertTrue(self.backend.available()["available"])
        self.assertEqual(marker.read_text(), "xx")

    def test_invalid_protocol_fails_without_exposing_vendor_output(self):
        self.script("json.loads(sys.stdin.readline())\nprint('not a JSON protocol result')")
        with self.assertRaises(SonySDKError) as error:
            self.backend._run({"action": "health"}, timeout=1)
        self.assertEqual(error.exception.code, "protocol_error")

    def test_native_helper_health_and_no_camera_write_symbols(self):
        real = SonyBackend()
        if not real.helper.is_file() or sys.platform != "darwin":
            self.skipTest("Local licensed Mac SDK helper not built")
        status = real.available()
        self.assertTrue(status["available"])
        self.assertEqual(status["sdk_version_text"], "2.02.00")
        symbols = subprocess.run(["nm", "-u", str(real.helper)], capture_output=True, text=True, check=True).stdout
        for forbidden in ["_SetDeviceProperty", "_SendCommand", "_DeleteRemoteTransferContentsFile", "_UploadSettingFile",
                          "_SetDeviceSetting", "_StartFirmwareUpdate", "_SetSaveInfo"]:
            self.assertNotIn(forbidden, symbols)


if __name__ == "__main__":
    unittest.main()
