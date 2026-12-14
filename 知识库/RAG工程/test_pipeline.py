import copy,json,tempfile,unittest
from unittest.mock import patch
from pathlib import Path
from rag_pipeline import ROOT,read_rows,extract_chunks,recursive_spans,validate_response,digest,structured_facts
from search import Retriever

class PipelineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config=json.loads((ROOT/'config.json').read_text(encoding='utf-8'))
        cls.raw,cls.text,cls.chunks=extract_chunks(cls.config['source_path'],cls.config)
        cls.rows=read_rows(ROOT/'data'/'chunks.enriched.jsonl')
        cls.responses=read_rows(ROOT/'enrichments.llm.jsonl')
        cls.retriever=Retriever()
    def test_exact_source_spans_and_complete_article_coverage(self):
        self.assertEqual(len(self.chunks),46)
        self.assertEqual({x['metadata']['article_number'] for x in self.chunks},set(range(1,47)))
        for row in self.chunks:
            m=row['metadata'];self.assertEqual(row['text'],self.text[m['char_start']:m['char_end_exclusive']])
            self.assertLessEqual(len(row['text']),500)
            self.assertEqual(m['source_sha256'],digest(self.raw))
    def test_recursive_long_chinese_text_has_no_gap_and_respects_overlap(self):
        text=('只作为背景。商品有质量问题时应结合约定处理，不代表所有商品都能随时退货。\n\n'*40)+'末尾必须保留'
        spans=recursive_spans(text,120,20)
        self.assertGreater(len(spans),1)
        self.assertEqual(spans[0][0],0);self.assertEqual(spans[-1][1],len(text))
        for i,(a,b) in enumerate(spans):
            self.assertLessEqual(b-a,120)
            if i:self.assertLessEqual(a,spans[i-1][1]);self.assertLessEqual(spans[i-1][1]-a,20)
    def test_no_separator_fallback_and_repeated_text_offsets(self):
        text='甲乙丙丁'*270
        spans=recursive_spans(text,100,15)
        self.assertEqual(spans[1][0],85)
        self.assertEqual(spans[-1][1],len(text))
        self.assertEqual(''.join(text[a if i==0 else max(a,spans[i-1][1]):b] for i,(a,b) in enumerate(spans)),text)
    def test_seventy_day_rules_remain_distinct(self):
        rows={r['metadata']['article_number']:r for r in self.rows if r['metadata']['document_id']==self.config['document_id']}
        self.assertEqual(rows[8]['metadata']['structured_facts']['refund_after_return_days'],70)
        self.assertEqual(rows[12]['metadata']['structured_facts']['return_request_days'],70)
        self.assertIn('七十日内返还',rows[8]['text']);self.assertIn('七十个自然日',rows[12]['text'])
    def test_stale_or_wrong_chunk_response_rejected(self):
        value=copy.deepcopy(self.responses[0]);value['chunk_sha256']='changed'
        with self.assertRaises(ValueError):validate_response(self.chunks[0],value)
    def test_extracted_facts_follow_changed_text_and_do_not_invent_missing_values(self):
        self.assertEqual(structured_facts(8,'自收到退回商品之日起二十日内返还')['refund_after_return_days'],20)
        self.assertEqual(structured_facts(12,'自签收次日起90个自然日内')['return_request_days'],90)
        self.assertEqual(structured_facts(33,'每满500元减80元')['discount_cny'],80)
        self.assertEqual(structured_facts(8,'退款期限以该笔售后记录为准'),{})
    def test_invalid_module_or_primary_rejected(self):
        value=copy.deepcopy(self.responses[0]);value['intent_modules']=['made_up']
        with self.assertRaises(ValueError):validate_response(self.chunks[0],value)
        value=copy.deepcopy(self.responses[0]);value['primary_intent']='chitchat'
        with self.assertRaises(ValueError):validate_response(self.chunks[0],value)
    def test_cross_chapter_and_multi_module_labels(self):
        rows={r['metadata']['article_number']:r for r in self.rows if r['metadata']['document_id']==self.config['document_id']}
        self.assertEqual(rows[11]['metadata']['primary_intent'],'return_consult')
        self.assertEqual(rows[36]['metadata']['primary_intent'],'return_consult')
        self.assertIn('refund_progress',rows[39]['metadata']['intent_modules'])
        self.assertEqual(rows[39]['metadata']['module_scope'],'multi')
        self.assertEqual(rows[1]['metadata']['module_scope'],'shared')
    def test_questions_are_not_returned_as_answer_facts(self):
        results=self.retriever.search('你们这质量就这样？','transfer_human',3)
        self.assertEqual(results[0]['article_number'],43)
        self.assertNotIn('检索问法：',results[0]['answer_context'])
        self.assertNotIn('queries',results[0])
    def test_intent_filter_and_embedding_parent_mapping(self):
        results=self.retriever.search('退货以后券怎么恢复','return_consult',5)
        self.assertTrue(results)
        self.assertTrue(all('return_consult' in row['intent_modules'] for row in results))
        records=read_rows(ROOT/'data'/'embedding_records.jsonl')
        ids={r['chunk_id'] for r in self.rows}
        queries=read_rows(ROOT/'data'/'queries.jsonl')
        self.assertEqual(len(records),len(queries)+len(self.rows))
        self.assertTrue(all(r['parent_chunk_id'] in ids for r in records))
        self.assertEqual(sum(r['record_type']=='synthetic_query' for r in records),len(queries))

    def test_multi_document_namespace_and_activity_scope(self):
        if not self.config.get('datasets'):self.skipTest('Single-document dataset')
        self.assertEqual(len(self.rows),57)
        self.assertEqual(len({r['chunk_id'] for r in self.rows}),57)
        new=[r for r in self.rows if r['metadata']['document_id']=='double12_rules_2026']
        self.assertEqual(len(new),11)
        self.assertTrue(all(r['metadata']['activity_id']=='double12_2026' for r in new))
        by_number={r['metadata']['article_number']:r for r in new}
        self.assertEqual(by_number[4]['metadata']['structured_facts']['discount_cny'],200)
        scoped=self.retriever.search('满300减多少钱','promo_1111',3,activity_id='double12_2026')
        self.assertTrue(scoped)
        self.assertTrue(all(r['document_id']=='double12_rules_2026' for r in scoped))

    def test_every_source_is_checked_for_staleness(self):
        if not self.config.get('datasets'):self.skipTest('Single-document dataset')
        import search
        new=next(r for r in self.rows if r['metadata']['document_id']=='double12_rules_2026')
        changed=Path(new['metadata']['source_path']).read_bytes();original=search.digest
        with patch.object(search,'digest',side_effect=lambda data:'stale-second-source' if data==changed else original(data)):
            with self.assertRaises(RuntimeError):Retriever()

if __name__=='__main__':unittest.main()
