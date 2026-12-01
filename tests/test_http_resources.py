"""Real parallel page-resource reads, including native browser burst loading."""
import concurrent.futures
from pathlib import Path
import tempfile
import threading
import unittest
from app import make_server
from core import Library
from receiver import Receiver
from tests.loopback_http import urlopen

RESOURCES=('/style.css','/brush.css','/review.css','/workspace.css','/ui-core.css','/relink.css','/designs.css','/vendor/basecoat.js','/vendor/select.js','/ui-controls.js','/xmp-auto.js','/xmp-sync.js','/relink.js','/settings.js','/imports.js','/brush.js','/group_rescue.js','/sequence.js','/library.js','/app.js','/designs.js')

class PageResourceTests(unittest.TestCase):
    def test_complete_resources_survive_parallel_browser_loads(self):
        with tempfile.TemporaryDirectory() as directory:
            lib=Library(Path(directory)/'data');server=make_server(lib,Receiver(lib),0)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start();base='http://127.0.0.1:'+str(server.server_port)
            try:
                paths=RESOURCES*2;gate=threading.Barrier(len(paths))
                def read(path):
                    gate.wait(timeout=5)
                    with urlopen(base+path,timeout=3) as response:
                        return path,response.status,response.headers['Content-Type'],response.headers['Cache-Control'],response.read()
                with concurrent.futures.ThreadPoolExecutor(max_workers=len(paths)) as executor:results=list(executor.map(read,paths))
                for path,status,mime,cache,body in results:
                    with self.subTest(path=path):
                        self.assertEqual(status,200);self.assertEqual(cache,'no-store');self.assertTrue(body);self.assertNotIn('application/json',mime)
                self.assertEqual(len(results),len(paths))
            finally:server.shutdown();server.server_close();lib.close()

if __name__=='__main__':unittest.main()
