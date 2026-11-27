import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.datasets import sha256
from vnlegal.pilot_inputs import audit_inputs


class PilotInputTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.folder = self.root/'data/review/pilot'
        self.folder.mkdir(parents=True)
        self.text = 'Fixture facts.\nFixture decision.'
        self.cut = self.text.index('Fixture decision')
        source = self.root/'data/source.txt'
        source.write_text(self.text)
        (self.folder/'case-source.txt').write_text(self.text)
        self.put('source-record.json', {'case_id':'fixture:1', 'facts':self.text[:self.cut],
                                      'decision_text':self.text[self.cut:]})
        self.put('validation.json', {'status':'passed'})
        (self.folder/'README.md').write_text('Synthetic fixture')
        release = self.root/'data/release'
        release.mkdir()
        (release/'release-manifest.json').write_text('{}')
        self.manifest = {'case_id':'fixture:1', 'source':{'uri':'data/source.txt',
            'source_id':'source:fixture', 'sha256':sha256(source)},
            'release':'data/release', 'release_manifest_sha256':sha256(release/'release-manifest.json'),
            'feature_input_span':{'start':0,'end':self.cut},
            'decision_input_span':{'start':self.cut,'end':len(self.text)},'references':[]}
        for kind, field, a, b in [('features','facts',0,self.cut),
                                  ('decision','decision_text',self.cut,len(self.text))]:
            self.put(kind+'.input.json', {'case_id':'fixture:1','source_start':a,
                'source_end':b,'text':self.text[a:b]})
            self.put(kind+'.output.schema.json', {'type':'object'})
            (self.folder/('prompt-'+kind+'.md')).write_text('Extract only the supplied passage.')
            self.manifest['references'].append({'subject_id':'fixture:1','source_id':'source:fixture',
                'field':field,'char_start':a,'char_end':b,'role':'source_text','order':0})

    def put(self, name, value):
        (self.folder/name).write_text(json.dumps(value))

    def seal(self):
        self.manifest['files'] = {p.name:{'bytes':p.stat().st_size,'sha256':sha256(p)}
            for p in self.folder.iterdir() if p.name != 'manifest.json'}
        self.put('manifest.json', self.manifest)
        return sha256(self.folder/'manifest.json')

    def audit(self):
        return audit_inputs(self.root, 'data/review/pilot', self.seal())

    def test_valid_audit_never_approves_content(self):
        result = self.audit()
        self.assertEqual(result['files_checked'], 10)
        self.assertFalse(result['model_called'])
        self.assertFalse(result['verified'])
        self.assertTrue(result['semantic_review_required'])
        self.assertFalse(result['leakage_freedom_verified'])

    def test_stale_manifest_pin_and_source_rejected(self):
        self.seal()
        with self.assertRaises(ValueError):
            audit_inputs(self.root, 'data/review/pilot', '0'*64)
        (self.root/'data/source.txt').write_text('manual edit')
        with self.assertRaises(ValueError):
            self.audit()

    def test_changed_artifact_rejected_without_resealing(self):
        pin = self.seal()
        (self.folder/'prompt-features.md').write_text('changed')
        with self.assertRaises(ValueError):
            audit_inputs(self.root, 'data/review/pilot', pin)

    def test_resealed_wrong_passage_and_case_rejected(self):
        self.put('features.input.json', {'case_id':'other','source_start':0,
            'source_end':self.cut,'text':self.text[:self.cut]})
        with self.assertRaises(ValueError):
            self.audit()

    def test_reference_mismatch_rejected(self):
        self.manifest['references'][0]['char_end'] -= 1
        with self.assertRaises(ValueError):
            self.audit()

    def test_external_source_rejected(self):
        self.manifest['source']['uri'] = '../outside.txt'
        with self.assertRaises(ValueError):
            self.audit()


if __name__ == '__main__':
    unittest.main()
