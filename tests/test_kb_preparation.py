"""Docket evidence, appeal caution, namespacing and warning-policy tests."""
from pathlib import Path
import sys
import tempfile
import json
import hashlib
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.kb_preparation import appeal_links,case_policy,document_metadata,prepare,leakage_guard_groups


class KBPreparationTests(unittest.TestCase):
    def test_header_metadata_preserves_unicode_source_evidence(self):
        text='TÒA ÁN NHÂN DÂN HUYỆN GIẢ LẬP\nBản án số:007/2020/HS-ST Ngày:03/04/2020\nNHÂN DANH\nNội dung.'
        m=document_metadata(text)
        self.assertEqual(m['docket'],'7/2020/HS-ST')
        self.assertEqual(m['decision_date'],'2020-04-03')
        e=m['evidence'];self.assertEqual(text[e['start']:e['end']],e['quote'])
        self.assertFalse(m['reviewed'])

    def test_body_prior_conviction_is_not_used_as_primary_identifier(self):
        text='TÒA ÁN\nNHÂN DANH\nBị cáo có tiền án theo bản án số7/2020/HS-ST ngày03/04/2020.'
        self.assertIsNone(document_metadata(text)['docket'])

    def test_appeal_link_is_candidate_and_date_scoped(self):
        first='TÒA ÁN GIẢ LẬP\nBản án số7/2020/HS-ST ngày03/04/2020\nNHÂN DANH\nDữ kiện.'
        appeal='TÒA ÁN GIẢ LẬP\nBản án số9/2020/HS-PT ngày20/05/2020\nNHÂN DANH\nDo kháng cáo đối với bản án sơ thẩm số7/2020/HS-ST ngày03/04/2020, tòa phúc thẩm xét xử.'
        docs={'a':first,'b':appeal};meta={k:document_metadata(t) for k,t in docs.items()}
        links,_=appeal_links(docs,meta)
        self.assertEqual(len(links),1);self.assertEqual(links[0]['to_case_id'],'a')
        self.assertFalse(links[0]['automatic_merge']);self.assertFalse(links[0]['court_identity_verified'])
        docs['b']=appeal.replace('ngày03/04/2020','ngày04/04/2020')
        links,unmatched=appeal_links(docs,{k:document_metadata(t) for k,t in docs.items()})
        self.assertEqual(links,[]);self.assertEqual(len(unmatched),1)

    def test_prior_conviction_context_does_not_create_appeal_link(self):
        docs={'a':'Bản án số7/2020/HS-ST ngày03/04/2020\nNHÂN DANH',
              'b':'Bản án số9/2020/HS-PT ngày20/05/2020\nNHÂN DANH\nTòa phúc thẩm xét kháng cáo. Tiền án: bản án sơ thẩm số7/2020/HS-ST ngày03/04/2020.'}
        links,_=appeal_links(docs,{k:document_metadata(t) for k,t in docs.items()})
        self.assertEqual(links,[])

    def test_same_docket_date_multiple_targets_stays_ambiguous(self):
        first='Bản án số7/2020/HS-ST ngày03/04/2020\nNHÂN DANH'
        appeal='Bản án số9/2020/HS-PT ngày20/05/2020\nNHÂN DANH\nKháng cáo bản án sơ thẩm số7/2020/HS-ST ngày03/04/2020.'
        docs={'a':first,'b':first,'c':appeal}
        links,_=appeal_links(docs,{k:document_metadata(t) for k,t in docs.items()})
        self.assertEqual(len(links),2);self.assertTrue(all(x['ambiguous_target'] for x in links))

    def test_known_advisory_flags_remain_unverified_and_do_not_edit_inputs(self):
        r=dict(case_id='fixture',machine_eligible=True,flags=[dict(label='legal_role_unconfirmed',field='/actors/0/role'),dict(label='duplicate_feature',field='/features/x/1')])
        p=case_policy(r)
        self.assertTrue(p['candidate_graph_allowed']);self.assertFalse(p['verified_graph_allowed'])
        self.assertFalse(p['merge_entities_by_name'])
        self.assertFalse(p['annotations'][1]['count_as_independent_evidence'])
        self.assertEqual(r['flags'][0]['field'],'/actors/0/role')

    def test_leakage_unknown_flags_and_failed_integrity_hold_case(self):
        for flags,eligible in [([{'label':'possible_leakage'}],True),([{'label':'new_unhandled_flag'}],True),([],False)]:
            with self.subTest(flags=flags):
                p=case_policy(dict(case_id='fixture',machine_eligible=eligible,flags=flags))
                self.assertFalse(p['candidate_graph_allowed']);self.assertFalse(p['candidate_corpus_allowed'])

    def test_package_filters_excluded_cases_and_rejects_changed_check_evidence(self):
        with tempfile.TemporaryDirectory() as folder:
            root=Path(folder);snap=root/'snapshot';sel=root/'selection';checks_dir=root/'checks'
            for p in (snap,sel,checks_dir):p.mkdir()
            def write(p,value):p.write_text(json.dumps(value))
            def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
            text='Bản án số7/2020/HS-ST ngày03/04/2020\nNHÂN DANH'
            (snap/'source.txt').write_text(text)
            refs={'source_text':{'path':'source.txt','sha256':digest(snap/'source.txt')}}
            (snap/'cases.jsonl').write_text('\n'.join(json.dumps(dict(case_id=c,refs=refs)) for c in ['a','b']))
            write(snap/'manifest.json',{'cases_sha256':digest(snap/'cases.jsonl')})
            (sel/'included-case-ids.txt').write_text('a\n');(sel/'excluded-case-ids.txt').write_text('b\n')
            write(sel/'manifest.json',{'files':{p.name:digest(p) for p in sel.iterdir()}})
            cp=checks_dir/'final-checks.jsonl';cp.write_text('\n'.join(json.dumps(dict(case_id=c,machine_eligible=True,flags=[])) for c in ['a','b']))
            write(checks_dir/'artifact-manifest.json',{'files':[{'path':cp.name,'sha256':digest(cp)}]})
            out=root/'policy';report=prepare(snap,sel,cp,out)
            self.assertEqual(report['selected_cases'],1)
            self.assertEqual(set(json.loads((out/'document-groups.provisional.json').read_text())),{'a'})
            self.assertEqual(json.loads((out/'matter-groups.pending.json').read_text()),{'a':None})
            with self.assertRaises(FileExistsError):prepare(snap,sel,cp,out)
            cp.write_text('{}')
            with self.assertRaisesRegex(ValueError,'Changed final-check evidence'):prepare(snap,sel,cp,root/'other')

    def test_leakage_guard_is_order_independent_without_entity_merge(self):
        links=[dict(from_case_id='a',to_case_id='b'),dict(from_case_id='c',to_case_id='b')]
        groups=leakage_guard_groups(['a','b','c','d'],links)
        self.assertEqual(groups['a'],groups['c'])
        self.assertNotEqual(groups['a'],groups['d'])
        self.assertEqual(groups,leakage_guard_groups(['d','c','b','a'],list(reversed(links))))
        self.assertEqual(len(groups),4)
        with self.assertRaises(ValueError):leakage_guard_groups(['a'],links)


if __name__=='__main__':unittest.main()
