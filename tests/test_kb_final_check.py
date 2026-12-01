"""Independent response lineage checks and conservative grouping proposals."""
from io import BytesIO
import importlib.util
import json
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from vnlegal.kb_final_check import assemble_for_audit,finalize,near_duplicates,proposed_groups
from vnlegal.agents.remote_model import strict_json
from vnlegal.sse_response import assemble_sse
from vnlegal import pass_snapshot as snapshot


def stream(content='{"ok":true}'):
    values=[dict(model='fixture',choices=[dict(index=0,delta=dict(content=content))]),
            dict(model='fixture',choices=[dict(index=0,delta={},finish_reason='stop')],
                 usage=dict(prompt_tokens=1,completion_tokens=1,total_tokens=2))]
    return (''.join('data: '+json.dumps(v)+'\n\n' for v in values)+'data: [DONE]\n\n').encode()


class FinalCheckTests(unittest.TestCase):
    def test_linear_parser_matches_runtime_parser(self):
        data=stream('Tiếng Việt: ``` <script> and numbers 12.000')
        expected=assemble_sse(BytesIO(data),strict_json,lambda *args:None)
        self.assertEqual(assemble_for_audit(data),expected)

    def test_incomplete_and_conflicting_streams_are_rejected(self):
        with self.assertRaises(ValueError):assemble_for_audit(stream().replace(b'data: [DONE]\n\n',b''))
        extra=b'data: {"model":"other","choices":[]}\n\n'
        with self.assertRaises(ValueError):assemble_for_audit(extra+stream())
        bad=stream().replace(b'data: [DONE]',b'data: {"choices":[{"delta":{"content":"after finish"}}]}\n\ndata: [DONE]')
        with self.assertRaises(ValueError):assemble_for_audit(bad)

    def test_grouping_does_not_merge_similar_but_different_sources(self):
        groups=proposed_groups({'a':'A  walked home.','b':'A walked\nhome.','c':'B walked home.'})
        self.assertEqual(sorted(len(g['case_ids']) for g in groups),[1,2])
        self.assertTrue(all(g['reviewed'] is False for g in groups))

    def test_near_duplicate_matches_are_proposals_only(self):
        base=' '.join(f'token{i}' for i in range(120))
        pairs,meta=near_duplicates({'a':base,'b':base+' extra word','c':' '.join('different'+str(i) for i in range(120))})
        self.assertEqual([(p['left_case_id'],p['right_case_id']) for p in pairs],[('a','b')])
        self.assertFalse(pairs[0]['automatically_merged'])
        self.assertFalse(meta['exhaustive'])

    def fixture(self,mismatch=False):
        spec=importlib.util.spec_from_file_location('pass_fixture',ROOT/'tests/test_pass_snapshot.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        fixture=module.PassSnapshotTests();fixture.setUp();self.addCleanup(fixture.doCleanups)
        envelope=dict(model='fixture',choices=[dict(finish_reason='stop',message=dict(content=json.dumps({'other':1} if mismatch else fixture.output)))],usage=dict(prompt_tokens=1,completion_tokens=1,total_tokens=2))
        snapshot.write(fixture.folder/'raw-response.json',envelope)
        fixture.row['usage']=[envelope['usage']]
        snapshot.write(fixture.folder/'metadata.json',fixture.row)
        snapshot.write(fixture.run/'summary.json',dict(rows=[fixture.row]))
        fixture.freeze();snapshot.audit(fixture.dest)
        return fixture

    def test_final_check_keeps_review_and_split_unapproved(self):
        f=self.fixture();dest=f.root/'data/kb/final'
        report=finalize(f.dest,dest)
        self.assertEqual(report['machine_eligible'],1)
        self.assertEqual(report['response_roundtrip_error_counts'],{})
        self.assertFalse(report['human_review_approved'])
        self.assertIsNone(snapshot.read(dest/'matter-groups.pending.json')['fixture:1'])
        self.assertFalse(snapshot.read(dest/'split-proposal.json')['approved'])
        with self.assertRaises(FileExistsError):finalize(f.dest,dest)

    def test_response_output_mismatch_is_excluded_from_candidate_plan(self):
        f=self.fixture(mismatch=True);dest=f.root/'data/kb/final'
        report=finalize(f.dest,dest)
        self.assertEqual(report['machine_eligible'],0)
        self.assertEqual(report['response_roundtrip_error_counts'],{'wire_response_output_mismatch':1})
        self.assertEqual(snapshot.read(dest/'kb-input-plan.json')['case_ids'],[])


if __name__=='__main__':unittest.main()
