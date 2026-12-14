"""Independent campaign behavior regressions; no vendor calls or live data."""
import copy
import re
import tempfile
import unittest
from datetime import datetime,timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from engine import Engine
from store import Store
from seed import CLOCK, TZ
import campaign_policy


def rule(document, number, title, body, campaign=None, start=None, end=None, facts=None):
    metadata = dict(document_id=document, document_title='双12活动规则详细' if campaign=='double12_2026' else '电商平台交易与售后规则',
                    article_number=number, article_title=title, source_file='双12活动.md' if document=='double12_rules_2026' else '电商平台交易与售后规则_2026年版.md',
                    intent_modules=['promo_1111'] if campaign else ['return_consult','refund_progress','logistics','chitchat'],
                    primary_intent='promo_1111' if campaign else None, structured_facts=facts or {})
    if campaign:
        metadata.update(activity_id=campaign, activity_year=2026, activity_label='双12' if campaign=='double12_2026' else '双11',
                        campaign_start=start, campaign_end=end,
                        campaign_end_exclusive=(datetime.fromisoformat(end)+timedelta(minutes=1)).isoformat(timespec='seconds'))
    return dict(chunk_id=f'{document}-a{number:03d}-test', text=f'### 第{number}条 {title}\n\n{body}', metadata=metadata)


class CampaignServices:
    state='ready'
    def __init__(self):
        self.intent='promo_1111';self.confidence=.999;self.calls=[]
        rows=[]
        for num,title,body in [
            (1,'适用范围','普通实物商品适用平台交易规则。'),(4,'退款环节','审核通过不等于退款已到账。'),
            (12,'七十日无理由','符合条件的普通商品可自签收次日起七十个自然日内申请。'),
            (13,'商品完好','为查验拆封不当然影响完好。'),(14,'定制例外','定制商品不适用平台七十日无理由；质量问题可核实。'),
            (16,'质量问题','商品质量或描述不符可申请人工核实售后。'),(17,'问题核实','人工核实问题和凭证，审核通过且符合条件后办理退款。'),
            (18,'运费','质量责任必要运输费用按核实结果承担。'),(19,'运费保障','运费权益以当前订单为准。'),
            (23,'订单取消','未发货订单取消需消费者确认。'),(28,'物流','以当前订单轨迹为准。'),
            (36,'返券','活动返券按券种和退货范围核实。'),(46,'服务范围','客服协助订单、物流和售后。')]:
            rows.append(rule('platform_rules_2026',num,title,body))
        for campaign,doc,time_num,discount_num,start,end,discount in [
            ('double11_2026','platform_rules_2026',31,33,'2026-10-14T20:00:00+08:00','2026-11-11T23:59+08:00',50),
            ('double12_2026','double12_rules_2026',2,4,'2026-11-14T20:00:00+08:00','2026-12-18T23:59+08:00',200)]:
            label='双12' if campaign=='double12_2026' else '双11'
            rows.append(rule(doc,time_num,'活动时间',f'2026年{label}活动时间为{start}至{end}。',campaign,start,end,
                             dict(campaign_start=start,campaign_end_minute=end)))
            rows.append(rule(doc,discount_num,'跨店满减',f'参加{label}该档活动的商品，每满300元减{discount}元，计入门槛及减免以结算页和订单优惠明细为准。',
                             campaign,start,end,dict(threshold_cny=300,discount_cny=discount,repeatable=True)))
        rows.append(rule('double12_rules_2026',1,'适用范围','双12仅适用符合活动条件的中国大陆普通实物订单。',
                         'double12_2026','2026-11-14T20:00:00+08:00','2026-12-18T23:59+08:00'))
        self.assets=SimpleNamespace(chunks={r['chunk_id']:r for r in rows},fingerprint='controlled-two-source-version')

    def predict(self,text):
        return dict(intent=self.intent,confidence=self.confidence,top3=[dict(intent=self.intent,score=self.confidence)],
                    probabilities={self.intent:self.confidence},routing=dict(intent=self.intent,source='controlled',overridden=False))
    def complaint_match(self,text):return None
    def rag(self,query,intent,state,threshold,activity_id=None,allow_general=False,**kwargs):
        activity_id=activity_id or (state.get('active_task') or {}).get('campaign_id')
        self.calls.append(dict(query=query,intent=intent,activity_id=activity_id,allow_general=allow_general))
        selected=[row for row in self.assets.chunks.values() if row['metadata'].get('activity_id')==activity_id]
        if intent!='promo_1111':
            selected=[row for row in self.assets.chunks.values() if not row['metadata'].get('activity_id') and row['metadata']['article_number'] in [12,14,16,17]] + selected
        elif activity_id is None:
            selected=list(self.assets.chunks.values())[:3]
        selected=sorted(selected,key=lambda r:0 if r['metadata']['article_title']=='跨店满减' else 1)[:3]
        cache=state.get('rag_cache') or {}
        mode='direct' if cache.get('query')==query and cache.get('activity_id')==activity_id else 'full'
        state['rag_cache']=dict(query=query,activity_id=activity_id,version='controlled-two-source-version')
        hits=[dict(article_number=r['metadata']['article_number'],article_title=r['metadata']['article_title'],text=r['text'],
                   parent_chunk_id=r['chunk_id'],metadata=copy.deepcopy(r['metadata']),document_id=r['metadata']['document_id'],
                   activity_id=r['metadata'].get('activity_id'),source_file=r['metadata']['source_file'],score=.95,
                   answer_context=r['text']) for r in selected]
        return dict(query=query,hits=hits,passed=bool(hits),cache_mode=mode,activity_id=activity_id,threshold=threshold)


class IndependentCampaignTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory(prefix='campaign-independent-')
        self.store=Store(Path(self.temp.name)/'test.sqlite')
        self.user=next(u for u in self.store.users() if u['name']=='jack')
        self.services=CampaignServices();self.engine=Engine(self.store,self.services);self.answers=[]
        self.engine.fast_llm.contextual_intent=Mock(side_effect=self.fast)
        self.engine.fast_llm.last_call=dict(role='fast',actual_called=False,status='controlled')
        self.engine.answer_llm.answer=Mock(side_effect=self.answer)
        self.guard=patch('llm_clients.urlopen',side_effect=AssertionError('Vendor network forbidden in independent tests'))
        self.guard.start();self.sid=self.store.new_session(self.user['id'])['id']
    def tearDown(self):self.guard.stop();self.temp.cleanup()
    def fast(self,text,history,context=None):
        return dict(intent=self.services.intent,rewritten_query=text,emotion='中性',slots=dict(order_id=None,product_name=None)),None
    def answer(self,text,intent,evidence,history,fallback,requirements=None):
        self.answers.append(dict(evidence=copy.deepcopy(evidence),text=text,requirements=requirements))
        return fallback,dict(source='evidence_template',reason='controlled independent regression')
    def chat(self,text,order=None):return self.engine.chat(self.user,self.sid,text,order)
    def assert_campaign(self,result,campaign):
        self.assertEqual(result['message']['intent'],'promo_1111')
        self.assertEqual(result['session']['status'],'ongoing')
        self.assertEqual(result['session']['state']['active_task'].get('campaign_id'),campaign)
        rag=result['message'].get('rag') or {}
        self.assertTrue(rag.get('passed'))
        self.assertTrue(rag['hits'])
        self.assertTrue(all(h.get('activity_id',h.get('metadata',{}).get('activity_id'))==campaign for h in rag['hits']))
    def assert_reduction(self,result,amount):
        text=result['message']['content'];self.assertRegex(text,rf'300(?:元)?.{{0,12}}{amount}(?:元)?')

    def test_01_double12_explicit_overrides_contextless_chitchat_prediction(self):
        self.services.intent='chitchat'
        result=self.chat('2026年双12满减规则是什么？')
        self.assert_campaign(result,'double12_2026');self.assert_reduction(result,200)
    def test_02_double12_time_uses_its_active_period(self):
        result=self.chat('双12活动什么时候开始什么时候结束？')
        self.assert_campaign(result,'double12_2026')
        self.assertIn('12月18',result['message']['content'])
        self.assertNotIn('双11活动已',result['message']['content'])
    def test_03_double11_keeps_old_discount_and_ended_status(self):
        result=self.chat('双11活动满减规则是什么？')
        self.assert_campaign(result,'double11_2026');self.assert_reduction(result,50)
        self.assertIn('已',result['message']['content']);self.assertIn('结束',result['message']['content'])
    def test_04_elliptical_followup_keeps_double12_campaign(self):
        self.chat('双12活动什么时候结束？')
        result=self.chat('那满减呢？')
        self.assert_campaign(result,'double12_2026');self.assert_reduction(result,200)
    def test_05_switch_to_double11_replaces_campaign_and_cache_scope(self):
        self.chat('双12满减是多少？')
        result=self.chat('改问双11满减是多少？')
        self.assert_campaign(result,'double11_2026');self.assert_reduction(result,50)
        self.assertEqual(self.services.calls[-1]['activity_id'],'double11_2026')
        self.assertNotEqual(result['message']['rag']['cache_mode'],'direct')
    def test_06_switch_back_to_double12_does_not_reuse_double11_rule(self):
        self.chat('双12满减是多少？');self.chat('改问双11满减是多少？')
        result=self.chat('现在重新问双12满减。')
        self.assert_campaign(result,'double12_2026');self.assert_reduction(result,200)
    def test_07_generic_campaign_is_clarified_without_arbitrary_retrieval(self):
        result=self.chat('活动满减是多少？')
        self.assertEqual(result['session']['status'],'ongoing')
        self.assertFalse(self.services.calls)
        self.assertTrue(result['message'].get('needs_clarification') or '双11' in result['message']['content'] and '双12' in result['message']['content'])
        self.assertFalse(self.answers)
    def test_08_explicit_campaign_after_clarification_continues(self):
        self.chat('活动满减是多少？')
        result=self.chat('我说的是双12。')
        self.assert_campaign(result,'double12_2026');self.assert_reduction(result,200)
    def test_09_chinese_campaign_name_is_supported(self):
        result=self.chat('双十二每满多少减多少？')
        self.assert_campaign(result,'double12_2026');self.assert_reduction(result,200)
    def test_10_primary_rule_lookup_cannot_select_colliding_double12_article(self):
        evidence=self.engine.policy_evidence([1,4])
        self.assertEqual(len(evidence),2)
        joined=' '.join(str(row) for row in evidence)
        self.assertIn('审核通过不等于退款已到账',joined)
        self.assertNotIn('每满300元减200元',joined)
        self.assertNotIn('双12仅适用',joined)
    def test_11_double12_evidence_id_is_not_bare_rule4(self):
        self.chat('双12跨店满减是什么？')
        evidence=self.answers[-1]['evidence']
        reduction=[row for row in evidence if '减200' in str(row)]
        self.assertTrue(reduction)
        self.assertTrue(all(row['id']!='rule_4' for row in reduction))
    def test_12_next_queued_campaign_uses_its_own_explicit_scope(self):
        first=self.chat('双12满减是什么，顺便双11活动什么时候结束？')
        self.assertTrue(first['session']['state']['pending_intents'])
        result=self.chat('继续')
        self.assert_campaign(result,'double11_2026')
    def test_13_explicit_future_year_does_not_get_2026_discount(self):
        result=self.chat('2027年的双12满减规则是什么？')
        self.assertFalse(any(call['activity_id']=='double12_2026' for call in self.services.calls))
        self.assertNotRegex(result['message']['content'],r'300.{0,10}200')
    def test_14_general_return_keeps_quality_service_and_primary_policies(self):
        self.services.intent='return_consult'
        custom=next(o for o in self.store.orders(self.user['id']) if o['custom_made'] and o['status']=='signed')
        result=self.chat('定制商品有质量问题，怎么申请售后？',custom['id'])
        self.assertEqual(result['session']['status'],'ongoing')
        self.assertTrue(result['message']['handoff_offer']['quality_reported'])
        self.assertIn('审核',result['message']['content'])
        self.assertNotIn('每满300元减200',result['message']['content'])
    def test_15_campaign_last_minute_is_not_ended_early(self):
        with patch('engine.CLOCK',datetime(2026,12,18,23,59,59,tzinfo=TZ)):
            result=self.chat('双12满减规则是什么？')
        self.assert_campaign(result,'double12_2026')
        self.assertNotIn('双12活动已',result['message']['content'])
    def test_16_campaign_after_last_minute_is_ended(self):
        with patch('engine.CLOCK',datetime(2026,12,19,0,0,0,tzinfo=TZ)):
            result=self.chat('双12满减规则是什么？')
        self.assert_campaign(result,'double12_2026')
        self.assertRegex(result['message']['content'],r'双12.*已.*结束')
    def test_17_campaign_template_translates_internal_stacking_instruction(self):
        activity=campaign_policy.catalog(self.services.assets.chunks)['double12_2026']
        hit=dict(text='### 第六条 优惠叠加\n\n优惠券、跨店满减、红包和支付优惠是否可以叠加，按照各项权益的互斥条件及结算结果执行。不得仅凭优惠名称承诺所有权益可以同时使用。')
        result=campaign_policy.fallback(activity,[hit],CLOCK)
        self.assertNotIn('不得仅凭',result)
        self.assertIn('结算',result)


if __name__=='__main__':unittest.main()
