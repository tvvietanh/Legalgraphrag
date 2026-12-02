"""Synthetic metric, leakage and QA contract checks; no source case text or APIs."""
from collections import Counter
import io
import json
from pathlib import Path
from types import SimpleNamespace
from tempfile import TemporaryDirectory
from unittest.mock import patch
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.benchmark_sources import collect
from vnlegal.research_metrics import bootstrap_difference,retrieval_metrics,semantic_metrics,summary,judgment_schema
from vnlegal.research_qa import execute,validate_answer,RecordedLocalModel,VARIANTS,CandidateGraphRetrieval,ANSWER_SCHEMA
from vnlegal.rag.storage import write_json
from vnlegal.rag.storage import read_json,digest
from vnlegal.research_reuse import reuse_retrieval


class MetricsTests(unittest.TestCase):
    def test_judge_schema_bounds_claims_references_and_citation_keys(self):
        from jsonschema import validate,ValidationError
        from copy import deepcopy
        schema=judgment_schema([dict(text='Synthetic',citations=['c1'])],1)
        item=dict(context='supported',reference='supported',reference_ids=[0],citation_supported=True,
                  premises_supported=True,citation_verdicts={'c1':True})
        value=dict(verdicts=dict(claim_0=item))
        validate(value,schema)
        for bad in ('foreign_claim','foreign_citation','foreign_reference'):
            altered=deepcopy(value)
            if bad=='foreign_claim':altered['verdicts']['claim_1']=item
            elif bad=='foreign_citation':altered['verdicts']['claim_0']['citation_verdicts']['foreign']=True
            else:altered['verdicts']['claim_0']['reference_ids']=[1]
            with self.assertRaises(ValidationError):validate(altered,schema)

    def test_known_ranks_deduplicate_and_separate_qrel_levels(self):
        scores=retrieval_metrics(['wrong','a','a'],['a'],'article')
        self.assertEqual(scores['article_recall@1'],0)
        self.assertEqual(scores['article_recall@3'],1)
        self.assertEqual(scores['article_mrr'],.5)
        self.assertEqual(scores['article_all_gold_in_context'],1)
        self.assertNotIn('document_recall@5',scores)

    def test_claim_denominators_and_unknown_are_not_approval(self):
        claims=[dict(text='Synthetic claim',citations=['c1']),dict(text='Another synthetic claim',citations=['c2'])]
        verdicts=[dict(context='supported',reference='supported',reference_ids=[0],citation_supported=True,
                       premises_supported=True,citation_verdicts={'c1':True}),
                  dict(context='unknown',reference='contradicted',reference_ids=[],citation_supported=False,
                       premises_supported=False,citation_verdicts={'c2':False})]
        scores=semantic_metrics(claims,verdicts,2)
        for key in ('faithfulness','claim_correctness_precision','claim_correctness_recall',
                    'claim_correctness_f1','citation_support_precision','unsupported_premise_rate'):
            self.assertEqual(scores[key],.5)
        self.assertIsNone(scores['legal_applicability_accuracy'])
        self.assertEqual(scores['contradiction_rate'],0)
        verdicts[1]['reference_ids']=[2]
        with self.assertRaises(ValueError):semantic_metrics(claims,verdicts,2)

    def test_empty_claims_do_not_get_perfect_faithfulness(self):
        scores=semantic_metrics([],[],0)
        self.assertIsNone(scores['faithfulness'])
        self.assertIsNone(scores['claim_correctness_f1'])

    def test_paired_ci_uses_only_shared_observed_pairs(self):
        value=bootstrap_difference({'a':1,'b':None,'c':0},{'a':0,'b':1},samples=100)
        self.assertEqual(value,dict(n=1,mean=1,ci95=[1,1]))

    def test_statuses_and_missing_scores_are_visible(self):
        value=summary([dict(variant='vector',status='request_error',metrics={}),
                       dict(variant='vector',status='completed',metrics={'faithfulness':.5})])['vector']
        self.assertEqual(value['answer_coverage'],.5)
        self.assertEqual(value['metrics']['faithfulness'],dict(n=1,mean=.5))


class SourceTests(unittest.TestCase):
    def test_cross_split_duplicates_and_missing_qrels_are_rejected(self):
        docs=[dict(kind='law',document_id='synthetic-law',article='1',source_id='law:1')]
        context={'document':'Bộ luật hình sự synthetic','Số hiệu:':'synthetic-law','điều':'1'}
        row=dict(question='Synthetic question',answer='Synthetic reference',link='https://example.test/one',contexts={'0':context})
        questions,links,excluded=set(),set(),Counter()
        first=collect({'1':row},'test',docs,seen_questions=questions,seen_links=links,excluded=excluded)
        self.assertEqual(len(first),1)
        self.assertEqual(collect({'2':row},'train',docs,seen_questions=questions,seen_links=links,excluded=excluded),[])
        bad=dict(row,question='Other question',link='https://example.test/two',contexts={'0':dict(context,**{'điều':'999'})})
        self.assertEqual(collect({'3':bad},'train',docs,seen_questions=questions,seen_links=links,excluded=excluded),[])
        self.assertEqual(excluded['unmapped_or_mixed_granularity'],1)


class ReuseTests(unittest.TestCase):
    def test_reuse_preserves_source_and_rejects_span_drift(self):
        with TemporaryDirectory() as temporary:
            root=Path(temporary);source=root/'old/dev';folder=root/'new/dev';index=root/'index'
            source.mkdir(parents=True);folder.mkdir(parents=True);index.mkdir()
            old=dict(adapter='synthetic',split='dev',questions=1,top_k=5,max_context_chars=10000,
                benchmark_id='benchmark',corpus_manifest_sha256='corpus',index_manifest_sha256='index',
                graph_sha256='graph',experiment_id='old')
            manifest=dict(old,experiment_id='new')
            write_json(source/'manifest.json',old);write_json(source/'report.json',dict(retrieval_complete=True,retrieval_records=3))
            write_json(index/'manifest.json',dict(model_id='synthetic',revision='pin'))
            (source/'retrieval').mkdir()
            q=dict(query_id='q1',gold_source_ids=['s1'],qrel_level='article')
            context=dict(chunk_id='c1',source_id='s1',start=0,end=9,text='Synthetic')
            for family in ('vector','naive-graph','project-graph'):
                write_json(source/'retrieval'/(digest(['q1',family])+'.json'),dict(query_id='q1',family=family,
                    experiment_id='old',corpus_snapshot='snapshot',context=[context],ranked_source_ids=['s1'],
                    metrics=retrieval_metrics(['s1'],['s1'],'article'),seconds=1.))
            fake=SimpleNamespace(manifest=dict(snapshot_id='snapshot'),chunk_by_id={'c1':dict(context)},
                sources={'s1':dict(text='Synthetic')})
            paths=dict(corpus=root/'corpus',index=index)
            with patch('vnlegal.research_reuse.Retriever',return_value=fake):
                receipt=reuse_retrieval(root,paths,source,folder,manifest,[q])
                self.assertEqual(receipt['records'],3);self.assertEqual(receipt['new_embedding_inferences'],0)
                for path in (source/'retrieval').glob('*.json'):
                    self.assertEqual(read_json(path)['experiment_id'],'old')
                    self.assertEqual(read_json(folder/'retrieval'/path.name)['experiment_id'],'new')
                original=next((source/'retrieval').glob('*.json'));row=read_json(original)
                row['context'][0]['text']='Tampered!';write_json(original,row)
                with self.assertRaisesRegex(ValueError,'span or exclusion changed'):
                    reuse_retrieval(root,paths,source,folder,manifest,[q])

    def test_reuse_requires_identical_retrieval_inputs(self):
        with TemporaryDirectory() as temporary:
            root=Path(temporary);source=root/'old';source.mkdir();folder=root/'new'
            write_json(source/'manifest.json',dict(corpus_manifest_sha256='old'))
            with self.assertRaisesRegex(ValueError,'inputs or protocol changed'):
                reuse_retrieval(root,{},source,folder,dict(corpus_manifest_sha256='new'),[])


class FakeModel:
    def __init__(self):self.payloads=[]
    def generate(self,role,payload,schema,**kwargs):
        self.payloads.append((role,payload))
        if role in ('researcher','auditor'):return dict(selected_chunk_ids=['chunk:1'])
        return dict(answer='Synthetic answer.',abstain=False,claims=[dict(text='Synthetic claim.',citations=['chunk:1'])])


class QATests(unittest.TestCase):
    def test_schema_requires_consistent_abstention(self):
        from jsonschema import validate,ValidationError
        validate(dict(abstain=True,claims=[]),ANSWER_SCHEMA)
        validate(dict(abstain=False,claims=[dict(text='Synthetic',citations=['c1'])]),ANSWER_SCHEMA)
        for value in (dict(abstain=False,claims=[]),dict(abstain=True,claims=[dict(text='Synthetic',citations=['c1'])])):
            with self.assertRaises(ValidationError):validate(value,ANSWER_SCHEMA)

    def test_uncertain_local_request_is_not_repeated(self):
        class Tokens:
            def encode(self,text):return SimpleNamespace(ids=[1])
        with TemporaryDirectory() as temporary:
            model=RecordedLocalModel(temporary,'pin',tokenizer=Tokens())
            model.check=lambda:None
            with patch('vnlegal.research_qa.urllib.request.urlopen',side_effect=TimeoutError) as post:
                with self.assertRaises(TimeoutError):model.generate('test',{},dict(type='object'))
                self.assertEqual(post.call_count,1)
                with self.assertRaisesRegex(ValueError,'Uncertain local request'):
                    model.generate('test',{},dict(type='object'))
                self.assertEqual(post.call_count,1)

    def test_local_receipt_replay_checks_raw_hash(self):
        class Tokens:
            def encode(self,text):return SimpleNamespace(ids=[1])
        raw=json.dumps(dict(done=True,done_reason='stop',prompt_eval_count=10,
            message=dict(content='{}'),eval_count=1)).encode()
        with TemporaryDirectory() as temporary:
            model=RecordedLocalModel(temporary,'pin',tokenizer=Tokens());model.check=lambda:None
            with patch('vnlegal.research_qa.urllib.request.urlopen',return_value=io.BytesIO(raw)) as post:
                self.assertEqual(model.generate('test',{},dict(type='object')), {})
                self.assertEqual(model.generate('test',{},dict(type='object')), {})
                self.assertEqual(post.call_count,1);self.assertEqual(model.replays,1)
                receipt=next(Path(temporary).glob('*/completed.json'));saved=read_json(receipt)
                write_json(receipt,dict(saved,value=dict(tampered=True)))
                with self.assertRaisesRegex(ValueError,'receipt differs'):
                    model.generate('test',{},dict(type='object'))
                write_json(receipt,saved)
                next(Path(temporary).glob('*/raw.json')).write_bytes(b'tampered')
                with self.assertRaisesRegex(ValueError,'response changed'):
                    model.generate('test',{},dict(type='object'))
                self.assertEqual(post.call_count,1)

    def test_graph_binding_exclusions_and_bounds(self):
        chunks=[dict(chunk_id='c1',source_id='s1',case_id='case1',matter_group_id='g1'),
                dict(chunk_id='c2',source_id='s2',case_id='case2',matter_group_id='g2'),
                dict(chunk_id='c3',source_id='s3',case_id='case3',matter_group_id='g3')]
        retriever=SimpleNamespace(manifest=dict(snapshot_id='snapshot'),sources={s:None for s in ('s1','s2','s3')},
            chunks=chunks,_scores=lambda question:{0:1.,1:.9,2:.8})
        graph=SimpleNamespace(metadata=dict(corpus_snapshot='snapshot'),
            nodes={k:dict(provenance=[dict(source_id=s)]) for k,s in [('n1','s1'),('n2','s2'),('n3','s3')]},
            edges={'e1':dict(source='n1',target='n3')})
        candidate=CandidateGraphRetrieval(graph,retriever)
        found=candidate.retrieve('Synthetic',excluded_case_ids=['case1'],excluded_group_ids=['g2'])
        self.assertEqual([c['source_id'] for c in found],['s3'])
        self.assertEqual(len(candidate.retrieve('Synthetic',top_k=1)),1)
        with self.assertRaises(ValueError):candidate.retrieve('Synthetic',top_k=0)
        graph.metadata['corpus_snapshot']='different'
        with self.assertRaises(ValueError):CandidateGraphRetrieval(graph,retriever)

    def test_all_variants_have_no_gold_or_label_leakage(self):
        q=dict(question='Synthetic question?',gold_answers=['SECRET_REFERENCE'],gold_source_ids=['SECRET_QREL'],event_date=None)
        contexts=[dict(chunk_id='chunk:1',source_id='law:1',text='Synthetic evidence.',start=0,end=19)]
        for variant in VARIANTS:
            model=FakeModel()
            answer,used,trace=execute(q,variant,contexts,model)
            self.assertFalse(answer['abstain'])
            self.assertTrue(trace)
            self.assertNotIn('SECRET_',repr(model.payloads))
            self.assertEqual(used,contexts)

    def test_foreign_citation_and_fake_abstention_are_rejected(self):
        with self.assertRaises(ValueError):validate_answer(dict(answer='x',abstain=False,claims=[dict(text='x',citations=['foreign'])]),[])
        with self.assertRaises(ValueError):validate_answer(dict(answer='hidden answer',abstain=True,claims=[]),[])

    def test_remote_backend_is_not_allowed(self):
        with self.assertRaises(ValueError):RecordedLocalModel('unused','pin',url='https://example.test')

    def test_empty_auditor_selection_abstains_without_generator(self):
        class Reject(FakeModel):
            def generate(self,*args,**kwargs):return dict(selected_chunk_ids=[])
        answer,context,trace=execute(dict(question='Synthetic?',event_date=None),'graph-agent2',
            [dict(chunk_id='chunk:1',text='Synthetic')],Reject())
        self.assertTrue(answer['abstain']);self.assertEqual(context,[])


if __name__=='__main__':unittest.main()
