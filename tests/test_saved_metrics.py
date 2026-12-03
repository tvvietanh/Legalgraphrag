"""Synthetic offline fixtures only; never import or call a model runtime."""
import unittest
import unicodedata
from unittest.mock import patch

from vnlegal.saved_metrics import (answer_metrics, canonical_sources, harmonic,
    lcs_length, meteor_exact_vi, paired_ci, retrieval_metrics, rouge_l, vi_tokens)


class SavedMetricsTests(unittest.TestCase):
    def test_unicode_and_diacritics(self):
        text = 'ĐIỀU 12: một, hai!'
        self.assertEqual(vi_tokens(text), ['điều','12','một','hai'])
        self.assertEqual(vi_tokens(text), vi_tokens(unicodedata.normalize('NFD', text)))
        self.assertNotEqual(vi_tokens('điều'), vi_tokens('dieu'))

    def test_context_denominator_vs_fixed_k(self):
        m = retrieval_metrics(['a','b','b'], ['b'])
        self.assertEqual(m['precision_context'], .5)
        self.assertAlmostEqual(m['f1_context'], 2/3)
        self.assertAlmostEqual(m['precision@3'], 1/3)
        self.assertEqual(m['f1@3'], .5)
        self.assertEqual(m['mrr_saved_context'], .5)

    def test_empty_missing_and_cutoff(self):
        self.assertTrue(all(v == 0 for v in retrieval_metrics([], ['g']).values()))
        self.assertEqual(retrieval_metrics(['g'], ['g'])['precision@5'], .2)
        self.assertEqual(retrieval_metrics(['a'], ['g'])['f1_context'], 0)
        with self.assertRaises(ValueError):retrieval_metrics(['a'], [])
        with self.assertRaises(ValueError):retrieval_metrics(list('abcdef'), ['a'])

    def test_document_canonicalization_preserves_case_positions(self):
        docs = {'a':{'document_id':'  LAW  1 '}, 'b':{'document_id':'law 1'}, 'case':{}}
        ctx = [{'source_id':s} for s in ['case','a','b']]
        self.assertEqual(canonical_sources(ctx,'document',docs), ['case','document:law 1'])
        self.assertEqual(canonical_sources(ctx,'article',docs), ['case','a','b'])

    def test_lcs_not_bag_of_words_or_substring(self):
        self.assertEqual(lcs_length(['a','b','c'], ['a','c']), 2)
        self.assertEqual(lcs_length(['a','a'], ['a']), 1)
        self.assertEqual(lcs_length(['a','b'], ['b','a']), 1)
        d=rouge_l(['a','b','c'], ['a','c'])
        self.assertEqual(d['rouge_l_f1'], .8)
        self.assertEqual(rouge_l([],['a'])['rouge_l_f1'],0)

    def test_meteor_penalty_and_no_english_stems(self):
        self.assertEqual(meteor_exact_vi(['a'],['a']), .5)
        self.assertAlmostEqual(meteor_exact_vi(['a','b'],['a','b']), .9375)
        self.assertEqual(meteor_exact_vi(['running'],['run']),0)
        self.assertEqual(meteor_exact_vi([],['a']),0)
        self.assertLess(meteor_exact_vi(['a','c','b'],['a','b','c']),
                        meteor_exact_vi(['a','b','c'],['a','b','c']))

    def test_answer_abstention_and_multiple_references_without_network(self):
        with patch('socket.socket', side_effect=AssertionError('Network forbidden')):
            self.assertTrue(all(v==0 for v in answer_metrics('', ['một hai']).values()))
            m=answer_metrics('một hai', ['ba bốn','MỘT HAI'])
            self.assertEqual(m['rouge_l_f1'],1)
            self.assertAlmostEqual(m['meteor_exact_vi'],.9375)
        with self.assertRaises(ValueError):answer_metrics('x',[])

    def test_macro_f1_is_not_f1_of_macro_precision_recall(self):
        from vnlegal.saved_metrics import summarize
        rows=[{'variant':'v','metrics':{'p':1.,'r':.1,'f':harmonic(1,.1)}},
              {'variant':'v','metrics':{'p':.1,'r':1.,'f':harmonic(.1,1)}}]
        m=summarize(rows)['v']['metrics']
        self.assertNotAlmostEqual(m['f']['mean'],harmonic(m['p']['mean'],m['r']['mean']))

    def test_paired_ci_shared_ids_and_reproducibility(self):
        a=paired_ci({'a':.8,'b':.9,'extra':1}, {'a':.3,'b':.4}, samples=200)
        b=paired_ci({'a':.8,'b':.9,'extra':1}, {'a':.3,'b':.4}, samples=200)
        self.assertEqual(a,b);self.assertEqual(a['n'],2)
        self.assertAlmostEqual(a['mean'],.5)
        self.assertAlmostEqual(a['ci95'][0],.5)


if __name__ == '__main__':unittest.main()
