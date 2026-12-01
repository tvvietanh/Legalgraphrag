"""Synthetic tests for scientific isolation, resumability and evidence contracts."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from vnlegal.rag.benchmark import prepare, load_benchmark, source_id
from vnlegal.rag.corpus import build_corpus, chunks, load_corpus
from vnlegal.rag.index import build_index, Retriever, pack_context
from vnlegal.rag.experiment import plan, run, execute_question, VARIANTS
from vnlegal.rag.metrics import retrieval_scores, answer_scores, report
from vnlegal.rag.model import MeteredModel
from vnlegal.rag.storage import read_json, write_json, file_digest
from vnlegal.token_budget import TokenLedger, BudgetError


class FakeModel:
    model_id = 'fixture-json-model'
    revision = 'fixture-v1'
    is_test_double = True
    max_output_tokens = 100
    max_input_bytes = 60000
    calls_started = 0
    def __init__(self, fail=False):
        self.usage = []
        self.payloads = []
        self.fail = fail
    def generate_json(self, role, payload):
        self.calls_started += 1
        self.payloads.append(payload)
        if self.fail:
            raise TimeoutError('Synthetic error, no network')
        self.usage.append(dict(prompt_tokens=10, completion_tokens=10, total_tokens=20))
        return dict(answer='Nguồn luật giả lập alpha.', citations=[payload['context'][0]['chunk_id']], abstain=False)


class FakeEmbedding:
    model_id = 'fixture-dense'
    revision = 'fixture-v1'
    def embed(self, text):
        return [float(text.count('alpha') + 1), float(text.count('beta') + 1)]


class RagTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.docs = [dict(source_id='law:alpha', text='Nguồn luật giả lập alpha. ' * 4,
                          kind='law', verified=False, entity_ids=['book:A']),
                     dict(source_id='law:beta', text='Nguồn luật giả lập beta. ' * 4,
                          kind='law', verified=False, entity_ids=['book:A'])]

    def corpus(self, docs=None):
        out = self.root / 'corpus'
        build_corpus(docs or self.docs, out, size=80, overlap=10)
        return out

    def retriever(self, embedding=None):
        c = self.corpus()
        index = self.root / 'index'
        build_index(c, index, embedding=embedding)
        return Retriever(c, index, embedding=embedding)

    def benchmark(self):
        out = self.root / 'benchmark'
        out.mkdir()
        q = dict(query_id='fixture:q1', question='alpha', gold_answers=['Nguồn luật giả lập alpha.'],
                 gold_source_ids=['law:alpha'], excluded_case_ids=[], excluded_group_ids=[], event_date=None)
        for split in ('dev', 'test'):
            (out / (split + '.jsonl')).write_text(json.dumps(q, ensure_ascii=False) + '\n')
        m = dict(schema_version='vnlegal.benchmark.v1',
                 files={s + '.jsonl': file_digest(out / (s + '.jsonl')) for s in ('dev', 'test')})
        from vnlegal.rag.storage import digest
        m['benchmark_id'] = digest(m)
        write_json(out / 'manifest.json', m)
        return out

    def test_lossless_span_overlap(self):
        d = self.docs[0]
        rows = list(chunks(d, 40, 5))
        self.assertEqual(rows[0]['start'], 0)
        self.assertEqual(rows[-1]['end'], len(d['text']))
        self.assertTrue(all(d['text'][c['start']:c['end']] == c['text'] for c in rows))
        self.assertTrue(all(b['start'] <= a['end'] for a, b in zip(rows, rows[1:])))
        self.assertEqual(rows[0]['text_sha256'], hashlib.sha256(d['text'].encode()).hexdigest())

    def test_invalid_chunk_bounds(self):
        with self.assertRaises(ValueError):
            list(chunks(self.docs[0], 5, 5))

    def test_no_gold_in_corpus(self):
        with self.assertRaises(ValueError):
            build_corpus([dict(self.docs[0], gold_answers=['leak'])], self.root / 'bad')

    def test_heldout_group_and_case_rejected(self):
        d = dict(self.docs[0], kind='case', case_id='c1', matter_group_id='m1')
        with self.assertRaises(ValueError):
            build_corpus([d], self.root / 'bad', excluded_group_ids=['m1'])
        with self.assertRaises(ValueError):
            build_corpus([d], self.root / 'bad', excluded_case_ids=['c1'])

    def test_test_split_not_indexable(self):
        with self.assertRaises(ValueError):
            build_corpus([dict(self.docs[0], split='test')], self.root / 'bad')

    def test_real_cases_require_group(self):
        with self.assertRaises(ValueError):
            build_corpus([dict(self.docs[0], kind='case')], self.root / 'bad')

    def test_corpus_tamper_detected(self):
        c = self.corpus()
        with (c / 'chunks.jsonl').open('a') as f:
            f.write('{}\n')
        with self.assertRaises(ValueError):
            load_corpus(c)

    def test_sparse_retrieval_and_graph_paths(self):
        r = self.retriever()
        self.assertEqual(r.retrieve('alpha')[0]['source_id'], 'law:alpha')
        self.assertTrue(all(c['retrieval_path'] for c in r.retrieve('alpha', graph=True)))
        self.assertEqual(r.data['backend'], 'tfidf')

    def test_dense_provider_must_match(self):
        e = FakeEmbedding()
        r = self.retriever(e)
        self.assertEqual(r.data['backend'], 'dense')
        e.revision = 'changed'
        with self.assertRaises(ValueError):
            Retriever(self.root / 'corpus', self.root / 'index', embedding=e)

    def test_dense_dimension_change_rejected(self):
        e = FakeEmbedding()
        r = self.retriever(e)
        e.embed = lambda _: [1, 2, 3]
        with self.assertRaises(ValueError):
            r.retrieve('alpha')

    def test_dense_batch_encoding_and_query_role_are_used(self):
        class BatchEmbedding(FakeEmbedding):
            def __init__(self):self.batches=0;self.queries=0
            def embed_many(self,texts):
                self.batches+=1;return [self.embed(text) for text in texts]
            def embed_query(self,text):
                self.queries+=1;return self.embed(text)
        e=BatchEmbedding();r=self.retriever(e)
        r.retrieve('alpha');r.retrieve('alpha',graph=True)
        self.assertEqual(e.batches,1);self.assertEqual(e.queries,2)

    def test_dense_numpy_scores_match_scalar_cosine(self):
        r=self.retriever(FakeEmbedding())
        fast=r.retrieve('alpha')
        r.dense_matrix=None
        slow=r.retrieve('alpha')
        self.assertEqual([c['chunk_id'] for c in fast],[c['chunk_id'] for c in slow])
        for a,b in zip(fast,slow):self.assertAlmostEqual(a['score'],b['score'],places=12)

    def test_operator_stop_preserves_results_and_can_resume(self):
        r,b=self.retriever(),self.benchmark();out=self.root/'stoppable';stop=self.root/'stop.json'
        write_json(stop,{'reason':'fixture'})
        first=run(r,b,out,variants=['vector'],stop_file=stop)
        self.assertEqual(first['stop_reason'],'operator_stopped')
        self.assertEqual(len(list((out/'results').glob('*.json'))),0)
        stop.rename(self.root/'resumed-stop.json')
        second=run(r,b,out,variants=['vector'],stop_file=stop)
        self.assertEqual(second['status'],'finished')
        self.assertEqual(len(list((out/'results').glob('*.json'))),1)

    def test_pack_whole_spans(self):
        r = self.retriever()
        self.assertEqual(pack_context(r.chunks, 1), [])
        self.assertLessEqual(sum(len(c['text']) for c in pack_context(r.chunks, 100)), 100)

    def test_metrics_known_ranking_and_missing_labels(self):
        m = retrieval_scores(['wrong', 'gold', 'gold'], ['gold'])
        self.assertEqual(m['mrr'], .5)
        self.assertEqual(m['recall@1'], 0)
        self.assertEqual(m['recall@3'], 1)
        self.assertIsNone(retrieval_scores([], [])['mrr'])
        self.assertEqual(answer_scores('ALPHA!', ['alpha'])['exact_match'], 1)

    def test_generation_payload_has_no_gold(self):
        r, b = self.retriever(), self.benchmark()
        _, queries = load_benchmark(b)
        model = FakeModel()
        result = execute_question(queries[0], 'vector', r, model=model, mode='generate')
        self.assertEqual(result['status'], 'completed')
        self.assertFalse({'gold_answers', 'gold_source_ids'} & model.payloads[0].keys())

    def test_invalid_citation_rejected(self):
        r, b = self.retriever(), self.benchmark()
        _, qs = load_benchmark(b)
        m = FakeModel()
        m.generate_json = lambda *args: dict(answer='fake', citations=['foreign'], abstain=False)
        with self.assertRaises(ValueError):
            execute_question(qs[0], 'vector', r, model=m, mode='generate')

    def test_resume_does_not_repeat_success_or_error(self):
        r, b = self.retriever(), self.benchmark()
        m, out = FakeModel(), self.root / 'run'
        run(r, b, out, model=m, mode='generate', variants=['vector'])
        run(r, b, out, model=m, mode='generate', variants=['vector'])
        self.assertEqual(m.calls_started, 1)
        m2, out2 = FakeModel(fail=True), self.root / 'failed'
        run(r, b, out2, model=m2, mode='generate', variants=['vector'])
        run(r, b, out2, model=m2, mode='generate', variants=['vector'])
        self.assertEqual(m2.calls_started, 1)

    def test_changed_run_configuration_rejected(self):
        r, b = self.retriever(), self.benchmark()
        out = self.root / 'run'
        run(r, b, out, variants=['vector'], top_k=1)
        with self.assertRaises(ValueError):
            run(r, b, out, variants=['vector'], top_k=2)

    def test_project_variants_explicitly_blocked(self):
        r, b = self.retriever(), self.benchmark()
        m, _ = plan(r, b)
        self.assertEqual(m['readiness']['vector'], [])
        for v in VARIANTS[2:]:
            self.assertIn('project_graph_not_supplied', m['readiness'][v])
        out = run(r, b, self.root / 'run')
        self.assertEqual(out['systems']['legalgraphrag']['statuses'], {'blocked': 1})

    def test_model_replay_and_dual_budget(self):
        r, b = self.retriever(), self.benchmark()
        _, qs = load_benchmark(b)
        client = FakeModel()
        shared = TokenLedger(self.root / 'shared.db', 100000)
        pilot = TokenLedger(self.root / 'pilot.db', 100000)
        model = MeteredModel(client, shared, pilot, self.root / 'calls')
        execute_question(qs[0], 'vector', r, model=model, mode='generate')
        execute_question(qs[0], 'vector', r, model=model, mode='generate')
        self.assertEqual(client.calls_started, 1)
        self.assertEqual(shared.status()['accounted_tokens'], 20)
        self.assertEqual(pilot.status()['accounted_tokens'], 20)

    def test_unknown_request_is_never_reposted(self):
        client = FakeModel(fail=True)
        model = MeteredModel(client, TokenLedger(self.root / 'shared.db', 100000),
                             TokenLedger(self.root / 'pilot.db', 100000), self.root / 'calls')
        with self.assertRaises(TimeoutError):
            model.generate_json('test', {})
        with self.assertRaises(BudgetError):
            model.generate_json('test', {})
        self.assertEqual(client.calls_started, 1)

    def test_source_adapter_strict_filter_and_dedup(self):
        source = self.root / 'source'
        (source / 'QA_single_context').mkdir(parents=True)
        c = {'document': 'Bộ luật hình sự 2015', 'content': 'Điều giả lập alpha', 'điều': '1', 'Số hiệu:': 'fixture'}
        rows = {str(i): dict(question='Câu hỏi giả lập ' + str(i), answer='Đáp án giả lập',
                            link='https://example.invalid/' + str(i), contexts={'0': c}) for i in range(4)}
        rows['duplicate'] = dict(rows['0'])
        rows['civil'] = dict(rows['0'], contexts={'0': dict(c, document='Bộ luật dân sự')})
        p = source / 'QA_single_context/test_data.json'
        write_json(p, rows)
        write_json(source / 'download-manifest.json', dict(revision='fixture', license_status='fixture',
            files={'QA_single_context/test_data.json': file_digest(p)}))
        out = self.root / 'prepared'
        manifest = prepare(source, out, count=2, dev_count=1)
        self.assertEqual(manifest['eligible_unique'], 4)
        _, test = load_benchmark(out)
        _, dev = load_benchmark(out, 'dev')
        self.assertFalse({r['source_url'] for r in test} & {r['source_url'] for r in dev})
        docs = (out / 'documents.jsonl').read_text()
        self.assertNotIn('Đáp án giả lập', docs)
        self.assertNotIn('Câu hỏi giả lập', docs)

    def test_filename_reference_is_not_evidence_text(self):
        source = self.root / 'source'
        (source / 'QA_single_context').mkdir(parents=True)
        c = {'document': 'Bộ luật hình sự 2015', 'content': 'context_123.json', 'điều': '1', 'Số hiệu:': 'fixture'}
        rows = {'1': dict(question='Câu hỏi giả lập', answer='Nhãn giả lập', link='https://example.invalid/1', contexts={'0': c})}
        p = source / 'QA_single_context/test_data.json'
        write_json(p, rows)
        write_json(source / 'download-manifest.json', dict(revision='fixture', license_status='fixture',
            files={'QA_single_context/test_data.json': file_digest(p)}))
        with self.assertRaises(ValueError):
            prepare(source, self.root / 'bad', count=1, dev_count=0)
        units = self.root / 'legal-units.json'
        write_json(units, [dict(type='article', document_id='fixture', article='1',
                               text='Văn bản luật giả lập đầy đủ.\n', unit_id='fixture:article:1', snapshot_id='fixture:snapshot'),
                          dict(type='clause', document_id='fixture', article='1',
                               text='1. Nội dung khoản phải đi vào corpus.', unit_id='fixture:article:1:clause:1',
                               snapshot_id='fixture:snapshot', parent_id='fixture:article:1', order=0)])
        out = self.root / 'good'
        prepare(source, out, count=1, dev_count=0, legal_units=units)
        self.assertIn('Văn bản luật giả lập đầy đủ.', (out / 'documents.jsonl').read_text())
        self.assertIn('Nội dung khoản phải đi vào corpus.', (out / 'documents.jsonl').read_text())
        self.assertNotIn('context_123.json', (out / 'documents.jsonl').read_text())
        _, qs = load_benchmark(out)
        self.assertEqual(qs[0]['gold_source_ids'], ['compact:fixture:article:1'])
        self.assertEqual(qs[0]['qrel_level'], 'article')

    def test_document_qrels_keep_distinct_case_sources_in_rank(self):
        from vnlegal.rag.experiment import evaluation_sources
        docs=[dict(source_id='case:'+c,text='Case '+c,kind='case',case_id=c,
                   matter_group_id='group:'+c,verified=False) for c in ('a','b','c')]
        docs.append(dict(source_id='law:gold',document_id='Law1',text='Law source',kind='law',verified=False))
        corpus=self.corpus(docs);index=self.root/'index';build_index(corpus,index)
        r=Retriever(corpus,index)
        ranked=evaluation_sources({'qrel_level':'document'},['case:a','case:b','case:c','law:gold'],r)
        self.assertEqual(ranked,['case:a','case:b','case:c','document:law1'])
        scores=retrieval_scores(ranked,['document:law1'])
        self.assertEqual(scores['recall@3'],0)
        self.assertEqual(scores['mrr'],.25)

    def test_document_qrels_are_scored_separately(self):
        from vnlegal.rag.experiment import evaluation_sources
        r = self.retriever()
        r.sources['law:alpha']['document_id'] = 'Fixture/LAW'
        self.assertEqual(evaluation_sources({'qrel_level': 'document'}, ['law:alpha'], r), ['document:fixture/law'])

    def test_pilot_budget_denies_before_post(self):
        client = FakeModel()
        model = MeteredModel(client, TokenLedger(self.root / 'shared.db', 100000),
                             TokenLedger(self.root / 'pilot.db', 1), self.root / 'calls')
        with self.assertRaises(BudgetError):
            model.generate_json('test', {})
        self.assertEqual(client.calls_started, 0)

    def test_real_agent_classes_handoff_in_qa_adapter(self):
        from copy import deepcopy
        from test_adjudicator import fixture
        from vnlegal.graph import GraphSnapshot
        from vnlegal.agents.contracts import LegalQuery
        original, graph, _, judgment = fixture()
        source = 'fixture:law-source'
        c = self.corpus([dict(source_id=source, text='abc', kind='law', verified=True)])
        ix = self.root / 'index'
        build_index(c, ix)
        retriever = Retriever(c, ix)
        graph.metadata.update(production_ready=True, corpus_snapshot=retriever.manifest['snapshot_id'])
        law = graph.get_node('fixture:law:v1')
        graph.add_node(dict(id='fixture:charge', type='Charge', verified=True,
            properties={'canonical_name': 'Fixture charge'}, provenance=deepcopy(law['provenance'])))
        graph.add_edge(dict(source=law['id'], target='fixture:charge', type='ARTICLE_DEFINES_CHARGE',
            verified=True, properties={}, provenance=[dict(law['provenance'][0], evidence=law['properties']['evidence'])]))
        calls = []
        class RouteModel:
            def generate_json(self, role, payload):
                calls.append(role)
                if role == 'researcher_features':
                    features = {k: [] for k in ('defendant_info', 'criminal_acts', 'victim_property_details', 'intent_remorse')}
                    features['criminal_acts'] = ['Fixture act']
                    return {'features': features, 'charges': ['Fixture charge']}
                if role == 'auditor':
                    return {k: payload[k] for k in ('query_id', 'article_version_id', 'checklist_id')} | {
                        'checks': [dict(condition_id=x['condition_id'], result='pass', reason='Synthetic routing only',
                                        supporting_case_span=dict(start=0, end=len(payload['facts']), quote=payload['facts']))
                                   for x in payload['conditions']]}
                if role == 'adjudicator':
                    return deepcopy(judgment)
                if role == 'benchmark_qa':
                    return dict(answer='Fixture answer', citations=[payload['context'][0]['chunk_id']], abstain=False)
                raise AssertionError(role)
        q = dict(query_id=original.query_id, question=original.facts + ' abc', event_date=original.event_date,
                 gold_answers=['Fixture answer'], gold_source_ids=[source])
        result = execute_question(q, 'legalgraphrag', retriever, graph=graph, model=RouteModel(), mode='generate')
        self.assertEqual(result['status'], 'completed')
        self.assertIn('researcher', result['trace'])
        self.assertIn('auditor', calls)
        self.assertIn('adjudicator', calls)
        self.assertEqual(calls[-1], 'benchmark_qa')
        # Agent3-only must not synthesize a passed semantic audit just to get a score.
        solo = execute_question(q, 'graph-agent3', retriever, graph=graph, model=RouteModel(), mode='generate')
        self.assertEqual(solo['status'], 'insufficient_evidence')

    def test_extraction_bridge_preserves_candidate_flags_and_source_spans(self):
        from test_context_experiment import ContextExperimentTests
        from vnlegal.rag.extractions import prepare_extractions
        from vnlegal.graph import GraphSnapshot
        text, bundle, value = ContextExperimentTests().fixture()
        cid = value['case_id']
        run = self.root / 'data/runs/fixture'
        source = self.root / 'data/source.txt'
        source.parent.mkdir(parents=True)
        source.write_text(text)
        folder = run / 'responses/fixture-request'
        write_json(folder / 'output.json', value)
        write_json(run / 'input-cohort/inputs/fixture/source-map.json',
            dict(source={'uri': 'data/source.txt', 'sha256': file_digest(source)}, bundle=bundle,
                 passage={'text': text, 'source_start': 0, 'source_end': len(text)}))
        write_json(run / 'summary.json', dict(rows=[dict(case_id=cid, status='technical_pass',
            artifact_dir='data/runs/fixture/responses/fixture-request')]))
        out = self.root / 'prepared'
        report = prepare_extractions(self.root, ['data/runs/fixture'], out, matter_groups={cid: 'matter:fixture'})
        self.assertEqual(report['counts']['staged_cases'], 1)
        graph = GraphSnapshot.load(out / 'candidate-graph.json')
        self.assertFalse(graph.metadata['production_ready'])
        self.assertTrue(all(not n['verified'] for n in graph.nodes.values()))
        _, docs, _ = load_corpus(out / 'corpus')
        for node in graph.nodes.values():
            for p in node['provenance']:
                for e in p.get('evidence', []):
                    self.assertEqual(text[e['start']:e['end']], e['quote'])
        with self.assertRaises(ValueError):
            prepare_extractions(self.root, ['data/runs/fixture'], self.root / 'excluded',
                                matter_groups={cid: 'matter:fixture'}, excluded_group_ids=['matter:fixture'])


if __name__ == '__main__':
    unittest.main()
