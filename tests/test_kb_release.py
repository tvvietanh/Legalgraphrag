import io
import os
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.kb_release import package_archive,verify_archive,regular_files,restore,verify_restored
from vnlegal.rag.storage import read_json

class ReleaseTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)

    def test_package_roundtrip_and_tamper(self):
        root=self.root;(root/'data').mkdir();(root/'data/a.json').write_text('{"ok":true}')
        entry=package_archive(root,['data'],root/'release/a.tar.gz')
        inv=read_json(root/'release/a.files.json');self.assertEqual(entry['files'],1)
        self.assertEqual(verify_archive(root/'release/a.tar.gz',inv),1)
        self.assertEqual(verify_restored(root,inv),1)
        (root/'data/a.json').write_text('tampered')
        with self.assertRaisesRegex(ValueError,'Restored file'):verify_restored(root,inv)
        inv['files']['data/a.json']['sha256']='bad'
        with self.assertRaisesRegex(ValueError,'checksum'):verify_archive(root/'release/a.tar.gz',inv)
        with self.assertRaises(FileExistsError):package_archive(root,['data'],root/'release/a.tar.gz')

    def test_reject_traversal_link_and_missing(self):
        for name,kind in [('../escape',tarfile.REGTYPE),('data/link',tarfile.SYMTYPE)]:
            path=self.root/'bad.tar.gz'
            with tarfile.open(path,'w:gz') as archive:
                member=tarfile.TarInfo(name);member.type=kind;archive.addfile(member,io.BytesIO())
            with self.assertRaises(ValueError):verify_archive(path,{'files':{name:{'bytes':0,'sha256':''}}})
        with self.assertRaises(ValueError):regular_files(self.root,['../outside'])
        with self.assertRaises(ValueError):regular_files(self.root,['missing'])

    def test_reject_secret_and_symlink(self):
        root=self.root;p=root/'a.txt';p.write_text('hf_'+'a'*30)
        with self.assertRaisesRegex(ValueError,'credential'):package_archive(root,['a.txt'],root/'a.tar.gz')
        p.write_text('safe')
        with self.subTest('filesystem symlink'):
            try:
                (root/'link').symlink_to(p)
            except OSError as exc:
                if os.name=='nt' and exc.winerror==1314:
                    self.skipTest('Windows account lacks the privilege to create a symlink fixture')
                raise
            with self.assertRaisesRegex(ValueError,'Symlink'):regular_files(root,['link'])
        p.rename(root/'credentials.local.json')
        with self.assertRaisesRegex(ValueError,'Forbidden'):regular_files(root,['credentials.local.json'])

    def test_plan_never_downloads(self):
        cfg=self.root/'release.json';cfg.write_text('{"repo_id":"private/dataset","revision":"pinned"}')
        self.assertFalse(restore(self.root,cfg,'.')['download'])
