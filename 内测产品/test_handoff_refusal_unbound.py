"""Regression for customer handoff refusal before an order has been selected.

The local classifier is deliberately forced to repeat the observed incorrect
high-confidence human label. No model or provider requests are made here.
"""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from engine import Engine
from store import Store
from test_quality_review import PolicyServices


ORIGINAL = '这件定制商品有质量问题，但先别给我转人工'


class UnboundHandoffRefusalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'refusal-unbound.sqlite')
        self.user = next(row for row in self.store.users() if row['name'] == 'jack')
        orders = self.store.orders(self.user['id'])
        self.custom = next(row for row in orders if row['custom_made'] and row['status'] == 'signed')
        self.ordinary = next(row for row in orders if not row['custom_made'] and row['status'] == 'signed')
        self.services = PolicyServices()
        self.services.intent = 'transfer_human'
        self.services.confidence = .9937513470649719
        self.engine = Engine(self.store, self.services)
        self.engine.fast_llm.contextual_intent = Mock(return_value=(None, 'controlled fast timeout'))
        self.engine.fast_llm.last_call = dict(role='fast', actual_called=False, status='skipped')
        self.engine.answer_llm.call = Mock(return_value=(None, 'controlled answer timeout'))
        self.engine.answer_llm.last_call = dict(role='answer', actual_called=False, status='skipped')

    def tearDown(self):
        self.temp.cleanup()

    def session(self, order=None):
        session = self.store.new_session(self.user['id'])
        if order:
            self.engine.bind_order(self.user, session['id'], order['id'])
        return session

    def chat(self, session, text):
        return self.engine.chat(self.user, session['id'], text)

    def assert_not_handed_off(self, result, before_tickets):
        self.assertEqual(result['session']['status'], 'ongoing')
        self.assertNotEqual(result['message']['intent'], 'transfer_human')
        self.assertFalse(result['message'].get('handoff'))
        self.assertIsNone(result['message'].get('handoff_offer'))
        self.assertFalse(result['session']['state'].get('transfer_requested'))
        self.assertFalse(any(step['node'] == 'N5' for step in result['message']['trace']))
        self.assertEqual(self.store.tickets(self.user['id']), before_tickets)

    def assert_unbound_quality(self, result, before_tickets):
        self.assert_not_handed_off(result, before_tickets)
        state = result['session']['state']
        self.assertEqual(result['message']['intent'], 'return_consult')
        self.assertEqual(state['active_task']['quality_context']['kind'], 'reported')
        self.assertTrue(state['awaiting_order'])
        self.assertFalse(state['slots'].get('order_id'))
        self.assertIsNone(state['active_task'].get('order_id'))
        self.assertIn('订单', result['message']['content'])

    def human_suggestion(self):
        return dict(intent='transfer_human', rewritten_query=ORIGINAL,
                    emotion='中性', slots=dict(order_id=None, product_name=None))

    def test_original_without_bound_order_and_with_or_without_period(self):
        for text in [ORIGINAL, ORIGINAL + '。']:
            with self.subTest(text=text):
                session = self.session()
                before = self.store.tickets(self.user['id'])
                result = self.chat(session, text)
                self.assert_unbound_quality(result, before)
                self.assertIn('有质量问题', result['session']['state']['active_task']['quality_summary'])

    def test_unbound_refusal_variants_still_request_order_without_guessing(self):
        for refusal in ['先别给我转人工', '暂时别帮我转人工', '别给我转人工',
                        '别急着转人工', '暂不需要人工', '不要给我转人工']:
            with self.subTest(refusal=refusal):
                session = self.session()
                before = self.store.tickets(self.user['id'])
                result = self.chat(session, '这件商品有质量问题，但' + refusal)
                self.assert_unbound_quality(result, before)

    def test_bind_order_after_missing_order_preserves_reported_quality(self):
        session = self.session()
        before = self.store.tickets(self.user['id'])
        first = self.chat(session, ORIGINAL)
        self.assert_unbound_quality(first, before)
        self.engine.bind_order(self.user, session['id'], self.custom['id'])
        second = self.chat(session, '这笔')
        self.assertEqual(second['session']['status'], 'ongoing')
        self.assertEqual(second['message']['intent'], 'return_consult')
        self.assertEqual(second['session']['state']['slots']['order_id'], self.custom['id'])
        self.assertEqual(second['session']['state']['active_task']['quality_context']['kind'], 'reported')
        self.assertFalse(second['message'].get('handoff'))
        self.assertEqual(self.store.tickets(self.user['id']), before)

    def test_known_custom_and_ordinary_orders_respect_current_refusal(self):
        for order in [self.custom, self.ordinary]:
            with self.subTest(order=order['id']):
                session = self.session(order)
                before = self.store.tickets(self.user['id'])
                original_order = copy.deepcopy(self.store.order(self.user['id'], order['id']))
                result = self.chat(session, '这件商品有质量问题，但先别给我转人工')
                self.assert_not_handed_off(result, before)
                self.assertEqual(result['message']['intent'], 'return_consult')
                self.assertEqual(result['session']['state']['active_task']['quality_context']['kind'], 'reported')
                self.assertEqual(self.store.order(self.user['id'], order['id']), original_order)

    def test_n2_fast_model_human_suggestion_cannot_override_customer_refusal(self):
        self.engine.fast_llm.contextual_intent.return_value = (self.human_suggestion(), None)
        session = self.session()
        before = self.store.tickets(self.user['id'])
        result = self.chat(session, ORIGINAL)
        self.assert_unbound_quality(result, before)
        self.engine.fast_llm.contextual_intent.assert_called()

    def test_n1_low_confidence_fast_model_cannot_override_customer_refusal(self):
        self.services.confidence = .4
        self.engine.fast_llm.contextual_intent.return_value = (self.human_suggestion(), None)
        session = self.session()
        before = self.store.tickets(self.user['id'])
        result = self.chat(session, ORIGINAL)
        self.assert_unbound_quality(result, before)

    def test_fast_timeout_keeps_quality_order_collection(self):
        self.services.confidence = .4
        session = self.session()
        before = self.store.tickets(self.user['id'])
        result = self.chat(session, ORIGINAL)
        self.assert_unbound_quality(result, before)

    def test_repeated_current_refusal_does_not_fall_through_to_followup_handoff(self):
        session = self.session()
        before = self.store.tickets(self.user['id'])
        for _ in range(3):
            result = self.chat(session, ORIGINAL)
            self.assert_not_handed_off(result, before)
            self.assertEqual(result['session']['state']['active_task']['quality_context']['kind'], 'reported')

    def test_business_intent_with_current_refusal_is_not_human_request(self):
        for query, expected in [
            ('先别给我转人工，我想查询这笔订单的物流', 'logistics'),
            ('先别给我转人工，我想查退款进度', 'refund_progress'),
        ]:
            with self.subTest(query=query):
                session = self.session()
                before = self.store.tickets(self.user['id'])
                result = self.chat(session, query)
                self.assert_not_handed_off(result, before)
                self.assertEqual(result['message']['intent'], expected)
                self.assertTrue(result['session']['state']['awaiting_order'])

    def test_unbound_positive_human_request_still_transfers(self):
        for text in ['请给我转人工', '这件商品有质量问题，请给我转人工',
                     '没有质量问题，请给我转人工', '先别退款，请给我转人工']:
            with self.subTest(text=text):
                session = self.session()
                before = len(self.store.tickets(self.user['id']))
                result = self.chat(session, text)
                self.assertEqual(result['session']['status'], 'transferred')
                self.assertEqual(result['message']['intent'], 'transfer_human')
                self.assertEqual(len(self.store.tickets(self.user['id'])), before + 1)

    def test_rag_failure_cannot_automatically_transfer_current_refusal(self):
        session = self.session(self.custom)
        before = self.store.tickets(self.user['id'])
        self.services.rag = Mock(return_value=dict(passed=False, cache_mode='full', hits=[]))
        result = self.chat(session, ORIGINAL)
        self.assert_not_handed_off(result, before)
        self.assertEqual(result['session']['state']['active_task']['quality_context']['kind'], 'reported')

    def test_confirmed_offer_can_submit_issue_text_containing_prior_refusal(self):
        session = self.session(self.custom)
        first = self.chat(session, '这件定制商品有质量问题')
        offer = first['message']['handoff_offer']
        before = len(self.store.tickets(self.user['id']))
        # Clicking and confirming a current valid offer is a new explicit consent;
        # quoted issue wording must not turn it into another automatic route.
        result = self.engine.request_handoff(self.user, session['id'], offer['id'], ORIGINAL)
        self.assertEqual(result['session']['status'], 'transferred')
        self.assertEqual(len(self.store.tickets(self.user['id'])), before + 1)
        self.assertTrue(result['message']['handoff']['review_context']['customer_reported_quality_issue'])


if __name__ == '__main__':
    unittest.main(verbosity=2)
