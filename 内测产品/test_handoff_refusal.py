"""Refusal regressions against real engine/store with controlled BERT and LLM outputs."""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from engine import Engine
from store import Store
from test_quality_review import PolicyServices


class HandoffRefusalTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'refusal.sqlite')
        self.user = next(u for u in self.store.users() if u['name'] == 'jack')
        self.order = next(o for o in self.store.orders(self.user['id'])
                          if o['custom_made'] and o['status'] == 'signed')
        self.services = PolicyServices()
        # Reproduce the observed high-confidence model label rather than assuming
        # that a corrected BERT classification would fix the backend rule.
        self.services.intent = 'transfer_human'
        self.services.confidence = .9938945174217224
        self.engine = Engine(self.store, self.services)
        self.engine.fast_llm.contextual_intent = Mock(return_value=(None, 'controlled fast fallback'))
        self.engine.fast_llm.last_call = dict(role='fast', actual_called=False, status='skipped')
        self.engine.answer_llm.call = Mock(return_value=(None, 'controlled answer fallback'))
        self.engine.answer_llm.last_call = dict(role='answer', actual_called=False, status='skipped')

    def tearDown(self):
        self.temp.cleanup()

    def new_bound_session(self):
        session = self.store.new_session(self.user['id'])
        self.engine.bind_order(self.user, session['id'], self.order['id'])
        return session

    def assert_quality_refusal(self, text):
        session = self.new_bound_session()
        before_order = copy.deepcopy(self.store.order(self.user['id'], self.order['id']))
        before_tickets = self.store.tickets(self.user['id'])
        result = self.engine.chat(self.user, session['id'], text)
        self.assertEqual(result['session']['status'], 'ongoing')
        self.assertEqual(result['message']['intent'], 'return_consult')
        self.assertEqual(result['session']['state']['active_task']['quality_context']['kind'], 'reported')
        self.assertEqual(result['session']['state']['slots']['order_id'], self.order['id'])
        self.assertIsNone(result['message'].get('handoff_offer'))
        self.assertIsNone(result['session']['state'].get('handoff_offer'))
        self.assertFalse(result['message'].get('handoff'))
        self.assertFalse(any(step['node'] == 'N5' for step in result['message']['trace']))
        self.assertEqual(self.store.tickets(self.user['id']), before_tickets)
        self.assertEqual(self.store.order(self.user['id'], self.order['id']), before_order)
        self.assertIn('你反馈', result['message']['content'])

    def test_original_quality_report_and_do_not_transfer_now(self):
        self.assert_quality_refusal('这件定制商品有质量问题，但先别给我转人工。')

    def test_new_refusal_wordings_preserve_quality_without_handoff(self):
        for suffix in [
            '暂时别帮我转人工', '别给我转人工', '先别转人工',
            '别急着给我转人工', '暂不转人工', '先别给我转真人',
            '暂时别帮我找主管',
        ]:
            with self.subTest(suffix=suffix):
                self.assert_quality_refusal('这件定制商品有质量问题，但' + suffix + '。')

    def test_existing_refusal_wordings_still_preserve_quality(self):
        for suffix in ['不用转人工', '不想转人工', '不要给我转人工', '不需要人工', '无需人工']:
            with self.subTest(suffix=suffix):
                self.assert_quality_refusal('这件定制商品有质量问题，但' + suffix + '。')

    def test_refusal_clears_existing_quality_offer_instead_of_leaving_stale_button(self):
        session = self.new_bound_session()
        state = self.store.session(self.user['id'], session['id'])['state']
        state['handoff_offer'] = dict(id='previous-quality-offer', order_id=self.order['id'])
        offer = self.engine.quality_offer(dict(state=state), self.order, True,
                                          '有质量问题，但先别给我转人工。')
        self.assertIsNone(offer)
        self.assertIsNone(state['handoff_offer'])

    def test_explicit_positive_requests_and_quality_denial_still_transfer(self):
        for text in [
            '请给我转人工。',
            '这件定制商品没有质量问题，请给我转人工。',
            '先别退款，请给我转人工。',
            '请帮我换个别的人工客服。',
            '请帮我换别人处理。',
        ]:
            with self.subTest(text=text):
                session = self.new_bound_session()
                before = len(self.store.tickets(self.user['id']))
                result = self.engine.chat(self.user, session['id'], text)
                self.assertEqual(result['session']['status'], 'transferred')
                self.assertEqual(result['message']['intent'], 'transfer_human')
                self.assertTrue(result['message']['handoff']['id'])
                self.assertEqual(len(self.store.tickets(self.user['id'])), before + 1)


if __name__ == '__main__':
    unittest.main(verbosity=2)
