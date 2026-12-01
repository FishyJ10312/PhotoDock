"""One import entry, one XMP entry, consistent names, FTP password rotation, repo layout."""
import json
import re
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import PropertyMock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import make_server
from core import Library
from receiver import Receiver

WEB = ROOT / 'web'


class FrontendEntryTests(unittest.TestCase):
    html = (WEB / 'index.html').read_text(encoding='utf-8')
    app = (WEB / 'app.js').read_text(encoding='utf-8')
    designs = (WEB / 'designs.js').read_text(encoding='utf-8')

    def test_heading_import_buttons_open_card_import(self):
        self.assertEqual(self.html.count('data-go-import>＋ 导入照片'), 2)
        self.assertIn("querySelectorAll('[data-go-import]').forEach(b=>b.onclick=()=>showView('imports'))", self.app)
        # Browser upload stays as a small-batch fallback inside the import page.
        self.assertEqual(self.html.count('import-trigger'), 1)
        self.assertIn('从浏览器上传文件', self.html)
        self.assertIn("addEventListener('drop'", self.app)

    def test_import_page_name_matches_navigation(self):
        self.assertNotIn('自动导入', self.html + self.app)
        self.assertIn('<h1 id="imports-title">拷卡导入</h1>', self.html)
        self.assertIn("imports:'拷卡导入'", self.app)
        nav = re.search(r'data-view="settings">.*?</svg>([^<]+)</button>', self.html).group(1)
        self.assertEqual(nav, '存储与连接')
        self.assertIn('<h1>存储与连接</h1>', self.html)

    def test_single_xmp_entry(self):
        self.assertNotIn('高级 XMP 检查', self.designs)
        self.assertIn("xmpEntry.textContent='XMP 状态'", self.designs)
        self.assertIn('xmpSync?.history()', self.designs)
        self.assertIn('<h2 id="xmp-title">XMP 状态</h2>', self.html)
        # Both backends stay: auto-save status and the explicit Lightroom sync dialog.
        for script in ('xmp-auto.js', 'xmp-sync.js'):
            self.assertIn(f'src="/{script}"', self.html)


class RepositoryLayoutTests(unittest.TestCase):
    def test_research_and_baselines_are_outside_the_runtime_root(self):
        self.assertFalse((ROOT / 'evidence_review.py').exists())
        self.assertTrue((ROOT / 'research' / 'evidence_review.py').is_file())
        self.assertFalse([p.name for p in (ROOT / 'qa').glob('*_v0*.py') if p.name != 'export_person_model_v0423.py'])
        self.assertGreaterEqual(len(list((ROOT / 'tests' / 'baselines').glob('*.py'))), 22)
        for name in ('BASELINE_SHA256.json', 'EXPORT_MANIFEST.json', 'EXPORT_NOTES.md',
                     'CLEAN_CLONE_VALIDATION.md', 'QA_BASELINE_EVIDENCE.json'):
            self.assertTrue((ROOT / 'docs' / 'handoff' / name).is_file(), name)
            self.assertFalse((ROOT / name).exists(), name)

    def test_readme_links_resolve(self):
        text = (ROOT / 'README.md').read_text(encoding='utf-8')
        for target in re.findall(r'\]\(([^)#:]+)\)', text):
            self.assertTrue((ROOT / target).exists(), target)


class PasswordAndHeaderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.lib = Library(Path(tmp.name) / 'data')
        self.addCleanup(lambda: self.lib.closed or self.lib.close())
        self.server = make_server(self.lib, Receiver(self.lib), 0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f'http://127.0.0.1:{self.server.server_port}'
        html = urllib.request.urlopen(self.base + '/').read().decode()
        self.token = html.split('name="photodock-token" content="')[1].split('"')[0]

    def post(self, path, token=True):
        request = urllib.request.Request(self.base + path, data=b'{}', method='POST')
        if token:
            request.add_header('X-PhotoDock-Token', self.token)
        return json.load(urllib.request.urlopen(request))

    def test_responses_forbid_cross_origin_embedding(self):
        with urllib.request.urlopen(self.base + '/api/state') as response:
            self.assertEqual(response.headers['Cross-Origin-Resource-Policy'], 'same-origin')

    def test_password_rotation_needs_token_and_paused_receiver(self):
        old = self.lib.config['password']
        with self.assertRaises(urllib.error.HTTPError) as denied:
            self.post('/api/credentials/regenerate', token=False)
        self.assertEqual(denied.exception.code, 403)
        with patch.object(Receiver, 'running', new_callable=PropertyMock, return_value=True):
            with self.assertRaises(urllib.error.HTTPError) as busy:
                self.post('/api/credentials/regenerate')
            self.assertIn('暂停接收', json.load(busy.exception)['error'])
        self.assertEqual(self.lib.config['password'], old)
        result = self.post('/api/credentials/regenerate')
        self.assertNotEqual(result['password'], old)
        self.assertGreaterEqual(len(result['password']), 20)
        saved = json.loads(self.lib.config_path.read_text())
        self.assertEqual(saved['password'], result['password'])
        self.assertEqual(self.post('/api/credentials')['password'], result['password'])
        # Other settings are carried over unchanged.
        self.assertEqual({k: v for k, v in saved.items() if k != 'password'},
                         {k: v for k, v in self.lib.config.items() if k != 'password'})


if __name__ == '__main__':
    unittest.main()
