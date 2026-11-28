import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('context_report',ROOT/'scripts/summarize-context-experiment.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


class ComparisonReportTests(unittest.TestCase):
    def test_valid_technical_counts_never_create_semantic_winner_or_overwrite_review(self):
        with tempfile.TemporaryDirectory() as directory:
            run=Path(directory);case=run/'fixture-1';case.mkdir()
            context={'segments':[],'excluded':[]}
            (case/'context-map.json').write_text(json.dumps(context))
            value={'case_id':'fixture:1','actors':[],'events':[],
                'features':{k:[] for k in module.extraction_schema('fixture:1')['properties']['features']['properties']},
                'unknowns':[],'warnings':[]}
            (case/'ab.response.json').write_text(json.dumps(value))
            (case/'c.response.json').write_text(json.dumps({'revision':value,'changes':[]}))
            report={'status':'completed_paired_outputs_needs_semantic_review','post_attempts':2,
                'cases':[{'case_id':'fixture:1','variants':{k:{'status':'technical_checks_passed','feature_count':0}
                                                       for k in ['AB','C']}}]}
            (run/'summary.json').write_text(json.dumps(report))
            with patch('sys.argv',['report',str(run)]):module.main()
            d=json.loads((run/'comparison.json').read_text())
            self.assertFalse(d['human_scores_filled'])
            self.assertEqual(d['semantic_winner'],'not_determined_without_source_review')
            (run/'human-review.csv').write_text('manual-review-marker')
            with patch('sys.argv',['report',str(run)]):module.main()
            self.assertEqual((run/'human-review.csv').read_text(),'manual-review-marker')
    def test_unreadable_extraction_is_visible_in_diagnostics(self):
        self.assertEqual(module.diagnostics(None,{},'fixture')[0]['problem'],'no_readable_extraction')


if __name__=='__main__':unittest.main()
