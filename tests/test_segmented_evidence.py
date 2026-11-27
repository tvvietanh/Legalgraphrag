from copy import deepcopy
import json
from pathlib import Path
import sys
import unittest
from jsonschema import ValidationError

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from vnlegal.segmented_evidence import segment_passage,materialize,wire_schema,schema_for_case


class SegmentTests(unittest.TestCase):
    def test_new_case_never_inherits_pilot_identity(self):
        template=deepcopy(self.schema)
        template['properties']['case_id']={'const':'synthetic:old'}
        bound=schema_for_case(template,'synthetic:new')
        value=deepcopy(self.value);value['case_id']='synthetic:new'
        passage=dict(self.p,case_id='synthetic:new')
        materialize(value,'features',bound,passage,self.source,self.bundle)
        self.assertEqual(template['properties']['case_id'],{'const':'synthetic:old'})
        value['case_id']='synthetic:old'
        with self.assertRaises(ValidationError):
            materialize(value,'features',bound,passage,self.source,self.bundle)
    def setUp(self):
        self.source='Prefix. '+'N lấy xe. Giá trị 9.600.000 đồng; không suy thêm.\r\nN lấy xe.'+' Suffix.'
        self.a=8;self.b=len(self.source)-8
        self.p={'case_id':'cbba:59552','source_start':self.a,'source_end':self.b,'text':self.source[self.a:self.b]}
        self.schema=json.loads((ROOT/'schemas/enrichment/features.output.schema.json').read_text())
        self.bundle=segment_passage(self.p,self.source)
        self.value={'case_id':self.p['case_id'],'features':{k:[] for k in self.schema['properties']['features']['properties']},
                    'warnings':[]}
        self.value['features']['criminal_acts']=[{'text':'N lấy xe.','segment_ids':['s0001']}]
    def test_exact_unicode_offsets_and_duplicate_text_has_distinct_ids(self):
        rows=self.bundle['segments']
        self.assertEqual(rows[0]['text'],rows[-1]['text'])
        self.assertNotEqual(rows[0]['segment_id'],rows[-1]['segment_id'])
        for row in rows:self.assertEqual(row['text'],self.source[row['start']:row['end']])
        self.assertEqual(''.join(''.join(row['text'].split()) for row in rows),''.join(self.p['text'].split()))
    def test_final_schema_unchanged_and_no_duplicate_quote(self):
        original=deepcopy(self.schema);value,checks=materialize(self.value,'features',self.schema,self.p,self.source,self.bundle)
        self.assertEqual(self.schema,original)
        self.assertEqual(set(value['evidence'][0]),{'dimension','index','start','end'})
        self.assertFalse(checks['verified']);self.assertTrue(checks['semantic_review_required'])
    def test_select_later_duplicate_without_guessing_find(self):
        self.value['features']['criminal_acts'][0]['segment_ids']=[self.bundle['segments'][-1]['segment_id']]
        value,_=materialize(self.value,'features',self.schema,self.p,self.source,self.bundle)
        self.assertGreater(value['evidence'][0]['start'],self.a)
    def test_stale_map_and_unknown_id_rejected(self):
        bad=deepcopy(self.bundle);bad['segments'][0]['start']+=1
        with self.assertRaises((ValueError,ValidationError)):materialize(self.value,'features',self.schema,self.p,self.source,bad)
        self.value['features']['criminal_acts'][0]['segment_ids']=['missing']
        with self.assertRaises((ValueError,ValidationError)):materialize(self.value,'features',self.schema,self.p,self.source,self.bundle)
    def test_more_than_three_ids_across_multiple_evidence_rows_rejected(self):
        ids=[r['segment_id'] for r in self.bundle['segments']]
        self.assertGreaterEqual(len(ids),4)
        self.value['features']['criminal_acts'][0]['segment_ids']=ids
        with self.assertRaises((ValueError,ValidationError)):materialize(self.value,'features',self.schema,self.p,self.source,self.bundle)
    def test_duplicate_support_rejected(self):
        self.value['features']['criminal_acts'][0]['segment_ids']=['s0001','s0001']
        with self.assertRaises((ValueError,ValidationError)):materialize(self.value,'features',self.schema,self.p,self.source,self.bundle)
    def test_noncontiguous_support_stays_separate(self):
        self.value['features']['criminal_acts'][0]['segment_ids']=['s0001',self.bundle['segments'][-1]['segment_id']]
        value,_=materialize(self.value,'features',self.schema,self.p,self.source,self.bundle)
        self.assertEqual(len(value['evidence']),2)
    def test_long_unicode_segment_is_bounded_without_losing_text(self):
        text=('Từ tiếng Việt e\u0301 lặp lại ')*50
        p={'source_start':0,'source_end':len(text),'text':text}
        bundle=segment_passage(p,text,40)
        self.assertTrue(all(len(r['text'])<=40 for r in bundle['segments']))
        self.assertEqual(''.join(''.join(r['text'].split()) for r in bundle['segments']),''.join(text.split()))
    def test_adjacent_ids_merge_without_dropping_source_gap(self):
        self.value['features']['criminal_acts'][0]['segment_ids']=['s0001','s0002']
        value,_=materialize(self.value,'features',self.schema,self.p,self.source,self.bundle)
        self.assertEqual(len(value['evidence']),1)
        self.assertEqual(value['evidence'][0]['end'],self.bundle['segments'][1]['end'])
    def test_inline_feature_cannot_omit_support_ids(self):
        del self.value['features']['criminal_acts'][0]['segment_ids']
        with self.assertRaises(ValidationError):
            materialize(self.value,'features',self.schema,self.p,self.source,self.bundle)
    def test_decision_literals_still_must_match_exact_selected_segment(self):
        source='N. Tội giả định theo Điều 1 73.'
        passage={'case_id':'cbba:59552','source_start':0,'source_end':len(source),'text':source}
        bundle=segment_passage(passage,source)
        schema=json.loads((ROOT/'schemas/enrichment/decision.output.schema.json').read_text())
        value={'case_id':'cbba:59552','defendants':[{'local_id':'D1','name_as_written':'N'}],
               'charges':[],'law_mentions':[{'defendant_local_id':'D1','mention_as_written':'Điều 1 73','role':'cited'}],
               'evidence':[{'collection':'defendants','index':0,'segment_ids':['s0001']},
                           {'collection':'law_mentions','index':0,'segment_ids':['s0002']}],'warnings':[]}
        result,_=materialize(value,'decision',schema,passage,source,bundle)
        self.assertEqual(result['law_mentions'][0]['mention_as_written'],'Điều 1 73')
        value['law_mentions'][0]['mention_as_written']='Điều 173'
        with self.assertRaises(ValueError):materialize(value,'decision',schema,passage,source,bundle)


if __name__=='__main__':unittest.main()
