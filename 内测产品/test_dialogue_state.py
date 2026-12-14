"""Behavior regressions for multi-turn tasks; temporary data, controlled models only."""
import copy
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock, patch

from engine import Engine
from seed import CLOCK
from store import Store
from test_quality_review import PolicyServices


class DialogueServices(PolicyServices):
    def __init__(self):
        super().__init__()
        self.predictions = {}
        self.queries = []
        self.prediction_inputs = []
        self.assets.chunks['31'] = dict(text='2026年双11活动期间，符合条件的商品每满300元减50元。',
                                       metadata=dict(article_number=31))

    def predict(self, text):
        self.prediction_inputs.append(text)
        old = self.intent
        self.intent = self.predictions.get(text, old)
        result = super().predict(text)
        self.intent = old
        return result

    def rag(self, query, intent, state, threshold):
        self.queries.append(dict(query=query, intent=intent))
        result = super().rag(query, intent, state, threshold)
        if intent == 'promo_1111':
            result['hits'] = [dict(article_number=31, article_title='双11满减',
                                   text=self.assets.chunks['31']['text'], score=.95,
                                   parent_chunk_id='controlled_promo')]
        return result


class DialogueStateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='dialogue-regression-')
        self.store = Store(Path(self.temp.name) / 'isolated.sqlite')
        self.user = next(u for u in self.store.users() if u['name'] == 'jack')
        self.other = next(u for u in self.store.users() if u['name'] == 'tom')
        self.orders = self.store.orders(self.user['id'])
        standard = [o for o in self.orders if o['status'] == 'signed' and not o['custom_made']
                    and not o.get('after_sale') and
                    (CLOCK.date() - datetime.fromisoformat(o['signed_at']).date()).days <= 70]
        self.a, self.b = standard[:2]
        self.custom = next(o for o in self.orders if o['custom_made'] and o['status'] == 'signed')
        self.foreign = self.store.orders(self.other['id'])[0]
        self.services = DialogueServices()
        self.engine = Engine(self.store, self.services)
        self.answer_inputs = []
        self.fast_intent = None
        self.fast_query = None
        self.fast_slots = {}
        self.engine.fast_llm.last_call = dict(role='fast', actual_called=False, status='controlled')
        self.engine.fast_llm.contextual_intent = Mock(side_effect=self.fast)
        self.engine.answer_llm.answer = Mock(side_effect=self.answer)
        self.network_guard = patch('llm_clients.urlopen', side_effect=AssertionError('Unexpected network call'))
        self.network_guard.start()
        self.session = self.store.new_session(self.user['id'])

    def tearDown(self):
        self.network_guard.stop()
        self.temp.cleanup()

    def fast(self, text, history, context=None):
        intent = self.fast_intent or self.services.predictions.get(text, self.services.intent)
        return dict(intent=intent, rewritten_query=self.fast_query or text, emotion='中性',
                    slots=dict(order_id=self.fast_slots.get('order_id'),
                               product_name=self.fast_slots.get('product_name'))), None

    def answer(self, text, intent, evidence, history, fallback, requirements=None):
        self.answer_inputs.append(dict(text=text, intent=intent, evidence=copy.deepcopy(evidence),
                                       history=copy.deepcopy(history), requirements=copy.deepcopy(requirements)))
        return fallback, dict(source='evidence_template', reason='controlled branch regression')

    def chat(self, text, order=None):
        return self.engine.chat(self.user, self.session['id'], text, order['id'] if order else None)

    def bind(self, order):
        if hasattr(self.engine, 'bind_order'):
            return self.engine.bind_order(self.user, self.session['id'], order['id'])
        session = self.store.session(self.user['id'], self.session['id'])
        session['state']['slots'] = dict(order_id=order['id'], product_name=order['product_name'])
        self.store.update_session(self.user['id'], session)
        return dict(session=session, order=order)

    def pending(self, intent, query):
        session = self.store.session(self.user['id'], self.session['id'])
        session['state']['pending_intents'] = [dict(intent=intent, query=query)]
        self.store.update_session(self.user['id'], session)

    def after_missing_order(self, question, order=None, reply='这笔'):
        initial = self.chat(question)
        self.assertTrue(initial['session']['state']['awaiting_order'])
        if order is not None:
            self.bind(order)
        return self.chat(reply)

    def new_return_proposal(self):
        result = self.chat('我要退货', self.a)
        self.assertIsNotNone(result['message'].get('proposal'))
        return result['message']['proposal']['id']

    def assert_old_action_rejected(self, action_id):
        with self.assertRaises(ValueError):
            self.engine.action(self.user, self.session['id'], action_id, True)
        self.assertIsNone(self.store.order(self.user['id'], self.a['id']).get('after_sale'))

    def test_01_order_confirmation_restores_business_query(self):
        result = self.after_missing_order('这笔订单退货要什么条件', self.a)
        query = self.services.queries[-1]['query']
        self.assertIn('退货', query)
        self.assertIn('条件', query)
        self.assertEqual(result['message']['intent'], 'return_consult')
        self.assertEqual(result['session']['status'], 'ongoing')

    def test_02_literal_order_id_does_not_make_query_empty(self):
        self.after_missing_order('这笔订单退货要什么条件', reply=self.a['id'])
        self.assertIn('退货', self.services.queries[-1]['query'])
        self.assertIn('条件', self.services.queries[-1]['query'])

    def test_03_successful_fast_rewrite_is_retained_across_order_followup(self):
        self.fast_query = '咨询退货申请需要满足什么条件'
        self.after_missing_order('这笔订单退货要啥条件', self.a)
        self.assertIn('退货', self.services.queries[-1]['query'])
        self.assertIn('条件', self.services.queries[-1]['query'])
        self.assertIn('申请', self.services.queries[-1]['query'])
        self.assertNotEqual(self.services.queries[-1]['query'], '这笔')

    def test_04_standard_quality_report_survives_order_followup(self):
        result = self.after_missing_order('收到的商品质量有问题，怎么办', self.a)
        offer = result['message'].get('handoff_offer')
        self.assertIsNotNone(offer)
        self.assertTrue(offer['quality_reported'])
        self.assertIn('质量', offer['issue_summary'])
        self.assertTrue(self.answer_inputs[-1]['requirements']['quality_reported'])
        self.assertEqual(self.store.tickets(self.user['id']), [])

    def test_05_custom_quality_report_is_not_rewritten_as_hypothetical(self):
        result = self.after_missing_order('收到的商品质量有问题，怎么办', self.custom)
        self.assertTrue(result['message']['handoff_offer']['quality_reported'])
        self.assertTrue(self.answer_inputs[-1]['requirements']['quality_reported'])
        self.assertFalse(self.answer_inputs[-1]['requirements'].get('custom_return', False))

    def test_06_return_request_survives_order_followup(self):
        result = self.after_missing_order('我要退货', self.a)
        proposal = result['message'].get('proposal')
        self.assertIsNotNone(proposal)
        self.assertEqual(proposal['kind'], 'return')
        self.assertEqual(proposal['order_id'], self.a['id'])
        self.assertEqual(self.store.tickets(self.user['id']), [])

    def test_07_not_received_report_survives_order_followup(self):
        self.services.intent = 'logistics'
        result = self.after_missing_order('显示签收但我没收到', self.a)
        tickets = self.store.tickets(self.user['id'])
        self.assertEqual([t['kind'] for t in tickets], ['delivery_check'])
        self.assertEqual(tickets[0]['order_id'], self.a['id'])
        self.assertIn('核查', result['message']['content'])

    def test_08_freight_question_survives_order_followup(self):
        result = self.after_missing_order('这笔订单退货运费谁承担', self.a)
        self.assertIn('运费', self.services.queries[-1]['query'])
        self.assertIn('必要运输费用', result['message']['content'])

    def test_09_packaging_question_survives_order_followup(self):
        result = self.after_missing_order('包装拆封了还能退吗', self.a)
        self.assertIn('拆封', self.services.queries[-1]['query'])
        self.assertIn('不当然影响商品完好', result['message']['content'])

    def test_10_explicit_new_topic_interrupts_missing_order(self):
        self.chat('这笔订单退货要什么条件')
        text = '双11满减规则是什么'
        self.services.predictions[text] = 'promo_1111'
        self.fast_intent = 'promo_1111'
        result = self.chat(text)
        self.assertEqual(result['message']['intent'], 'promo_1111')
        self.assertFalse(result['session']['state']['awaiting_order'])
        self.assertEqual(self.services.queries[-1]['intent'], 'promo_1111')
        self.assertNotIn('请提供', result['message']['content'])

    def test_11_suffix_correction_overrides_existing_order(self):
        state = dict(slots=dict(order_id=self.a['id'], product_name=self.a['product_name']))
        order, candidates, source = self.engine.resolve_order(self.user['id'],
                         '不是这笔，是尾号' + self.b['id'][-4:] + '那笔', state)
        self.assertEqual(order['id'], self.b['id'])
        self.assertNotEqual(source, 'session_slot')

    def test_12_invalid_suffix_does_not_silently_use_existing_order(self):
        state = dict(slots=dict(order_id=self.a['id'], product_name=self.a['product_name']))
        try:
            order, candidates, source = self.engine.resolve_order(self.user['id'], '不是这笔，是尾号9999那笔', state)
        except LookupError:
            return
        self.assertIsNone(order)
        self.assertNotEqual(source, 'session_slot')

    def test_13_foreign_explicit_order_is_never_accepted(self):
        state = dict(slots=dict(order_id=self.a['id'], product_name=self.a['product_name']))
        with self.assertRaises(LookupError):
            self.engine.resolve_order(self.user['id'], '换成订单' + self.foreign['id'], state)

    def test_14_ack_does_not_consume_pending_task_while_waiting(self):
        self.chat('这笔订单退货要什么条件')
        self.pending('logistics', '查询物流')
        result = self.chat('好的')
        self.assertEqual(result['session']['state']['current_intent'], 'return_consult')
        self.assertEqual(len(result['session']['state']['pending_intents']), 1)

    def test_15_continue_does_not_abandon_current_missing_order_task(self):
        self.chat('这笔订单退货要什么条件')
        self.pending('logistics', '查询物流')
        result = self.chat('继续')
        self.assertEqual(result['session']['state']['current_intent'], 'return_consult')
        self.assertEqual(len(result['session']['state']['pending_intents']), 1)

    def test_16_continue_after_answer_resumes_next_task_with_its_action(self):
        self.services.intent = 'logistics'
        self.chat('查这笔订单物流', self.a)
        query = '我要退货' + self.b['id']
        self.pending('return_consult', query)
        result = self.chat('继续')
        self.assertEqual(result['message']['intent'], 'return_consult')
        self.assertEqual(result['session']['state']['slots']['order_id'], self.b['id'])
        self.assertEqual((result['message'].get('proposal') or {}).get('kind'), 'return')

    def test_17_ack_after_answer_still_does_not_consume_pending_task(self):
        self.services.intent = 'logistics'
        self.chat('查这笔订单物流', self.a)
        self.pending('promo_1111', '双11活动规则')
        self.services.predictions['好的'] = 'chitchat'
        result = self.chat('好的')
        self.assertEqual(len(result['session']['state']['pending_intents']), 1)
        self.assertNotEqual(result['message']['intent'], 'promo_1111')

    def test_18_continue_cannot_bypass_unconfirmed_business_action(self):
        action_id = self.new_return_proposal()
        self.pending('promo_1111', '双11活动规则')
        result = self.chat('继续')
        self.assertEqual(len(result['session']['state']['pending_intents']), 1)
        self.assertEqual(result['session']['state']['pending_action']['id'], action_id)
        self.assertNotEqual(result['message']['intent'], 'promo_1111')

    def test_19_cancelled_return_invalidates_old_confirmation(self):
        action_id = self.new_return_proposal()
        self.services.predictions['不退了'] = 'chitchat'
        self.fast_intent = 'chitchat'
        self.chat('不退了')
        self.assert_old_action_rejected(action_id)

    def test_20_new_topic_invalidates_old_confirmation(self):
        action_id = self.new_return_proposal()
        text = '改问双11满减规则'
        self.services.predictions[text] = 'promo_1111'
        self.fast_intent = 'promo_1111'
        self.chat(text)
        self.assert_old_action_rejected(action_id)

    def test_21_new_order_invalidates_old_confirmation(self):
        action_id = self.new_return_proposal()
        self.chat('不是这笔，是订单' + self.b['id'])
        self.assert_old_action_rejected(action_id)

    def test_22_order_binding_invalidates_old_confirmation(self):
        action_id = self.new_return_proposal()
        self.bind(self.b)
        self.assert_old_action_rejected(action_id)

    def test_23_same_task_order_correction_retains_quality_issue(self):
        self.chat('收到的商品质量有问题，怎么办', self.a)
        result = self.chat('不是这笔，是订单' + self.b['id'])
        offer = result['message'].get('handoff_offer')
        self.assertIsNotNone(offer)
        self.assertEqual(offer['order_id'], self.b['id'])
        self.assertTrue(offer['quality_reported'])

    def test_24_new_promotion_topic_does_not_inherit_quality_constraints(self):
        self.chat('收到的商品质量有问题，怎么办', self.a)
        text = '改问双11活动怎么参加'
        self.services.predictions[text] = 'promo_1111'
        self.fast_intent = 'promo_1111'
        result = self.chat(text)
        self.assertEqual(result['message']['intent'], 'promo_1111')
        self.assertIsNone(result['message'].get('handoff_offer'))
        self.assertIsNone(self.answer_inputs[-1]['requirements'])

    def test_25_explicit_quality_denial_replaces_previous_report(self):
        self.chat('收到的商品质量有问题，怎么办', self.a)
        result = self.chat('不是质量问题，我只是想了解退货条件')
        self.assertIsNone(result['message'].get('handoff_offer'))
        self.assertFalse((self.answer_inputs[-1]['requirements'] or {}).get('quality_reported', False))

    def test_26_followup_context_is_available_to_fast_model(self):
        self.chat('这笔订单退货要什么条件')
        calls = self.engine.fast_llm.contextual_intent.call_args_list
        self.assertGreaterEqual(len(calls), 1)
        self.assertEqual(calls[0].args[0], '这笔订单退货要什么条件')
        self.assertIsInstance(calls[0].args[1], list)
        self.assertIsInstance(calls[0].args[2], dict)

    def test_27_fast_slot_result_can_correct_an_orderless_policy_intent(self):
        self.fast_intent = 'promo_1111'
        self.fast_query = '双11满减如何计算'
        result = self.chat('我想了解活动规则')
        self.assertEqual(result['message']['intent'], 'promo_1111')
        self.assertFalse(result['session']['state']['awaiting_order'])
        self.assertEqual(self.services.queries[-1]['intent'], 'promo_1111')

    def test_28_shipping_followup_retains_reported_quality_context(self):
        self.chat('收到的商品质量有问题，怎么办', self.a)
        result = self.chat('那退货运费谁出')
        self.assertTrue((result['message'].get('handoff_offer') or {}).get('quality_reported'))
        self.assertTrue(self.answer_inputs[-1]['requirements']['quality_reported'])
        self.assertIsNone(result['message'].get('proposal'))

    def test_29_application_followup_does_not_turn_quality_into_no_reason_return(self):
        self.chat('收到的商品质量有问题，怎么办', self.a)
        result = self.chat('那怎么申请退货')
        self.assertTrue((result['message'].get('handoff_offer') or {}).get('quality_reported'))
        self.assertTrue(self.answer_inputs[-1]['requirements']['quality_reported'])
        self.assertIsNone(result['message'].get('proposal'))

    def test_30_new_quality_report_invalidates_prior_no_reason_return_confirmation(self):
        action_id = self.new_return_proposal()
        result = self.chat('刚发现它质量有问题')
        self.assertTrue((result['message'].get('handoff_offer') or {}).get('quality_reported'))
        self.assertTrue(self.answer_inputs[-1]['requirements']['quality_reported'])
        self.assertIsNone(result['message'].get('proposal'))
        self.assert_old_action_rejected(action_id)

    def test_31_fast_n2_chitchat_correction_returns_a_response_without_rag(self):
        self.fast_intent = 'chitchat'
        self.fast_query = '想先聊两句'
        result = self.chat('想先聊两句')
        self.assertEqual(result['message']['intent'], 'chitchat')
        self.assertEqual(result['session']['status'], 'ongoing')
        self.assertTrue(result['message']['content'].strip())
        self.assertEqual(self.services.queries, [])
        self.assertEqual(len(self.answer_inputs), 1)
        self.assertEqual(self.answer_inputs[0]['intent'], 'chitchat')

    def test_32_foreign_order_correction_invalidates_old_action_and_old_order(self):
        action_id = self.new_return_proposal()
        result = self.chat('不是这笔，是订单' + self.foreign['id'])
        self.assertNotIn(self.foreign['product_name'], result['message']['content'])
        self.assert_old_action_rejected(action_id)
        followup = self.chat('这笔')
        self.assertTrue(followup['session']['state']['awaiting_order'])
        self.assertIsNone(followup['message'].get('order'))

    def test_33_low_information_fast_rewrite_does_not_erase_freight_question(self):
        self.chat('这笔订单退货运费谁承担')
        self.chat('好的')
        self.bind(self.a)
        result = self.chat('这笔')
        self.assertIn('运费', self.services.queries[-1]['query'])
        self.assertIn('必要运输费用', result['message']['content'])

    def test_34_nonexistent_order_correction_invalidates_old_action_and_old_order(self):
        action_id = self.new_return_proposal()
        self.chat('不是这笔，是订单DD2026110899999')
        self.assert_old_action_rejected(action_id)
        followup = self.chat('这笔')
        self.assertTrue(followup['session']['state']['awaiting_order'])
        self.assertIsNone(followup['message'].get('order'))

    def test_35_failed_order_correction_cannot_reuse_previous_orders_delivery_ticket(self):
        self.services.intent = 'logistics'
        self.chat('显示签收但我没收到', self.a)
        original = self.store.tickets(self.user['id'])[0]
        self.chat('不是这笔，是订单' + self.foreign['id'])
        self.bind(self.b)
        result = self.chat('这笔')
        tickets = self.store.tickets(self.user['id'])
        current = [t for t in tickets if t['order_id'] == self.b['id'] and t['kind'] == 'delivery_check']
        self.assertEqual(len(current), 1)
        self.assertNotEqual(current[0]['id'], original['id'])
        self.assertIn(current[0]['id'], result['message']['content'])
        self.assertNotIn(original['id'], result['message']['content'])

    def test_36_failed_order_replies_keep_task_and_reach_followup_limit(self):
        self.services.intent = 'logistics'
        self.services.predictions['我记不清是哪笔了'] = 'chitchat'
        self.services.predictions['还是找不到'] = 'chitchat'
        self.engine.fast_llm.contextual_intent.side_effect = lambda *args, **kwargs: (None, 'controlled fast unavailable')
        first = self.chat('帮我查一下快递到哪了')
        task_id = first['session']['state']['active_task']['id']
        self.assertEqual(first['session']['state']['followup_rounds'], 1)
        second = self.chat('我记不清是哪笔了')
        self.assertEqual(second['session']['state']['active_task']['id'], task_id)
        self.assertEqual(second['session']['state']['current_intent'], 'logistics')
        self.assertTrue(second['session']['state']['awaiting_order'])
        self.assertEqual(second['session']['state']['followup_rounds'], 2)
        third = self.chat('还是找不到')
        self.assertEqual(third['session']['status'], 'transferred')
        self.assertEqual(third['message']['intent'], 'transfer_human')
        self.assertIn('订单', third['message']['handoff']['reason'])


if __name__ == '__main__':
    unittest.main()
