"""Conservative selection, preservation and common-corpus source provenance."""
from pathlib import Path
from hashlib import sha256
import json
import sys
import tempfile
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.common_corpus import build,partition
from vnlegal.pass_snapshot import write,write_rows
from vnlegal.rag.corpus import load_corpus


class CommonCorpusTests(unittest.TestCase):
    def test_metadata_defer_takes_precedence_over_warning_defer(self):
        meta={'a':dict(docket='1',decision_date='2020-01-01'),'b':dict(docket=None,decision_date=None),'c':dict(docket='3',decision_date='2020-01-01')}
        ann={c:dict(warning_labels=[] if c=='a' else ['numeric_mismatch'],candidate_graph_allowed=True,candidate_corpus_allowed=True) for c in meta}
        self.assertEqual(partition(['a','b','c'],meta,ann),(['a'],['b'],['c']))
        with self.assertRaises(ValueError):partition(['a','a'],meta,ann)
        with self.assertRaises(ValueError):partition(['a'],meta,ann,excluded=['a'])

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.s=self.root/'snapshot';self.sel=self.root/'selection';self.p=self.root/'policy';self.laws=self.root/'laws'
        for p in (self.s,self.sel,self.p,self.laws):p.mkdir()
        cases=[];meta=[];ann=[]
        for cid in ['a','b','c','d']:
            text=f'Tài liệu giả lập {cid}. Thông tin nguồn đầy đủ.'
            source=self.s/(cid+'.txt');source.write_text(text);h=sha256(source.read_bytes()).hexdigest()
            mapping=dict(source={'sha256':h},passage=dict(text=text,source_start=0,source_end=len(text)),bundle={'source_sha256':h,'segments':[]})
            parsed=dict(actors=[dict(actor_id='a1')],events=[dict(event_id='e1')],features={'criminal_acts':[dict(feature_id='f1')]})
            write(self.s/(cid+'-map.json'),mapping);write(self.s/(cid+'-output.json'),parsed)
            refs={role:dict(path=f.name,sha256=sha256(f.read_bytes()).hexdigest()) for role,f in [('source_text',source),('source_map',self.s/(cid+'-map.json')),('output',self.s/(cid+'-output.json'))]}
            cases.append(dict(case_id=cid,origin={'workspace':'fixture'},refs=refs))
            meta.append(dict(case_id=cid,docket='1/2020/HS-ST' if cid!='b' else None,decision_date='2020-01-01' if cid!='b' else None))
            ann.append(dict(case_id=cid,warning_labels=['numeric_mismatch'] if cid=='c' else [],candidate_graph_allowed=True,candidate_corpus_allowed=True))
        write_rows(self.s/'cases.jsonl',cases);write(self.s/'manifest.json',dict(cases_sha256=self.digest(self.s/'cases.jsonl')))
        (self.sel/'included-case-ids.txt').write_text('a\nb\nc\n');(self.sel/'excluded-case-ids.txt').write_text('d\n')
        self.manifest(self.sel)
        write_rows(self.p/'document-metadata.jsonl',meta);write_rows(self.p/'case-warning-policy.jsonl',ann)
        write(self.p/'document-groups.provisional.json',{c:'document:'+c for c in 'abcd'})
        write(self.p/'leakage-guard-groups.json',{c:'guard:'+c for c in 'abcd'})
        self.manifest(self.p)
        write_rows(self.laws/'documents.jsonl',[dict(source_id='law:fixture',text='Điều luật giả lập để kiểm thử.',kind='law',verified=False,temporal_status='unreviewed',split='corpus')])
        self.manifest(self.laws)
        self.out=Path('out');self.deferred=Path('deferred')

    def digest(self,path):return sha256(path.read_bytes()).hexdigest()
    def manifest(self,path):write(path/'manifest.json',dict(files={f.name:self.digest(f) for f in path.iterdir() if f.is_file() and f.name!='manifest.json'}))
    def run_build(self):return build(self.root,self.s,self.sel,self.p,self.laws,self.out,self.deferred)

    def test_corpus_scopes_and_deferred_sources_are_preserved(self):
        before={p.name:p.read_bytes() for p in self.s.iterdir()}
        report=self.run_build()
        self.assertEqual((report['priority_cases'],report['deferred_metadata_cases'],report['deferred_warning_cases'],report['user_excluded_cases']),(1,1,1,1))
        _,docs,chunks=load_corpus(self.root/self.out/'corpus')
        self.assertEqual({d['source_id'] for d in docs if d['kind']=='law'},{'law:fixture'})
        self.assertEqual({d['case_id'] for d in docs if d['kind']=='case'},{'a'})
        self.assertTrue(all(d['verified'] is False for d in docs))
        self.assertTrue(all(x.startswith('a:') for d in docs if d['kind']=='case' for x in d['entity_ids']))
        sources={d['source_id']:d for d in docs}
        self.assertTrue(all(sources[c['source_id']]['text'][c['start']:c['end']]==c['text'] for c in chunks))
        self.assertEqual(before,{p.name:p.read_bytes() for p in self.s.iterdir()})
        self.assertTrue((self.root/self.deferred/'metadata-pending.jsonl').exists())
        self.assertEqual((self.root/self.out/'selection/excluded-case-ids.txt').read_text(),'b\nc\nd\n')
        with self.assertRaises(FileExistsError):self.run_build()

    def test_modified_frozen_source_is_rejected_before_output(self):
        (self.s/'a.txt').write_text('changed')
        with self.assertRaisesRegex(ValueError,'Changed frozen source_text'):self.run_build()
        self.assertFalse((self.root/self.out).exists())

    def test_unknown_or_noneligible_policy_cannot_enter_priority_subset(self):
        m={'a':dict(docket='1',decision_date='2020-01-01')}
        for ann in [dict(warning_labels=['unknown'],candidate_graph_allowed=True,candidate_corpus_allowed=True),dict(warning_labels=[],candidate_graph_allowed=True,candidate_corpus_allowed=False)]:
            self.assertEqual(partition(['a'],m,{'a':ann}),([],[],['a']))

    def test_gold_answers_cannot_enter_law_corpus(self):
        write_rows_path=self.laws/'documents.jsonl'
        write_rows_path.write_text(json.dumps(dict(source_id='law:x',text='Fixture',kind='law',verified=False,gold_answers=['Do not index']))+'\n')
        self.manifest(self.laws)
        with self.assertRaisesRegex(ValueError,'Benchmark answers/questions'):self.run_build()
        self.assertTrue((self.s/'a.txt').exists())


if __name__=='__main__':unittest.main()
