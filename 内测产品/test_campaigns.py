"""Controlled regressions for production retrieval scope and campaign task boundaries."""
import copy
import json
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
import numpy as np

from services import Services
from engine import Engine
from store import Store
from llm_clients import LLM
from test_campaign_independent import CampaignServices
import campaign_policy as campaign


class ControlledRuleReranker:
    """Controlled scores for service invariants; never presented as real BGE inference."""
    def __init__(self):
        self.fingerprint='controlled-reranker-v1';self.calls=[];self.scores={}
        self.config=dict(candidate_limit=10,top_k=3,rrf_k=60,dense_weight=.75,bm25_weight=.25,minimum_relevance_logit=None)
    def check_fresh(self):pass
    def status(self):return dict(model_id='controlled-query-rule-reranker',revision='test-only',fingerprint=self.fingerprint)
    def rank(self,query,candidates):
        self.calls.append(dict(query=query,candidates=copy.deepcopy(candidates)))
        rows=copy.deepcopy(candidates)
        for i,row in enumerate(rows):row.update(rerank_logit=self.scores.get(row['parent_chunk_id'],10-i),rerank_score=.9)
        rows.sort(key=lambda row:-row['rerank_logit'])
        for i,row in enumerate(rows,1):row['rerank_rank']=i
        return rows,dict(**self.status(),elapsed_ms=1,pairs=len(rows))


class ScopeCacheTests(unittest.TestCase):
    def setUp(self):
        self.service=Services.__new__(Services);service=self.service
        service.lock=threading.RLock();service.vector_calls=0
        service.config=dict(knowledge_source='platform_rules.md')
        chunks={};records=[]
        for key,activity,document in [('a','double11_2026','platform_rules_2026'),('b','double12_2026','double12_rules_2026'),('g',None,'platform_rules_2026')]:
            meta=dict(article_number=4,article_title=key,intent_modules=['promo_1111','return_consult'],document_id=document,
                      activity_id=activity,source_file=document+'.md',parent_chunk_id=key)
            chunks[key]=dict(chunk_id=key,text=key,answer_context=key,metadata=meta)
            records.append(dict(query=key,metadata=meta))
        self.assets=SimpleNamespace(chunks=chunks,records=records,collection='controlled',fingerprint='v1',matrix=np.array([[1.,0.],[.99,.01],[.98,.02]]),
                                    encode=Mock(return_value=np.array([[1.,0.]])),check_fresh=Mock())
        service.assets=self.assets
        groups=[SimpleNamespace(id=key,hits=[SimpleNamespace(score=.99,payload=dict(query=key,article_number=4,article_title=key))]) for key in chunks]
        service.client=SimpleNamespace(query_points_groups=Mock(return_value=SimpleNamespace(groups=groups)))
        service.intent_filter=Mock(side_effect=lambda *args,**kw:kw)
        service.bm25=SimpleNamespace(fingerprint='controlled-bm25-v1',search=Mock(return_value=[dict(chunk_id=key) for key in chunks]))
        service.normalize_query=lambda query:query.replace('双十二','双12').replace('双十一','双11')
        service.reranker=ControlledRuleReranker();service.rerank_calls=0
        self.state={}
    def retrieve(self,query='满减',activity='double12_2026',general=False,intent='promo_1111'):
        return self.service.rag(query,intent,self.state,.5,activity_id=activity,allow_general=general)
    def ids(self,result):return [hit['parent_chunk_id'] for hit in result['hits']]
    def test_same_query_same_campaign_direct_cache(self):
        self.assertEqual(self.ids(self.retrieve()),['b'])
        self.assertEqual(self.retrieve()['cache_mode'],'direct')
        self.assertEqual(self.service.vector_calls,1)
    def test_same_query_changed_campaign_must_full_search(self):
        self.retrieve();result=self.retrieve(activity='double11_2026')
        self.assertEqual(result['cache_mode'],'full');self.assertEqual(self.ids(result),['a'])
        self.assertEqual(self.service.client.query_points_groups.call_count,2)
    def test_rerank_filters_even_poisoned_cross_campaign_cache(self):
        self.retrieve()
        self.state['rag_cache']['candidates'].append(dict(parent_chunk_id='a'))
        result=self.retrieve(query='那优惠呢')
        self.assertEqual(result['cache_mode'],'rerank');self.assertEqual(self.ids(result),['b'])
    def test_version_change_invalidates_direct_cache(self):
        self.retrieve();self.assets.fingerprint='v2'
        self.assertEqual(self.retrieve()['cache_mode'],'full')
    def test_aftersales_allows_common_but_excludes_other_campaign(self):
        result=self.retrieve(general=True,intent='return_consult')
        self.assertEqual(set(self.ids(result)),{'b','g'})
        self.assertEqual(self.service.bm25.search.call_args.kwargs['activity_id'],'double12_2026')
    def test_general_rules_have_explicit_general_scope(self):
        result=self.retrieve(activity=campaign.GENERAL,intent='return_consult')
        self.assertEqual(self.ids(result),['g'])
        self.assertTrue(all(h['source_file']=='platform_rules_2026.md' for h in result['hits']))
    def test_scope_permission_change_also_invalidates(self):
        self.retrieve(general=False)
        self.assertEqual(self.retrieve(general=True)['cache_mode'],'full')
    def test_direct_cache_filters_cross_campaign_candidates_as_well_as_hits(self):
        self.retrieve()
        foreign=dict(parent_chunk_id='a')
        self.state['rag_cache']['candidates'].append(foreign);self.state['rag_cache']['hits'].append(foreign)
        result=self.retrieve()
        self.assertEqual(self.ids(result),['b'])
        self.assertEqual([h['parent_chunk_id'] for h in result['candidates']],['b'])


class CampaignTaskTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='campaign-task-')
        self.store=Store(Path(self.temp.name)/'test.sqlite');self.user=next(u for u in self.store.users() if u['name']=='jack')
        self.services=CampaignServices();self.engine=Engine(self.store,self.services)
        self.engine.answer_llm.answer=Mock(side_effect=lambda text,intent,evidence,history,fallback,requirements=None:(fallback,dict(source='evidence_template')))
        self.engine.fast_llm.contextual_intent=Mock(return_value=(None,'controlled unavailable'))
        self.engine.fast_llm.last_call=dict(actual_called=False)
        self.sid=self.store.new_session(self.user['id'])['id']
        self.guard=patch('llm_clients.urlopen',side_effect=AssertionError('No external calls in controlled tests'));self.guard.start()
    def tearDown(self):self.guard.stop();self.temp.cleanup()
    def chat(self,text,order=None):return self.engine.chat(self.user,self.sid,text,order)
    def test_fast_context_sees_campaign_and_bad_rewrite_cannot_switch_it(self):
        self.chat('双12满减是什么')
        self.services.confidence=.2
        self.engine.fast_llm.contextual_intent=Mock(return_value=(dict(intent='promo_1111',rewritten_query='双11满减规则',emotion='中性',slots={}),None))
        result=self.chat('那什么时候结束呢')
        context=self.engine.fast_llm.contextual_intent.call_args.args[2]
        self.assertEqual(context['active_task']['campaign_id'],'double12_2026')
        self.assertEqual(result['session']['state']['active_task']['campaign_id'],'double12_2026')
        self.assertNotIn('双11',self.services.calls[-1]['query'])
    def test_corrected_campaign_phrase_uses_final_explicit_campaign(self):
        result=self.chat('不是双11，是双12满减')
        self.assertEqual(result['session']['state']['active_task']['campaign_id'],'double12_2026')
    def test_two_campaigns_without_a_selection_are_clarified(self):
        result=self.chat('双11和双12满减规则')
        self.assertTrue(result['message'].get('needs_clarification'));self.assertFalse(self.services.calls)
    def test_generic_promo_can_use_selected_orders_actual_record(self):
        order=next(o for o in self.store.orders(self.user['id']) if o.get('promotion_label'))
        self.engine.bind_order(self.user,self.sid,order['id'])
        result=self.chat('活动满减是多少')
        self.assertEqual(result['session']['state']['active_task']['campaign_id'],'double11_2026')
        self.assertIn('减50',result['message']['content'])
    def test_switch_to_independent_return_does_not_carry_campaign(self):
        self.chat('双12满减是什么');self.services.intent='return_consult'
        order=next(o for o in self.store.orders(self.user['id']) if o['status']=='signed' and not o['custom_made'])
        result=self.chat('这件商品退货要什么条件',order['id'])
        self.assertIsNone(result['session']['state']['active_task']['campaign_id'])
        self.assertEqual(self.services.calls[-1]['activity_id'],campaign.GENERAL)
    def test_unverified_claim_does_not_replace_order_promotion_fact(self):
        self.services.intent='return_consult'
        order=next(o for o in self.store.orders(self.user['id']) if o.get('promotion_label') and o['status']=='signed')
        result=self.chat('这笔双12订单退券怎么办',order['id'])
        self.assertTrue(result['message'].get('needs_clarification'))
        self.assertIn('双11',result['message']['content']);self.assertFalse(self.services.calls)
    def test_answer_wrong_campaign_or_period_is_replaced_with_scoped_template(self):
        self.engine.answer_llm.answer=Mock(return_value=('双11活动已经结束。',dict(source='llm',llm_call=dict(actual_called=True,status='success'))))
        result=self.chat('双12满减规则')
        self.assertEqual(result['message']['response_source'],'evidence_template')
        self.assertIn('正在进行',result['message']['content'])
        self.assertTrue(result['message']['generation']['llm_call']['actual_called'])
    def test_numeric_gate_cannot_use_hash_substring_to_support_wrong_reduction(self):
        for row in self.services.assets.chunks.values():row['metadata']['source_sha256']='abcd50ef1234567890'
        self.engine.answer_llm.answer=LLM.answer.__get__(self.engine.answer_llm,LLM)
        self.engine.answer_llm.last_call=dict(actual_called=True,status='success')
        payload=dict(sentences=[dict(text='双12活动每满300元减50元。',evidence_ids=['chunk_double12_rules_2026-a004-test'])])
        self.engine.answer_llm.call=Mock(return_value=(dict(content=json.dumps(payload,ensure_ascii=False),model='controlled',usage={}),None))
        result=self.chat('双12满减是多少')
        self.assertEqual(result['message']['response_source'],'evidence_template')
        self.assertEqual(result['message']['generation']['llm_call']['validation_details']['answer']['status'],'failed')
        self.assertIn('未通过事实或服务完整性校验',result['message']['generation']['reason'])
        self.assertIn('减200',result['message']['content']);self.assertNotIn('减50',result['message']['content'])
    def test_reduction_gate_understands_chinese_and_threshold_phrasing(self):
        row=campaign.catalog(self.services.assets.chunks)['double12_2026']
        for text in ['每满三百元减五十元','每300元减50元','满300减50','满减门槛为三百元，每档减五十元','门槛是300元，优惠金额为50元']:
            with self.subTest(text=text):self.assertFalse(campaign.valid_reduction(text,row))
        self.assertTrue(campaign.valid_reduction('每满三百元减两百元',row))
    def test_coupon_denominations_and_activity_dates_are_not_main_reduction(self):
        row=campaign.catalog(self.services.assets.chunks)['double12_2026']
        self.assertTrue(campaign.valid_reduction('双12每满300元减200元，优惠券满100元减10元。活动在12月18日结束。',row))
    def test_bound_double11_order_gets_general_double12_rules_and_order_notice(self):
        order=next(o for o in self.store.orders(self.user['id']) if o.get('promotion_label'))
        before=copy.deepcopy(order);self.engine.bind_order(self.user,self.sid,order['id'])
        self.engine.answer_llm.answer=Mock(return_value=('双12活动正在进行，参与跨店满减的商品每满300元减200元。',dict(source='llm')))
        result=self.chat('双12满减规则是什么')
        self.assertEqual(result['message']['response_source'],'llm')
        self.assertIn('优惠记录属于2026年双11',result['message']['content'])
        self.assertIn('不代表这笔订单享有',result['message']['content'])
        self.assertEqual(self.store.order(self.user['id'],order['id']),before)
    def test_bound_double11_order_cannot_be_claimed_to_have_double12_reduction(self):
        order=next(o for o in self.store.orders(self.user['id']) if o.get('promotion_label'))
        before=copy.deepcopy(order);self.engine.bind_order(self.user,self.sid,order['id'])
        self.engine.answer_llm.answer=Mock(return_value=('这笔订单可以享受双12每满300元减200元。',dict(source='llm')))
        result=self.chat('双12满减规则是什么')
        self.assertEqual(result['message']['generation']['campaign_gate'],'rejected')
        self.assertIn('不代表这笔订单享有',result['message']['content'])
        self.assertEqual(self.store.order(self.user['id'],order['id']),before)
    def test_ended_activity_requires_explicit_already_ended_status(self):
        self.engine.answer_llm.answer=Mock(return_value=('2026年双11活动在11月11日23:59结束。',dict(source='llm')))
        result=self.chat('双11活动什么时候结束')
        self.assertEqual(result['message']['generation']['campaign_gate'],'rejected')
        self.assertIn('已于2026年11月11日23:59结束',result['message']['content'])


if __name__=='__main__':unittest.main()
