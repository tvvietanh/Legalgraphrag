"""Regression for compact article headings losing their own-text children."""
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.law_context import joined_articles
from vnlegal.candidate_kb import literal_rule_layer
from hashlib import sha256


class LawContextTests(unittest.TestCase):
    def units(self):
        base=dict(document_id='law1',snapshot_id='v1',article='1')
        return [dict(base,unit_id='a1',type='article',text='Điều 1. Tiêu đề\n'),
                dict(base,unit_id='c1',type='clause',parent_id='a1',order=0,text='1. Nội dung khoản\n'),
                dict(base,unit_id='p1',type='point',parent_id='c1',order=0,text='a) Nội dung điểm\n')]
    def test_heading_reassembles_clause_and_point_without_mutating_inputs(self):
        units=self.units();articles=joined_articles(units)
        self.assertEqual(articles[0]['text'],''.join(u['text'] for u in units))
        self.assertEqual(units[0]['text'],'Điều 1. Tiêu đề\n')
        self.assertEqual(articles[0]['unit_id'],'a1')
    def test_missing_order_and_cross_version_children_are_rejected(self):
        units=self.units();units[1]['order']=2
        with self.assertRaises(ValueError):joined_articles(units)
        units=self.units();units[1]['snapshot_id']='other'
        with self.assertRaises(ValueError):joined_articles(units)
    def test_structured_spans_build_exact_hierarchy_even_without_line_label_regex(self):
        text='Tiêu đề riêng. Nội dung khoản. Nội dung điểm.'
        spans=[dict(unit_id='a1',type='article',start=0,end=len(text),parent_id=None,clause=None,point=None),
               dict(unit_id='c1',type='clause',start=15,end=len(text),parent_id='a1',clause='1',point=None),
               dict(unit_id='p1',type='point',start=30,end=len(text),parent_id='c1',clause='1',point='a')]
        doc=dict(source_id='compact:a1',kind='law',text=text,text_sha256=sha256(text.encode()).hexdigest(),document_id='law1',law_version='v1',article='1',legal_unit_spans=spans)
        graph=literal_rule_layer([doc])
        self.assertEqual(len(graph.query('LawArticleVersion')),1)
        self.assertEqual(len(graph.query('LawClauseVersion')),1)
        self.assertEqual(len(graph.query('LawPointVersion')),1)
        self.assertFalse(graph.metadata['production_ready'])


if __name__=='__main__':unittest.main()
