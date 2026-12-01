import importlib.util
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from core import Library
from receiver import Receiver


class LegacyFrontendTests(unittest.TestCase):
    def test_v0412_handler_serves_new_html_and_missing_controller_does_not_crash_bootstrap(self):
        spec = importlib.util.spec_from_file_location('legacy_v0412_handler', ROOT / 'tests/baselines/app_baseline_v0412.py')
        legacy = importlib.util.module_from_spec(spec); spec.loader.exec_module(legacy)
        legacy.BASE = ROOT
        with tempfile.TemporaryDirectory() as temp:
            lib = Library(Path(temp) / 'data')
            server = legacy.make_server(lib, Receiver(lib), 0)
            thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
            url = 'http://127.0.0.1:' + str(server.server_port)
            try:
                with urllib.request.urlopen(url) as response:
                    self.assertTrue('/settings.js' in response.read().decode(), 'Current HTML must exercise the old static route gap')
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(url + '/settings.js')
                self.assertEqual(error.exception.code, 404)
                with self.assertRaises(urllib.error.HTTPError) as error:
                    urllib.request.urlopen(url + '/cameras.js')
                self.assertEqual(error.exception.code, 404)
                result = subprocess.run(['node', str(Path(__file__).with_name('legacy_frontend.cjs')), 'missing'],
                                        capture_output=True, text=True, timeout=10)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                self.assertIn('Legacy bootstrap contract passed', result.stdout)
            finally:
                server.shutdown(); server.server_close(); thread.join(); lib.close()

    def test_available_storage_controller_keeps_current_initialization(self):
        result = subprocess.run(['node', str(Path(__file__).with_name('legacy_frontend.cjs')), 'present'],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
