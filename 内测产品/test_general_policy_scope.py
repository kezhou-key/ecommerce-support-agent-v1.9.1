"""Policy explanations must not turn into order verification or handoff tasks."""
import unittest
from unittest.mock import Mock
import query_scope
import test_dialogue_state as fixtures


class GeneralPolicyScopeTests(unittest.TestCase):
    setUp=fixtures.DialogueStateTests.setUp
    tearDown=fixtures.DialogueStateTests.tearDown
    fast=fixtures.DialogueStateTests.fast
    answer=fixtures.DialogueStateTests.answer
    chat=fixtures.DialogueStateTests.chat
    bind=fixtures.DialogueStateTests.bind

    def assert_general(self,result,intent='return_consult'):
        self.assertEqual(result['session']['status'],'ongoing')
        self.assertEqual(result['message']['intent'],intent)
        task=result['session']['state']['active_task']
        self.assertEqual(task['query_scope'],'general_policy')
        self.assertFalse(task['requires_order'])
        self.assertIsNone(task['order_id'])
        self.assertFalse(result['session']['state']['awaiting_order'])
        self.assertEqual(result['session']['state']['followup_rounds'],0)
        self.assertFalse(result['message'].get('handoff'))
        self.assertFalse(result['message'].get('proposal'))
        self.assertTrue(result['message'].get('rag'))
        self.assertFalse(any(e.get('id','').startswith('order_') for e in self.answer_inputs[-1]['evidence']))
        self.assertFalse(any(e.get('id')=='service_quality_review' for e in self.answer_inputs[-1]['evidence']))

    def test_original_three_rule_turns_preserve_actual_question(self):
        question='商品收到货几天内可以无条件退款'
        self.services.confidence=.68;self.services.predictions[question]='refund_progress'
        self.fast_intent='return_consult';self.fast_query='商品收到货后几天内可以无条件退款'
        self.assert_general(self.chat(question))
        self.fast_query='商品收到货几天内可以无条件退款，不需要关联具体订单'
        self.assert_general(self.chat('不用管哪笔订单'))
        self.services.confidence=.953;self.services.predictions['我想咨询下规则']='transfer_human'
        self.fast_intent='transfer_human';self.fast_query='我想咨询下规则'
        self.assert_general(self.chat('我想咨询下规则'))
        self.assertEqual(self.engine.fast_llm.contextual_intent.call_count,3)
        for query in self.services.queries:
            self.assertIn('商品收到货',query['query']);self.assertIn('几天',query['query'])
        self.assertEqual(self.store.tickets(self.user['id']),[])

    def test_high_confidence_wrong_handoff_is_reviewed_even_fast_unavailable(self):
        self.chat('退货要什么条件')
        self.services.intent='transfer_human';self.services.confidence=.999
        self.engine.fast_llm.contextual_intent=Mock(return_value=(None,'controlled timeout'))
        result=self.chat('我想咨询下规则');self.assert_general(result)
        trace=result['message']['trace']
        self.assertTrue(any(t.get('source')=='verified_general_policy_question' for t in trace))
        self.assertEqual(self.store.tickets(self.user['id']),[])

    def test_generic_rules_without_previous_topic_asks_category_without_order_or_ticket(self):
        self.services.intent='transfer_human'
        self.engine.fast_llm.contextual_intent=Mock(return_value=(None,'controlled unavailable'))
        result=self.chat('我想咨询下规则')
        self.assertTrue(result['message']['needs_clarification'])
        self.assertNotIn('请提供',result['message']['content'])
        self.assertFalse(result['session']['state']['awaiting_order'])
        self.assertEqual(self.store.tickets(self.user['id']),[])

    def test_bound_custom_order_does_not_change_general_return_rules(self):
        self.bind(self.custom)
        result=self.chat('退货要什么条件');self.assert_general(result)
        self.assertIsNone(result['message'].get('order'))
        self.assertIsNone(result['message'].get('handoff_offer'))
        self.assertNotIn(self.custom['product_name'],result['message']['content'])
        self.assertEqual(result['session']['state']['slots']['order_id'],self.custom['id'])

    def test_general_refund_timing_uses_refund_retrieval_without_order(self):
        self.services.intent='refund_progress'
        result=self.chat('退款一般几天到账');self.assert_general(result,'refund_progress')
        self.assertEqual(self.services.queries[-1]['intent'],'refund_progress')

    def test_return_deadline_sends_applicable_rule_without_refund_processing_distraction(self):
        hits=[dict(parent_chunk_id='rule8',article_title='退款期限',text='### 第八条 退款期限\n\n退回商品后按规则返还款项。'),
              dict(parent_chunk_id='rule12',article_title='七十日无理由退货',text='### 第十二条 七十日无理由退货\n\n符合适用条件的商品，可自签收次日起七十个自然日内提出无理由退货通知。'),
              dict(parent_chunk_id='rule3',article_title='规则适用',text='### 第三条 规则适用\n\n适用平台规则。')]
        self.services.rag=Mock(return_value=dict(passed=True,cache_mode='full',hits=hits))
        result=self.chat('商品收到货几天内可以无条件退款');self.assert_general(result)
        sent=self.answer_inputs[-1]
        self.assertEqual([row['text'] for row in sent['evidence']],[hits[1]['text']])
        self.assertTrue(sent['requirements']['general_policy'])
        self.assertEqual(sent['requirements']['policy_topic'],'return_eligibility')
        self.assertEqual(len(result['message']['rag']['hits']),3)

    def test_general_logistics_rules_use_logistics_retrieval_without_order(self):
        self.services.intent='return_consult'
        result=self.chat('平台物流发货规则是什么');self.assert_general(result,'logistics')
        self.assertEqual(self.services.queries[-1]['intent'],'logistics')

    def test_actual_refund_progress_still_collects_order_despite_model_scope(self):
        self.services.intent='refund_progress';self.services.confidence=.5
        self.engine.fast_llm.contextual_intent=Mock(return_value=(dict(intent='refund_progress',rewritten_query='查询我的退款进度',emotion='中性',slots={},query_scope='general_policy'),None))
        result=self.chat('我的退款还没到账，帮我查退款进度')
        self.assertTrue(result['session']['state']['awaiting_order'])
        self.assertFalse(self.services.queries)

    def test_actual_quality_report_never_becomes_generic_policy(self):
        self.services.confidence=.5
        self.engine.fast_llm.contextual_intent=Mock(return_value=(dict(intent='return_consult',rewritten_query='商品质量问题规则',emotion='中性',slots={},query_scope='general_policy'),None))
        result=self.chat('这件定制商品质量有问题，但先别转人工')
        self.assertEqual(result['session']['state']['active_task']['query_scope'],'order_specific')
        self.assertEqual(result['session']['state']['active_task']['quality_context']['kind'],'reported')
        self.assertTrue(result['session']['state']['awaiting_order'])
        self.assertEqual(self.store.tickets(self.user['id']),[])

    def test_quality_followup_without_deictic_keeps_reported_fact(self):
        self.chat('收到的商品质量有问题，怎么办',self.a)
        result=self.chat('质量问题怎么处理')
        task=result['session']['state']['active_task']
        self.assertEqual(task['query_scope'],'order_specific')
        self.assertEqual(task['quality_context']['kind'],'reported')
        self.assertTrue(result['message']['handoff_offer']['quality_reported'])

    def test_explicit_return_action_still_requires_order_and_confirmation(self):
        result=self.chat('帮我申请退货')
        self.assertEqual(result['session']['state']['active_task']['query_scope'],'action_request')
        self.assertTrue(result['session']['state']['awaiting_order'])
        self.assertFalse(result['message'].get('proposal'))

    def test_general_topic_invalidates_previous_unconfirmed_action(self):
        result=self.chat('我要退货',self.a)
        action=result['message']['proposal']['id']
        result=self.chat('只咨询通用规则，不需要关联订单');self.assert_general(result)
        self.assertIsNone(result['session']['state']['pending_action'])
        with self.assertRaises(ValueError):self.engine.action(self.user,self.session['id'],action,True)

    def test_explicit_human_request_remains_available(self):
        result=self.chat('请帮我转人工客服')
        self.assertEqual(result['session']['status'],'transferred')
        self.assertEqual(len(self.store.tickets(self.user['id'])),1)

    def test_strong_current_complaint_remains_handoff(self):
        result=self.chat('你们客服一直糊弄我，真是垃圾')
        self.assertEqual(result['session']['status'],'transferred')

    def test_scope_change_from_general_to_specific_restarts_order_collection(self):
        self.chat('退货要什么条件')
        result=self.chat('那我这件可以退吗')
        self.assertTrue(result['session']['state']['awaiting_order'])
        self.assertEqual(result['session']['state']['active_task']['query_scope'],'order_specific')

    def test_scope_heuristics_never_read_model_order_as_actual_authority(self):
        for text,intent,expected in [
            ('退货要什么条件','return_consult','general_policy'),
            ('定制商品可以退吗','return_consult','general_policy'),
            ('我的退款一般多久到账','refund_progress','order_specific'),
            ('帮我查物流到哪了','logistics','order_specific'),
            ('不用关联订单，帮我申请退货','return_consult','action_request'),
        ]:
            with self.subTest(text=text):self.assertEqual(query_scope.resolve(text,intent,model_scope='general_policy')[0],expected)


if __name__=='__main__':unittest.main()
