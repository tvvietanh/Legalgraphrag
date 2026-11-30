"""Credential exclusion, namespace safety, pinning and no-overwrite restore."""
import io
import json
from pathlib import Path
import sys
import tarfile
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from vnlegal.handoff import safe_restore, restore_handoff, build_guide_zip
from vnlegal.rag.storage import write_json, file_digest


class HandoffTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def tar(self, name, entries):
        p = self.root / name
        with tarfile.open(p, 'w:gz') as archive:
            for path, content, kind, link in entries:
                member = tarfile.TarInfo(path)
                member.type = kind
                member.linkname = link
                member.size = len(content) if kind == tarfile.REGTYPE else 0
                archive.addfile(member, io.BytesIO(content) if content else None)
        return p

    def test_restore_is_idempotent_and_preserves_edits(self):
        archive = self.tar('good.tgz', [('data/input.txt', b'fixture', tarfile.REGTYPE, '')])
        dest = self.root / 'restore'
        self.assertEqual(safe_restore(archive, dest), 1)
        self.assertEqual(safe_restore(archive, dest), 1)
        (dest / 'data/input.txt').write_text('edited')
        with self.assertRaises(FileExistsError):
            safe_restore(archive, dest)
        self.assertEqual((dest / 'data/input.txt').read_text(), 'edited')

    def test_rejects_traversal_duplicate_symlink_before_writes(self):
        cases = [[('../outside', b'x', tarfile.REGTYPE, '')],
                 [('data/a', b'x', tarfile.REGTYPE, ''), ('data/a', b'y', tarfile.REGTYPE, '')],
                 [('data/a', b'', tarfile.SYMTYPE, '/etc/passwd')]]
        for i, entries in enumerate(cases):
            dest = self.root / ('bad-' + str(i))
            with self.assertRaises(ValueError):
                safe_restore(self.tar(str(i) + '.tgz', entries), dest)
            self.assertEqual(list(dest.rglob('*')), [])

    def test_safe_hardlink_is_materialized_without_links(self):
        archive = self.tar('links.tgz', [('data/a', b'fixture', tarfile.REGTYPE, ''),
                                      ('data/b', b'', tarfile.LNKTYPE, 'data/a')])
        dest = self.root / 'restored'
        safe_restore(archive, dest)
        self.assertEqual((dest / 'data/b').read_bytes(), b'fixture')
        self.assertFalse((dest / 'data/b').is_symlink())

    def test_restore_plan_does_not_import_hf_or_make_requests(self):
        cfg = self.root / 'config.json'
        write_json(cfg, dict(repo_id='fixture/private', revision='a' * 40,
                            artifacts={'snapshot': {'path': 'fixture.tgz'}}))
        result = restore_handoff(self.root, cfg)
        self.assertFalse(result['api_called'])
        self.assertFalse((self.root / '.hf').exists())

    def test_zip_has_complete_source_but_no_data_auth_or_secret_files(self):
        code = self.root / 'code'
        required = ['src/vnlegal/handoff.py', 'scripts/handoff-data.py', 'config/labor-b-data.json',
                    'resources/labor-b-guide/README.md', 'resources/labor-b-guide/run.sh',
                    'resources/labor-b-guide/conventions.md', 'pyproject.toml']
        for rel in required:
            p = code / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text('synthetic fixture\n')
        for folder in ('kb-building', 'benchmark-building', 'prompts'):
            (code / 'resources/labor-b-guide' / folder).mkdir()
            (code / 'resources/labor-b-guide' / folder / 'README.md').write_text('fixture')
        for rel in ('data/private.txt', '.hf/token', '.env', 'config/xai247.credentials.local.json'):
            p = code / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text('DO-NOT-SHIP-SYNTHETIC-SECRET')
        output = self.root / 'guide.zip'
        result = build_guide_zip(code, output)
        self.assertGreater(result['source_files'], 5)
        with zipfile.ZipFile(output) as archive:
            names = archive.namelist()
            self.assertIn('guide-for-laborB/office-khang/src/vnlegal/handoff.py', names)
            self.assertIn('guide-for-laborB/BUILD-MANIFEST.json', names)
            self.assertFalse(any('/.hf/' in n or '/data/' in n or 'credentials.local' in n for n in names))
            self.assertFalse(any(b'DO-NOT-SHIP' in archive.read(n) for n in names))
            manifest = json.loads(archive.read('guide-for-laborB/BUILD-MANIFEST.json'))
            self.assertFalse(manifest['credentials_included'])


if __name__ == '__main__':
    unittest.main()
