"""Read-only local scanning cancellation; generated fixtures and a stub SDK."""
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from card_import import CardBackend, CardImportError
from core import digest
from sony_sdk import SonySDKError
from tests.test_sony_sdk import StubBackend, entry


class ScanBackendCancelTests(unittest.TestCase):
    def test_one_large_directory_stops_between_metadata_reads(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            source = root / 'generated-source'
            source.mkdir()
            for index in range(20):
                (source / f'GEN{index:03}.JPG').write_bytes(b'generated metadata fixture')
            before = {p.name:(p.stat().st_size,p.stat().st_mtime_ns,digest(p)) for p in source.iterdir()}
            stop = threading.Event()
            reads = []

            def metadata(path):
                reads.append(path.name)
                if len(reads) == 3:
                    stop.set()
                return {'captured':'2020-07-08T12:13:14'}

            backend = CardBackend(root / 'data',root / 'data/originals')
            with patch('card_import.read_metadata',metadata):
                with self.assertRaisesRegex(CardImportError,'已取消扫描'):
                    backend.scan(str(source),'all',cancel=stop)
            self.assertEqual(reads,['GEN000.JPG','GEN001.JPG','GEN002.JPG'])
            self.assertEqual(before,{p.name:(p.stat().st_size,p.stat().st_mtime_ns,digest(p)) for p in source.iterdir()})

    def test_sdk_result_cancelled_before_metadata_processing(self):
        stop = threading.Event()
        backend = StubBackend([entry()])
        run = backend._run

        def returned(*args,**kwargs):
            result = run(*args,**kwargs)
            stop.set()
            return result

        with patch.object(backend,'_run',returned),patch.object(backend,'_validate_entry') as validate:
            with self.assertRaises(SonySDKError) as error:
                backend.scan('wifi:192.168.1.12',cancel_event=stop)
        self.assertEqual(error.exception.code,'cancelled')
        validate.assert_not_called()

    def test_sdk_cancels_between_local_metadata_validations(self):
        stop = threading.Event()
        backend = StubBackend([entry() for _ in range(1000)])
        validate = backend._validate_entry
        calls = []

        def checking(*args):
            calls.append(1)
            validate(*args)
            if len(calls) == 3:
                stop.set()

        with patch.object(backend,'_validate_entry',checking):
            with self.assertRaises(SonySDKError) as error:
                backend.scan('wifi:192.168.1.12',cancel_event=stop)
        self.assertEqual(error.exception.code,'cancelled')
        self.assertEqual(len(calls),3)


if __name__ == '__main__':
    unittest.main()
