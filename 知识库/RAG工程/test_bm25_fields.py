"""Lexical retrieval invariants independent of the cross-encoder and vector index."""
import copy,json,tempfile,unittest
from pathlib import Path
from rag_pipeline import ROOT,digest
from search import BM25_VERSION,Retriever,normalize_activity_aliases,tokens

class FieldBm25Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.root=Path(self.temp.name)
        self.source=self.root/'rules.md';self.source.write_text('Fixture source remains unchanged.',encoding='utf-8')
        self.number=0
    def tearDown(self):self.temp.cleanup()
    def row(self,title,body,questions=(),activity='double12_2026',intent='promo_1111'):
        self.number+=1
        meta=dict(source_path=str(self.source),source_sha256=digest(self.source.read_bytes()),article_number=self.number,
            article_title=title,primary_intent=intent,intent_modules=[intent],review_flags=[],policy_authority='test',
            document_id=activity or 'general',activity_id=activity,source_file=self.source.name)
        return dict(chunk_id='fixture-'+str(self.number),metadata=meta,text='### '+title+'\n\n'+body,
            contextual_text=title+'\n'+body,answer_context=title+'\n'+body,queries=list(questions),search_text='unused legacy concatenation')
    def retriever(self,rows,**kwargs):
        p=self.root/('rows-'+str(len(list(self.root.glob('rows-*'))))+'.jsonl')
        p.write_text(''.join(json.dumps(row,ensure_ascii=False)+'\n' for row in rows),encoding='utf-8')
        return Retriever(p,**kwargs)
    def test_activity_aliases_are_equivalent_but_events_remain_separate(self):
        self.assertEqual(normalize_activity_aliases('双十二、双一二、双１２'),'双12、双12、双12')
        self.assertEqual(normalize_activity_aliases('双十一、双一一、双１１'),'双11、双11、双11')
        self.assertEqual(tokens('双十二有哪些活动'),tokens('双12有哪些活动'))
        self.assertNotEqual(tokens('双11满减'),tokens('双12满减'))
    def test_repeated_augmented_questions_cannot_inflate_score(self):
        one=self.row('跨店优惠','商品实付按结算结果。',['双十二优惠怎么用'])
        other=self.row('券规则','须核对券的有效条件。',['优惠条件如何确认'])
        repeated=copy.deepcopy(one);repeated['queries']*=100
        a=self.retriever([one,other]).search('双12优惠怎么用','promo_1111',2,activity_id='double12_2026')
        b=self.retriever([repeated,other]).search('双12优惠怎么用','promo_1111',2,activity_id='double12_2026')
        self.assertEqual([(x['chunk_id'],x['score_raw']) for x in a],[(x['chunk_id'],x['score_raw']) for x in b])
    def test_repeated_term_across_different_questions_is_binary_in_query_field(self):
        row=self.row('事项','正文。',['优惠活动优惠活动','活动优惠活动优惠'])
        r=self.retriever([row]);self.assertEqual(r.fields['queries'][0]['活动'],1)
    def test_title_body_and_query_contributions_are_exposed(self):
        r=self.retriever([self.row('退货条件','退货须保持商品完好。',['退货需要符合哪些条件'])])
        hit=r.search('退货条件','promo_1111',1)[0];detail=hit['score_details']
        self.assertEqual(detail['algorithm'],BM25_VERSION)
        self.assertGreater(detail['field_scores']['title'],0);self.assertGreater(detail['field_scores']['body'],0)
        self.assertGreater(detail['field_scores']['queries'],0)
        self.assertAlmostEqual(hit['score_raw'],sum(detail['field_scores'].values()),places=7)
        self.assertNotIn('queries',hit);self.assertEqual(hit['text'],r.rows[0]['text'])
    def test_activity_filter_statistics_ignore_unrelated_documents(self):
        rows=[self.row('活动时间','双12结束时间以页面为准。'),self.row('活动优惠','双12满减核算按实付。')]
        a=self.retriever(rows).search('双十二结束时间','promo_1111',2,activity_id='double12_2026')
        unrelated=[self.row('结束时间','结束时间结束时间。',activity='double11_2026') for _ in range(30)]
        b=self.retriever(rows+unrelated).search('双十二结束时间','promo_1111',2,activity_id='double12_2026')
        self.assertEqual([(x['chunk_id'],x['score_raw']) for x in a],[(x['chunk_id'],x['score_raw']) for x in b])
        self.assertTrue(all(x['score_details']['statistics_documents']==2 for x in b))
    def test_intent_document_activity_and_general_filters_remain_strict(self):
        rows=[self.row('优惠','优惠说明。'),self.row('优惠','优惠说明。',activity='double11_2026'),
            self.row('优惠','优惠说明。',activity=None),self.row('优惠','优惠说明。',intent='logistics')]
        r=self.retriever(rows)
        exact=r.search('优惠','promo_1111',10,activity_id='double12_2026');self.assertEqual(len(exact),1)
        general=r.search('优惠','promo_1111',10,activity_id='__general__');self.assertEqual(len(general),1);self.assertIsNone(general[0]['activity_id'])
        allowed=r.search('优惠','promo_1111',10,activity_id='double12_2026',allow_general=True)
        self.assertEqual(len(allowed),2)
        self.assertFalse(r.search('优惠','promo_1111',10,activity_id='double12_2026',document_id='double11_2026'))
    def test_raw_only_ignores_augmented_query_text(self):
        row=self.row('普通事项','普通说明。',['稀有暗号火星'])
        self.assertTrue(self.retriever([row]).search('火星','promo_1111'))
        self.assertFalse(self.retriever([row],augmented=False).search('火星','promo_1111'))
    def test_legacy_search_text_does_not_leak_generated_prose_into_scores(self):
        row=self.row('普通事项','普通说明。');row['search_text']='火星稀有暗号'*100
        self.assertFalse(self.retriever([row]).search('火星','promo_1111'))
    def test_fingerprint_changes_with_configuration_and_query_data(self):
        rows=[self.row('优惠','优惠说明。',['有优惠吗'])]
        a=self.retriever(rows);b=self.retriever(rows,field_weights={'title':1,'body':1.5,'queries':.6})
        self.assertNotEqual(a.fingerprint,b.fingerprint)
        rows[0]['queries'].append('满减适用哪些商品');c=self.retriever(rows)
        self.assertNotEqual(a.fingerprint,c.fingerprint)
    def test_empty_query_empty_scope_and_invalid_limits_are_explicit(self):
        r=self.retriever([self.row('优惠','优惠说明。')])
        self.assertEqual(r.search(''),[]);self.assertEqual(r.search('优惠',top_k=0),[])
        self.assertEqual(r.search('优惠',activity_id='nonexistent'),[])
        with self.assertRaises(ValueError):r.search('优惠',top_k=-1)
        with self.assertRaises(ValueError):r.search('优惠',intent='unknown')

class PublishedCorpusLexicalChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.retriever=Retriever(ROOT/'data/chunks.enriched.jsonl')
    def test_time_region_participation_threshold_and_stacking_keep_correct_top_rule(self):
        cases=[('双十二什么时候结束',2),('双12活动适用于哪些地区',1),('哪些商品可以参加双12',3),
            ('双12每满多少钱减多少钱',4),('双12优惠券能和满减一起用吗',6)]
        for query,expected in cases:
            with self.subTest(query=query):
                result=self.retriever.search(query,'promo_1111',3,activity_id='double12_2026')
                self.assertEqual(result[0]['article_number'],expected)
    def test_chinese_and_numeric_event_aliases_have_identical_results(self):
        def values(query):return [(r['chunk_id'],r['score_raw']) for r in self.retriever.search(query,'promo_1111',10,activity_id='double12_2026')]
        self.assertEqual(values('双十二有哪些活动'),values('双12有哪些活动'))

if __name__=='__main__':unittest.main(verbosity=2)
