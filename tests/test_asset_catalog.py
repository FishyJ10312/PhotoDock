import json
import re
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from types import SimpleNamespace

from asset_catalog import asset_page
from tests.loopback_http import urlopen


class AssetCatalogTests(unittest.TestCase):
    def setUp(self):
        db=sqlite3.connect(':memory:');db.row_factory=sqlite3.Row
        db.execute('CREATE TABLE assets (id TEXT, name TEXT, bytes INTEGER, created TEXT, captured TEXT, kind TEXT, preview INTEGER, backup TEXT)')
        from review_workspace import initialize
        initialize(db)
        self.lib=SimpleNamespace(db=db,lock=threading.RLock())
        db.executemany('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?)',[
            (format(i,'032x'),f'DSC_{i:05d}.JPG',100,'2026-11-01T12:00:00',
             '2026-10-30T10:20:30' if i%2 else '',('image','raw','video')[i%3],1,'disabled') for i in range(1,322)])
    def tearDown(self):self.lib.db.close()
    def test_all_321_files_and_concurrent_insert_have_no_missing_or_repeated_rows(self):
        first=asset_page(self.lib,{});rows=first['assets'][:];last=first
        self.lib.db.execute('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?)',('f'*32,'new.JPG',12,'same','', 'image',0,'disabled'))
        while last['next_cursor']:
            last=asset_page(self.lib,{'upper':first['upper'],'before':last['next_cursor']});rows+=last['assets']
        self.assertEqual([x['id'] for x in rows],[format(i,'032x') for i in range(321,0,-1)])
        self.assertEqual(asset_page(self.lib,{'upper':first['upper']})['assets'],first['assets'])
        self.assertEqual(asset_page(self.lib,{})['assets'][0]['id'],'f'*32)
        self.assertNotIn('path',rows[0]);self.assertNotIn('page_cursor',rows[0])
    def test_date_type_filters_use_capture_date_not_import_date(self):
        p=asset_page(self.lib,{'kind':'video','start':'2026-10-30','end':'2026-10-30'})
        self.assertTrue(p['assets']);self.assertTrue(all(x['kind']=='video' and x['captured'].startswith('2026-10-30') for x in p['assets']))
        self.assertEqual(asset_page(self.lib,{'start':'2026-11-01'})['total'],0)
        self.assertEqual(asset_page(self.lib,{'end':'2026-10-30'})['total'],161)
    def test_literal_wildcard_search_and_sql_text_do_not_change_scope_or_database(self):
        self.lib.db.execute('INSERT INTO assets VALUES(?,?,?,?,?,?,?,?)',('x','100%_winner.JPG',1,'','','image',0,'disabled'))
        for text in ['100%_', '%_', 'winner.jpg']:
            self.assertEqual([x['id'] for x in asset_page(self.lib,{'name':text})['assets']],['x'])
        self.assertEqual(asset_page(self.lib,{'name':"'; DROP TABLE assets; --"})['total'],0)
        self.assertEqual(self.lib.db.execute('SELECT count(*) FROM assets').fetchone()[0],322)
    def test_bad_parameters_are_rejected(self):
        for p in [[],{'kind':'movie'},{'name':[]},{'name':'x'*121},{'name':'a\n'},
                  {'start':'2026-02-30'},{'end':2},{'start':'2026-2-1'},
                  {'start':'2026-11-02','end':'2026-11-01'},{'upper':'-1'},
                  {'upper':'9223372036854775808'},{'upper':3},{'before':'5'},
                  {'upper':'4','before':'5'},{'upper':'5','before':'0'},{'limit':10000}]:
            with self.subTest(p=p),self.assertRaises(ValueError):asset_page(self.lib,p)
    def test_query_only_connection_and_empty_snapshot(self):
        self.lib.db.execute('PRAGMA query_only=ON')
        self.assertEqual(asset_page(self.lib,{'upper':'0'})['assets'],[])
        self.assertEqual(asset_page(self.lib,{})['total'],321)


class AssetCatalogHTTPTests(unittest.TestCase):
    def setUp(self):
        from app import make_server
        from core import Library
        from receiver import Receiver
        self.temp=tempfile.TemporaryDirectory();self.lib=Library(Path(self.temp.name)/'data')
        self.server=make_server(self.lib,Receiver(self.lib),0)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.url='http://127.0.0.1:'+str(self.server.server_port)
        with urlopen(self.url) as r:html=r.read().decode()
        self.token=re.search(r'name="photodock-token" content="([^"]+)"',html).group(1)
    def tearDown(self):
        self.server.shutdown();self.server.server_close();self.thread.join();self.lib.close();self.temp.cleanup()
    def post(self,body,token=True,host=None):
        h={'Content-Type':'application/json'}
        if token:h['X-PhotoDock-Token']=self.token
        if host:h['Host']=host
        return urlopen(urllib.request.Request(self.url+'/api/library',data=json.dumps(body).encode(),headers=h))
    def test_bounded_endpoint_and_frontend_entry(self):
        with self.post({}) as r:self.assertEqual(json.load(r)['total'],0)
        with urlopen(self.url+'/library.js') as r:self.assertIn(b'class LibraryBrowser',r.read())
        with self.assertRaises(urllib.error.HTTPError) as e:self.post({'start':'yesterday'})
        self.assertEqual(e.exception.code,400)
    def test_token_and_host_required(self):
        for args in [{'token':False},{'host':'attacker.example'}]:
            with self.assertRaises(urllib.error.HTTPError) as e:self.post({},**args)
            self.assertEqual(e.exception.code,403)

if __name__=='__main__':unittest.main()
