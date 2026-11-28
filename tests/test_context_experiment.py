from copy import deepcopy
from pathlib import Path
import sys
import unittest
from jsonschema import Draft202012Validator

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.context_experiment import context_bundle,extraction_schema,critique_schema,validate_extraction,change_metrics,DIMENSIONS


class ContextExperimentTests(unittest.TestCase):
    def fixture(self):
        source='N lấy xe. Cáo trạng truy tố N. N giấu xe. Người này về nhà.'
        passage={'source_start':0,'source_end':len(source),'text':source}
        bundle=context_bundle(passage,source);a=bundle['segments'][0]['segment_id'];b=bundle['segments'][1]['segment_id']
        value={'case_id':'fixture','actors':[{'actor_id':'a1','mention_as_written':'N','role':'unclear','evidence_ids':[a]}],
            'events':[{'event_id':'e1','actor_ids':['a1'],'action_text':'Lấy xe','sequence':1,'evidence_ids':[a]}],
            'features':{k:[] for k in DIMENSIONS},'unknowns':[],'warnings':[]}
        value['features']['criminal_acts']=[{'feature_id':'f1','text':'Lấy xe','event_ids':['e1'],'evidence_ids':[a]}]
        return source,bundle,value
    def test_filtered_context_does_not_link_through_excluded_segment(self):
        _,bundle,_=self.fixture()
        self.assertEqual(len(bundle['excluded']),1)
        self.assertIsNone(bundle['segments'][0]['next_id'])
        self.assertIsNone(bundle['segments'][1]['previous_id'])
        self.assertFalse(bundle['leakage_freedom_verified'])
    def test_valid_output_stays_candidate(self):
        source,bundle,value=self.fixture();qc=validate_extraction(value,bundle,source,'fixture')
        self.assertFalse(qc['verified']);self.assertEqual(qc['feature_count'],1)
    def test_unknown_actor_and_event_rejected(self):
        source,bundle,value=self.fixture()
        for kind in ['actor','event']:
            bad=deepcopy(value)
            if kind=='actor':bad['events'][0]['actor_ids']=['missing']
            else:bad['features']['criminal_acts'][0]['event_ids']=['missing']
            with self.assertRaises(ValueError):validate_extraction(bad,bundle,source,'fixture')
    def test_excluded_source_cannot_be_cited(self):
        source,bundle,value=self.fixture();value['actors'][0]['evidence_ids']=[bundle['excluded'][0]['segment_id']]
        with self.assertRaises(ValueError):validate_extraction(value,bundle,source,'fixture')
    def test_literal_and_source_mutations_rejected(self):
        source,bundle,value=self.fixture();value['actors'][0]['mention_as_written']='invented'
        with self.assertRaises(ValueError):validate_extraction(value,bundle,source,'fixture')
        with self.assertRaises(ValueError):validate_extraction(value,bundle,source+' changed','fixture')
    def test_counts_are_not_semantic_scores(self):
        source,bundle,value=self.fixture();bad=deepcopy(value);f=deepcopy(bad['features']['criminal_acts'][0]);f['feature_id']='f2';bad['features']['criminal_acts'].append(f)
        qc=validate_extraction(bad,bundle,source,'fixture');self.assertEqual(qc['exact_normalized_duplicate_features'],1)
        self.assertFalse(change_metrics(value,bad)['semantic_improvement_verified'])
    def test_schemas_are_valid(self):
        Draft202012Validator.check_schema(extraction_schema('fixture'));Draft202012Validator.check_schema(critique_schema('fixture'))


if __name__=='__main__':unittest.main()
