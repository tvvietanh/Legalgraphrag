"""Synthetic frozen-evidence, revalidation and human-review safety tests."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from vnlegal import pass_snapshot as snapshot
from vnlegal.extraction_batch import narrative_segments


class PassSnapshotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.run = self.root / 'data/runs/request-fixture'
        self.folder = self.run / 'responses/id'
        self.folder.mkdir(parents=True)
        self.inputs = self.run / 'input-cohort/inputs/fixture-1'
        self.inputs.mkdir(parents=True)
        self.source = self.root / 'data/source.txt'
        text = 'A đi bộ.'
        self.source.write_text(text)
        passage = dict(case_id='fixture:1', text=text, source_start=0, source_end=len(text))
        bundle = narrative_segments(passage, text)
        source = dict(uri='data/source.txt', sha256=snapshot.sha256(self.source.read_bytes()).hexdigest())
        snapshot.write(self.inputs / 'source-map.json', dict(case_id='fixture:1', source=source, passage=passage, bundle=bundle))
        snapshot.write(self.inputs / 'request.json', dict(role='fixture', content=text))
        self.output = dict(case_id='fixture:1', actors=[],
            events=[dict(event_id='e1', actor_ids=[], action_text=text, sequence=1, evidence_ids=['s0001'])],
            features={k: [] for k in ['defendant_info','criminal_acts','victim_property_details','intent_remorse']},
            unknowns=[], warnings=[])
        self.output['features']['criminal_acts'] = [dict(feature_id='f1', text=text, event_ids=['e1'], evidence_ids=['s0001'])]
        snapshot.write(self.folder / 'output.json', self.output)
        snapshot.write(self.folder / 'validation.json', dict(status='technical_pass'))
        self.row = dict(case_id='fixture:1', status='technical_pass', request_id='id', response_received=True,
                        artifact_dir=str(self.folder.relative_to(self.root)))
        snapshot.write(self.folder / 'metadata.json', self.row)
        (self.folder / 'raw-content.txt').write_text(json.dumps(self.output))
        snapshot.write(self.run / 'summary.json', dict(rows=[self.row]))
        entry = dict(case_id='fixture:1', request=str((self.inputs/'request.json').relative_to(self.root)), source=source,
                     request_sha256=snapshot.sha256((self.inputs/'request.json').read_bytes()).hexdigest(),
                     source_map_sha256=snapshot.sha256((self.inputs/'source-map.json').read_bytes()).hexdigest())
        snapshot.write_rows(self.run/'input-cohort/selection.jsonl', [entry])
        origin = dict(case_id='fixture:1', request_id='id', workspace='before-split',
                      summary='data/runs/request-fixture/summary.json', artifact_dir=self.row['artifact_dir'])
        self.inventory = self.root/'inventory.jsonl'
        snapshot.write_rows(self.inventory, [dict(case_id='fixture:1', preferred_record=origin, records=[origin])])
        self.dest = self.root/'data/kb/test-snapshot'

    def freeze(self):
        return snapshot.freeze(self.root, self.inventory, self.dest)

    def test_frozen_sources_survive_changes_to_original_and_review_stays_pending(self):
        self.freeze()
        self.source.write_text('Changed live source')
        report = snapshot.audit(self.dest)
        self.assertEqual(report['revalidation_counts'], {'technical_pass':1})
        self.assertFalse(report['production_ready'])
        self.assertFalse(report['stage_c_started'])
        self.assertEqual(report['sample_cases'], 1)
        self.assertIn('CHƯA RÀ SOÁT', next((self.dest/'human-review').glob('001-*.md')).read_text())
        with self.assertRaises(FileExistsError):snapshot.audit(self.dest)

    def test_changed_frozen_object_is_rejected_before_review(self):
        self.freeze()
        case = snapshot.rows(self.dest/'cases.jsonl')[0]
        (self.dest/case['refs']['source_text']['path']).write_text('tampered')
        with self.assertRaisesRegex(ValueError, 'Changed frozen object'):snapshot.audit(self.dest)
        self.assertFalse((self.dest/'audit').exists())

    def test_unsupported_source_literal_is_quarantined_without_fixing_output(self):
        self.output['events'][0]['object_as_written'] = 'absent object'
        snapshot.write(self.folder/'output.json', self.output)
        self.freeze()
        report = snapshot.audit(self.dest)
        self.assertEqual(report['revalidation_counts'], {'validation_failed':1})
        self.assertEqual(report['sample_failed'],1)
        self.assertEqual((self.dest/'audit/eligible-case-ids.txt').read_text(), '')
        self.assertEqual(snapshot.read(self.folder/'output.json'),self.output)

    def test_legacy_case_folder_can_be_resolved_without_changing_original_summary(self):
        inventory = snapshot.rows(self.inventory)
        inventory[0]['preferred_record']['artifact_dir'] = None
        self.inventory.unlink();snapshot.write_rows(self.inventory, inventory)
        self.folder.rename(self.run/'responses/fixture-1')
        manifest = self.freeze()
        self.assertEqual(manifest['recovered_legacy_layouts'],1)
        self.assertEqual(snapshot.audit(self.dest)['revalidation_counts'], {'technical_pass':1})

    def test_nonblocking_validator_flags_are_not_promoted_to_rejections(self):
        text='A nhận 10.000 đồng.'
        self.source.write_text(text)
        mapping=snapshot.read(self.inputs/'source-map.json')
        mapping['passage'].update(text=text, source_end=len(text))
        mapping['bundle']=narrative_segments(mapping['passage'],text)
        mapping['source']['sha256']=snapshot.sha256(self.source.read_bytes()).hexdigest()
        snapshot.write(self.inputs/'source-map.json',mapping)
        entry=snapshot.rows(self.run/'input-cohort/selection.jsonl')[0]
        entry['source']=mapping['source'];entry['source_map_sha256']=snapshot.sha256((self.inputs/'source-map.json').read_bytes()).hexdigest()
        (self.run/'input-cohort/selection.jsonl').unlink();snapshot.write_rows(self.run/'input-cohort/selection.jsonl',[entry])
        self.freeze();report=snapshot.audit(self.dest)
        self.assertEqual(report['revalidation_counts'], {'technical_pass':1})
        self.assertGreater(report['flag_counts'].get('possible_omission',0),0)

    def test_stratified_sampling_is_deterministic_and_unique(self):
        values=[dict(case_id=f'fixture:{i}',origin=dict(workspace='fixture',summary=f'data/runs/run-{i%5}/summary.json'),
                     length_bucket=['short','medium','long'][i%3]) for i in range(200)]
        a=snapshot.stratified(values,100,123);b=snapshot.stratified(list(reversed(values)),100,123)
        self.assertEqual(a,b)
        self.assertEqual(len({x['case_id'] for x in a}),100)
        self.assertEqual(len({x['origin']['summary'] for x in a}),5)

    def test_snapshot_rejects_duplicate_inventory_and_overwrite(self):
        self.freeze()
        with self.assertRaises(FileExistsError):self.freeze()
        records=snapshot.rows(self.inventory);self.inventory.unlink();snapshot.write_rows(self.inventory, records*2)
        with self.assertRaises(ValueError):snapshot.freeze(self.root,self.inventory,self.root/'data/kb/other')


if __name__ == '__main__':unittest.main()
