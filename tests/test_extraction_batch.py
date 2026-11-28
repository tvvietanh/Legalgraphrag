from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from vnlegal.extraction_batch import narrative_region,narrative_segments,quality


class ExtractionBatchTests(unittest.TestCase):
    def passage(self,text):return {'case_id':'fixture','source_start':0,'source_end':len(text),'text':text}
    def test_cut_entire_prosecution_tail_with_ocr_spaces(self):
        story=('Ngày 01/02/2020 A đến nơi và lấy chiếc xe trị giá 12.000.000 đồng. '*7).strip()
        tail='\n\nTại bản C áo tr ạng số 123 đã truy tố.\n\nĐề nghị phạt 02 năm tù.'
        text=story+tail;region,dropped=narrative_region(self.passage(text),text)
        self.assertEqual(region['text'],story)
        self.assertIn('Đề nghị',text[dropped[-1]['start']:dropped[-1]['end']])
        self.assertEqual(text[region['source_start']:region['source_end']],story)
    def test_lead_in_removed_without_losing_story(self):
        intro='Viện kiểm sát truy tố bị cáo như sau:\n\n'
        story=('A chuyển chiếc xe cho B để nhận 120.000.000 đồng. '*9).strip()
        text=intro+story;region,_=narrative_region(self.passage(text),text)
        self.assertEqual(region['text'],story)
    def test_mixed_first_paragraph_is_blocked_not_silently_used(self):
        text='A lấy xe. '*50+' Tại phiên tòa bị cáo xin giảm nhẹ.'
        with self.assertRaises(ValueError):narrative_region(self.passage(text),text)
    def test_header_requires_a_real_narrative_heading(self):
        story=('A nhận xe rồi giao lại cho B. '*20).strip()
        text='CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM\n\nNỘI DUNG VỤ ÁN:\n\n'+story
        region,_=narrative_region(self.passage(text),text)
        self.assertEqual(region['text'],story)
        bad='CỘNG HÒA XÃ HỘI CHỦ NGHĨA VIỆT NAM\n\n'+story
        with self.assertRaises(ValueError):narrative_region(self.passage(bad),bad)
    def test_literal_repair_is_quarantined_even_when_meaning_is_same(self):
        text='A lấy một chiếc x e.'
        bundle=narrative_segments(self.passage(text),text)
        v={'case_id':'fixture','actors':[],'events':[{'event_id':'e1','actor_ids':[],
            'sequence':1,'action_text':'A lấy xe','object_as_written':'xe','evidence_ids':['s0001']}],
            'features':{k:[] for k in ['defendant_info','criminal_acts','victim_property_details','intent_remorse']},
            'unknowns':[],'warnings':[]}
        result=quality(v,bundle,text,'fixture')
        self.assertEqual(result['status'],'validation_failed')
        self.assertEqual(result['flags'][0]['label'],'unsupported_literal')
        self.assertEqual(result['flags'][0]['field'],'/events/0/object_as_written')
    def test_sentence_grouping_preserves_numbers_and_source_offsets(self):
        text=('A nhận 120.000.000 đồng vào ngày 01/02/2020. B nhận lại xe. '*15).strip()
        bundle=narrative_segments(self.passage(text),text)
        for s in bundle['segments']:
            self.assertEqual(text[s['start']:s['end']],s['text'])
            if '120' in s['text']:self.assertIn('120.000.000',s['text'])
        self.assertIsNone(bundle['segments'][0]['previous_id'])
        self.assertIsNone(bundle['segments'][-1]['next_id'])
    def test_quality_labels_are_not_legal_verification(self):
        text='A lấy xe trị giá 10.000 đồng.'
        bundle=narrative_segments(self.passage(text),text)
        v={'case_id':'fixture','actors':[],'events':[],
           'features':{k:[] for k in ['defendant_info','criminal_acts','victim_property_details','intent_remorse']},
           'unknowns':[],'warnings':[]}
        result=quality(v,bundle,text,'fixture')
        self.assertFalse(result['verified'])
        self.assertTrue(any(f['label']=='possible_omission' for f in result['flags']))


if __name__=='__main__':unittest.main()
