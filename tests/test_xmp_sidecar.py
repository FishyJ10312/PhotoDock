import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from xmp_sidecar import XMP, RDF, patch_rating, parse_rating, work

DEVELOP = b'''crs:Exposure2012="+1.35" crs:Temperature="4830" crs:Tint="-9" crs:HasSettings="True"'''
MASK = b'''<crs:MaskGroupBasedCorrections><rdf:Seq><rdf:li crs:LocalExposure2012="0.8"><crs:Mask><rdf:Seq><rdf:li crs:MaskName="\\u4eba\\u7269" crs:MaskValue="encoded/AAAA=="/></rdf:Seq></crs:Mask></rdf:li></rdf:Seq></crs:MaskGroupBasedCorrections>'''


def packet(rating=b'xmp:Rating="2"', body=MASK):
    return b'<?xml version="1.0" encoding="UTF-8"?>\n<?xpacket begin=""?>\n<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="'+RDF.encode()+b'"><rdf:Description rdf:about="" xmlns:xmp="'+XMP.encode()+b'" xmlns:crs="http://ns.adobe.com/camera-raw-settings/1.0/" '+DEVELOP+b' '+rating+b'><crs:ToneCurvePV2012><rdf:Seq><rdf:li>0, 0</rdf:li><rdf:li>255, 255</rdf:li></rdf:Seq></crs:ToneCurvePV2012>'+body+b'</rdf:Description></rdf:RDF></x:xmpmeta>\n<?xpacket end="w"?>'


class XmpPatchTests(unittest.TestCase):
    def test_patch_attribute_preserves_every_non_rating_byte(self):
        before=packet();after,old=patch_rating(before,5)
        self.assertEqual(old,2);self.assertEqual(after,before.replace(b'xmp:Rating="2"',b'xmp:Rating="5"'));self.assertIn(DEVELOP,after);self.assertIn(MASK,after)

    def test_alias_namespace_and_single_quotes(self):
        before=packet().replace(b'xmlns:xmp',b'xmlns:stars').replace(b'xmp:Rating="2"',b"stars:Rating='&#50;'")
        self.assertEqual(patch_rating(before,3)[0],before.replace(b"stars:Rating='&#50;'",b"stars:Rating='3'"))

    def test_element_rating_and_cdata(self):
        for content in (b' 2 ',b'<![CDATA[2]]>'):
            before=packet(b'',b'<xmp:Rating>'+content+b'</xmp:Rating>'+MASK)
            after,_=patch_rating(before,4);self.assertEqual(after,before.replace(content,b'4',1));self.assertIn(MASK,after)

    def test_namespace_shadow_and_quoted_tag_boundary_preserve_other_properties(self):
        before=packet().replace(b'crs:Exposure2012=',b'crs:ProfileName="a > b" crs:Exposure2012=').replace(b'xmlns:xmp="'+XMP.encode()+b'"',b'xmlns:xmp="other:namespace"')
        after,_=patch_rating(before,4);self.assertIn(b'xmp:Rating="2"',after);self.assertIn(b'crs:ProfileName="a > b"',after);self.assertIn(DEVELOP,after);self.assertEqual(parse_rating(after)[1][0]['value'],4)

    def test_self_closing_property(self):
        for node in (b'<xmp:Rating/>',b'<xmp:Rating />'):
            before=packet(b'',node+MASK);after,_=patch_rating(before,4);self.assertEqual(parse_rating(after)[1][0]['value'],4);self.assertIn(MASK,after)

    def test_missing_property_adds_only_rating(self):
        before=packet(b'');after,_=patch_rating(before,3);self.assertEqual(after.replace(b' xmp:Rating="3"',b''),before)
        before=packet(b'').replace(b'xmlns:xmp="'+XMP.encode()+b'"',b'xmlns:pd_xmp="other:namespace"');after,_=patch_rating(before,1);self.assertIn(b'xmlns:pd_xmp_=',after);self.assertIn(DEVELOP,after)

    def test_empty_description_bom_and_greater_than_attribute(self):
        data=b'\xef\xbb\xbf'+packet(b'').replace(b'<crs:ToneCurvePV2012>',b'<crs:ToneCurvePV2012 label="a &gt; b">')
        self.assertEqual(patch_rating(data,5)[0].replace(b' xmp:Rating="5"',b''),data)
        data=b'<rdf:RDF xmlns:rdf="'+RDF.encode()+b'"><rdf:Description rdf:about="" /></rdf:RDF>'
        self.assertEqual(parse_rating(patch_rating(data,0)[0])[1][0]['value'],0)

    def test_same_rating_is_byte_identical_and_clear_sets_zero(self):
        before=packet();self.assertEqual(patch_rating(before,2)[0],before);after,_=patch_rating(before,0);self.assertEqual(after,before.replace(b'Rating="2"',b'Rating="0"'))

    def test_new_sidecar_is_adobe_namespace(self):
        after,old=patch_rating(None,3);self.assertIsNone(old);self.assertEqual(parse_rating(after)[1][0]['value'],3)

    def test_reject_and_fractional_previous_ratings_can_be_replaced(self):
        for value in (-1,2.5):
            before=packet(b'xmp:Rating="'+str(value).encode()+b'"');after,old=patch_rating(before,4);self.assertEqual(old,value);self.assertEqual(parse_rating(after)[1][0]['value'],4)

    def test_duplicate_malformed_qualified_foreign_and_unsafe_xml_refused(self):
        bad=[packet(body=b'<xmp:Rating>2</xmp:Rating>'),packet().replace(b'</x:xmpmeta>',b''),packet(b'',b'<xmp:Rating><rdf:Description/></xmp:Rating>'),packet().replace(b'rdf:about=""',b'rdf:about="urn:other"'),b'<!DOCTYPE x [<!ENTITY a "expand">]>'+packet(),packet().decode().encode('utf-16')]
        for data in bad:
            with self.subTest(sample=data[:50]),self.assertRaises(ValueError):patch_rating(data,4)


class XmpWriteTests(unittest.TestCase):
    def setUp(self):
        self.emitter=patch('xmp_sidecar.emit');self.emitter.start();self.addCleanup(self.emitter.stop);self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name);self.raw=self.root/'photo.ARW';self.raw.write_bytes(b'generated raw fixture bytes');self.raw_sha=hashlib.sha256(self.raw.read_bytes()).hexdigest();self.acr=self.root/'photo.acr';self.acr.write_bytes(b'untouched ACR adjustments')
        self.row=dict(id='a'*32,path=str(self.raw),bytes=self.raw.stat().st_size,sha=self.raw_sha,kind='raw',rating=4)
    def tearDown(self):
        self.assertEqual(hashlib.sha256(self.raw.read_bytes()).hexdigest(),self.raw_sha);self.assertEqual(self.acr.read_bytes(),b'untouched ACR adjustments');self.temp.cleanup()
    def inspect(self):return work(dict(action='inspect',row=self.row))
    def apply(self,plan):return work(dict(action='apply',row=self.row,plan=plan,backup=str(self.root/'backup'/'prior.xmp'),nonce='generated-qa'))
    def test_create_next_to_raw_without_raw_write(self):
        plan=self.inspect();self.assertEqual(plan['action'],'create');self.assertFalse(self.raw.with_suffix('.xmp').exists());saved=self.apply(plan);self.assertEqual(saved['status'],'synced');self.assertEqual(parse_rating(self.raw.with_suffix('.xmp').read_bytes())[1][0]['value'],4)
    def test_existing_uppercase_sidecar_keeps_develop_and_backup_exactly(self):
        side=self.root/'photo.XMP';before=packet();side.write_bytes(before);saved=self.apply(self.inspect());self.assertEqual(saved['status'],'synced');self.assertEqual(Path(saved['backup']).read_bytes(),before);self.assertEqual(side.read_bytes(),before.replace(b'Rating="2"',b'Rating="4"'));self.assertEqual([p.name for p in self.root.iterdir() if p.suffix.lower()=='.xmp'],['photo.XMP'])
    def test_unchanged_does_not_touch_mtime_or_create_backup(self):
        side=self.raw.with_suffix('.xmp');side.write_bytes(patch_rating(None,4)[0]);s=side.stat();saved=self.apply(self.inspect());self.assertEqual(saved['status'],'unchanged');self.assertEqual(s.st_mtime_ns,side.stat().st_mtime_ns);self.assertFalse((self.root/'backup').exists())
    def test_changed_develop_between_plan_and_apply_is_not_overwritten(self):
        side=self.raw.with_suffix('.xmp');side.write_bytes(packet());plan=self.inspect();new=packet().replace(b'+1.35',b'-0.20');side.write_bytes(new)
        with self.assertRaisesRegex(ValueError,'已被'):self.apply(plan)
        self.assertEqual(side.read_bytes(),new)
    def test_new_sidecar_appearing_after_plan_is_not_overwritten(self):
        plan=self.inspect();side=self.raw.with_suffix('.xmp');side.write_bytes(packet())
        with self.assertRaises(ValueError):self.apply(plan)
        self.assertEqual(side.read_bytes(),packet())
    def test_raw_changed_is_refused(self):
        plan=self.inspect();original=self.raw.read_bytes();self.raw.write_bytes(b'other generated RAW bytes')
        try:
            with self.assertRaises(ValueError):self.apply(plan)
            self.assertFalse(self.raw.with_suffix('.xmp').exists())
        finally:self.raw.write_bytes(original)
    def test_symlink_readonly_hardlink_and_ambiguous_stems_refused(self):
        side=self.raw.with_suffix('.xmp');outside=self.root/'outside';outside.write_bytes(packet());side.symlink_to(outside)
        with self.assertRaises(OSError):self.inspect()
        side.unlink();os.link(outside,side)
        with self.assertRaises(ValueError):self.inspect()
        side.unlink();side.write_bytes(packet());side.chmod(0o444)
        with self.assertRaisesRegex(ValueError,'只读'):self.apply(self.inspect())
        side.chmod(0o644);(self.root/'photo.NEF').write_bytes(b'other raw')
        with self.assertRaisesRegex(ValueError,'同名'):self.inspect()
    def test_unsupported_media_not_exported_as_misleading_sidecars(self):
        for suffix,kind in (('.DNG','raw'),('.JPG','image'),('.MP4','video')):
            row=dict(self.row,path=str(self.root/('other'+suffix)),kind=kind);self.assertEqual(work(dict(action='inspect',row=row))['action'],'skipped')
    def test_io_error_before_replace_keeps_original_xmp(self):
        side=self.raw.with_suffix('.xmp');side.write_bytes(packet());plan=self.inspect()
        with patch('xmp_sidecar.os.replace',side_effect=OSError('generated disk fault')):
            with self.assertRaises(OSError):self.apply(plan)
        self.assertEqual(side.read_bytes(),packet());self.assertEqual(list(self.root.glob('.photodock-xmp-*')),[])


if __name__=='__main__':unittest.main()
