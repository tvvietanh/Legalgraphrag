"""Real candidate-layer integration on synthetic evidence, without paid models."""
from copy import deepcopy
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.candidate_kb import build,LexicalFeatureEmbedding,ExtractivePreview,fact_layer,literal_rule_layer
from vnlegal.rag.corpus import build_corpus,load_corpus
from vnlegal.rag.storage import write_json,write_rows,file_digest,digest,read_json
from vnlegal.graph import GraphSnapshot


class CandidateKBTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.package=self.root/'package';self.package.mkdir()
        self.documents=[];self.records=[]
        for cid in ('a','b'):
            text=f'Người {cid.upper()} giao vật giả lập.';sid='source:'+cid
            self.documents.append(dict(source_id=sid,text=text,kind='case',case_id=cid,matter_group_id='document:'+cid,verified=False,entity_ids=[cid+':actor:a1']))
            parsed=dict(actors=[dict(actor_id='a1',mention_as_written=cid.upper(),role='other',evidence_ids=['s1'])],
                events=[dict(event_id='e1',actor_ids=['a1'],action_text=text,sequence=1,evidence_ids=['s1'])],
                features={key:[] for key in ['defendant_info','criminal_acts','victim_property_details','intent_remorse']})
            parsed['features']['criminal_acts']=[dict(feature_id='f1',text=text,event_ids=['e1'],evidence_ids=['s1'])]
            self.records.append(dict(case_id=cid,source_id=sid,passage=dict(text=text,source_start=0,source_end=len(text)),
                bundle=dict(segments=[dict(segment_id='s1',start=0,end=len(text),text=text)]),output=parsed))
        self.documents.append(dict(source_id='law:fixture',kind='law',verified=False,document_id='law1',law_version='v1',article='1',title='Luật giả lập',text='Điều 1. Luật giả lập.\n1. Nội dung thứ nhất.\na) Chi tiết giả lập.\n2. Nội dung thứ hai.'))
        build_corpus(self.documents,self.package/'corpus')
        _,self.documents,_=load_corpus(self.package/'corpus')
        write_rows(self.package/'extraction-records.jsonl',self.records)
        write_json(self.package/'manifest.json',dict(files={'extraction-records.jsonl':file_digest(self.package/'extraction-records.jsonl')}))
        self.benchmark=self.root/'benchmark';self.benchmark.mkdir()
        q=dict(query_id='q1',question='Nội dung giả lập',gold_answers=['DO NOT INDEX THIS GOLD'],gold_source_ids=['law:fixture'],excluded_case_ids=[],excluded_group_ids=[])
        for split in ('dev','test'):write_rows(self.benchmark/(split+'.jsonl'),[q])
        m=dict(schema_version='vnlegal.benchmark.v1',files={s+'.jsonl':file_digest(self.benchmark/(s+'.jsonl')) for s in ('dev','test')});m['benchmark_id']=digest(m);write_json(self.benchmark/'manifest.json',m)

    def test_local_lexical_model_is_pinned_and_not_claimed_semantic(self):
        a=LexicalFeatureEmbedding(['alpha beta','gamma']);b=LexicalFeatureEmbedding(['gamma','alpha beta'])
        self.assertEqual(a.revision,b.revision)
        self.assertEqual(a.embed('alpha'),b.embed('alpha'))
        self.assertIn('not_semantic',a.scientific_status)
        self.assertNotEqual(a.revision,LexicalFeatureEmbedding(['alpha changed']).revision)
        self.assertFalse(ExtractivePreview.outputs_verified)

    def test_fact_ids_do_not_merge_same_local_actor_id_across_cases(self):
        before=deepcopy(self.records);graph,_=fact_layer(self.documents,self.records)
        self.assertIn('a:actor:a1',graph.nodes);self.assertIn('b:actor:a1',graph.nodes)
        self.assertEqual(graph.validate()['verified_nodes'],0)
        self.assertEqual(self.records,before)
        self.records[0]['bundle']['segments'][0]['text']='wrong quote'
        with self.assertRaisesRegex(ValueError,'Entity evidence changed'):fact_layer(self.documents,self.records)

    def test_rule_hierarchy_is_literal_and_has_no_approved_checklists(self):
        graph=literal_rule_layer(self.documents)
        self.assertEqual(len(graph.query('LawClauseVersion')),2)
        self.assertEqual(len(graph.query('LawPointVersion')),1)
        self.assertEqual(graph.metadata['checklist_coverage'],0)
        self.assertFalse(graph.metadata['law_effective_dates_verified'])
        self.assertTrue(all(not n['verified'] for n in graph.nodes.values()))

    def test_ambiguous_repeated_clause_labels_are_not_guessed(self):
        documents=deepcopy(self.documents);law=next(d for d in documents if d['kind']=='law')
        law['text']='Điều 1.\n1. Một.\n1. Hai.'
        from hashlib import sha256
        law['text_sha256']=sha256(law['text'].encode()).hexdigest()
        graph=literal_rule_layer(documents)
        self.assertEqual(len(graph.query('LawClauseVersion')),0)
        self.assertEqual(len(graph.metadata['literal_parse_notes']),1)

    def test_full_offline_build_preserves_scope_and_review_gates(self):
        report=build(self.root,self.package,self.benchmark,self.root/'kb')
        self.assertEqual(report['case_documents'],2)
        self.assertEqual(report['smoke_retrievals'],2)
        self.assertEqual(report['index_backend'],'tfidf')
        graph=GraphSnapshot.load(self.root/'kb/bound-candidate.json')
        self.assertFalse(graph.metadata['production_ready'])
        self.assertEqual(graph.validate()['verified_nodes'],0)
        for variant in ('graph-agent1','graph-agent2','graph-agent3','legalgraphrag'):
            self.assertEqual(report['experiment_readiness'][variant],['project_graph_not_reviewed_for_production'])
        self.assertNotIn('DO NOT INDEX THIS GOLD',(self.root/'kb/bound-candidate.json').read_text())
        with self.assertRaises(FileExistsError):build(self.root,self.package,self.benchmark,self.root/'kb')


if __name__=='__main__':unittest.main()
