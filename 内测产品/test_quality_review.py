"""Quality-after-sale regressions: controlled model outputs, no vendor requests."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from engine import Engine
from llm_clients import LLM
from quality_policy import quality_context, customer_quality_reply
from store import Store


INTERNAL_PHRASE = '不能把无理由限制扩大为所有售后都不处理。'
COMPLETE_NOTICE = ('这笔定制商品不适用七十日无理由退货。如果商品有质量问题，'
    '可以点击转人工申请，由人工核实；审核通过且符合退款条件后，按售后流程办理退款。')


class PolicyServices:
    """Stable classified intent and actual policy-like evidence for branch isolation."""
    state = 'ready'

    def __init__(self):
        self.intent = 'return_consult'
        self.confidence = .998
        rules = {
            12: '符合条件、商品完好的订单，可在本平台七十日内申请无理由退货。',
            13: '应核实商品完好情况、配件和标识。',
            14: '消费者定作的商品不适用本平台七十日无理由退货。',
            16: '商品有质量问题的，可以核实办理退货、更换或修理；无理由期限届满不终止质量责任。',
            17: '问题和责任需要核实时，可提供相关凭证并交由人工审核。',
            18: '质量责任对应的必要运输费用按核实结果处理。',
            19: '订单运费保障按实际权益处理。',
            23: '订单未发货可核对取消，发货后需要确认拦截。',
            28: '配送问题需核对当前订单物流记录。',
            36: '优惠券退回按规则核实。',
            46: '客服应如实说明服务范围。',
        }
        self.assets = SimpleNamespace(chunks={
            str(number): dict(text=text, metadata=dict(article_number=number))
            for number, text in rules.items()
        })

    def complaint_match(self, text):
        return None

    def predict(self, text):
        return dict(intent=self.intent, confidence=self.confidence,
            top3=[dict(intent=self.intent, score=self.confidence)],
            probabilities={self.intent: self.confidence},
            routing=dict(intent=self.intent, source='bert', overridden=False))

    def rag(self, query, intent, state, threshold):
        return dict(passed=True, cache_mode='full', query=query, hits=[
            dict(article_number=number, article_title='售后规则', text=row['text'],
                 score=.9, parent_chunk_id='test_rule_' + number)
            for number, row in self.assets.chunks.items() if number in ['14', '16', '17']
        ])


class QualityReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'quality.sqlite')
        self.user = next(u for u in self.store.users() if u['name'] == 'jack')
        self.other = next(u for u in self.store.users() if u['name'] == 'tom')
        self.order = next(o for o in self.store.orders(self.user['id']) if o['custom_made'])
        self.services = PolicyServices()
        self.engine = Engine(self.store, self.services)
        # Force the same safe evidence fallback as the user's timed-out second turn.
        self.engine.answer_llm.call = Mock(return_value=(None, '测试回答超时'))
        self.engine.answer_llm.last_call = dict(role='answer', actual_called=False, status='skipped')
        self.engine.fast_llm.contextual_intent = Mock(return_value=(None, '测试快速模型超时'))
        self.engine.fast_llm.last_call = dict(role='fast', actual_called=False, status='skipped')
        self.session = self.store.new_session(self.user['id'])

    def tearDown(self):
        self.temp.cleanup()

    def chat(self, text):
        return self.engine.chat(self.user, self.session['id'], text)

    def first_notice(self):
        return self.chat('我要退货' + self.order['id'])

    def assert_customer_review_notice(self, content):
        self.assertIn('质量', content)
        self.assertIn('人工', content)
        self.assertRegex(content, r'审核|核实')
        self.assertIn('退款', content)
        self.assertRegex(content, r'审核.{0,18}(?:通过|结果|符合)|符合.{0,8}退款')
        self.assertNotIn(INTERNAL_PHRASE, content)
        self.assertNotIn('退款已到账', content)
        self.assertNotIn('已经退款', content)

    def test_01_initial_custom_return_has_quality_exception_and_clickable_offer(self):
        before = copy.deepcopy(self.store.order(self.user['id'], self.order['id']))
        result = self.first_notice()
        self.assertEqual(result['message']['intent'], 'return_consult')
        self.assert_customer_review_notice(result['message']['content'])
        self.assertIn('无理由', result['message']['content'])
        offer = result['message']['handoff_offer']
        self.assertTrue(offer['id'])
        self.assertEqual(offer['order_id'], self.order['id'])
        self.assertFalse(offer['quality_reported'])
        self.assertEqual(result['session']['state']['handoff_offer']['id'], offer['id'])
        self.assertEqual(result['session']['status'], 'ongoing')
        self.assertEqual(self.store.tickets(self.user['id']), [])
        self.assertEqual(self.store.order(self.user['id'], self.order['id']), before)

    def test_02_reported_quality_uses_quality_flow_even_when_fixture_flag_is_false(self):
        self.assertFalse(self.order['quality_issue'])
        self.first_notice()
        result = self.chat('它的质量有问题')
        self.assertEqual(result['message']['intent'], 'return_consult')
        self.assert_customer_review_notice(result['message']['content'])
        self.assertTrue(result['message']['handoff_offer']['quality_reported'])
        self.assertEqual(result['message']['handoff_offer']['order_id'], self.order['id'])
        self.assertEqual(result['session']['status'], 'ongoing')
        self.assertEqual(self.store.tickets(self.user['id']), [])

    def test_03_fast_timeout_does_not_hide_quality_offer_or_lose_bound_order(self):
        self.first_notice()
        self.services.intent = 'chitchat'
        self.services.confidence = .5947
        result = self.chat('它的质量有问题')
        self.assertEqual(result['message']['intent'], 'return_consult')
        self.assertTrue(result['message']['handoff_offer']['quality_reported'])
        self.assertEqual(result['session']['state']['slots']['order_id'], self.order['id'])
        self.assertFalse(result['message'].get('needs_clarification', False))
        self.assert_customer_review_notice(result['message']['content'])

    def test_04_low_confidence_human_label_does_not_auto_transfer_conditional_quality_query(self):
        self.first_notice()
        self.services.intent = 'transfer_human'
        self.services.confidence = .5183
        result = self.chat('如果有质量问题，也不能申请售后吗？')
        self.assertEqual(result['session']['status'], 'ongoing')
        self.assertEqual(result['message']['intent'], 'return_consult')
        self.assertFalse(result['message']['handoff_offer']['quality_reported'])
        self.assertEqual(self.store.tickets(self.user['id']), [])

    def test_05_deny_hypothetical_third_party_and_history_do_not_become_quality_claims(self):
        expressions = [
            ('质量没问题，就是不喜欢', 'denied'),
            ('不是质量问题，只是我不想要了', 'denied'),
            ('如果有质量问题能退吗？', 'conditional'),
            ('朋友说他的窗帘有质量问题', 'third_party'),
            ('之前的质量问题已经处理好了', 'historical'),
        ]
        for text, expected in expressions:
            with self.subTest(text=text):
                self.assertEqual(quality_context(text)['kind'], expected)

    def test_06_real_quality_and_custom_spec_mismatch_are_current_reports(self):
        for text in ['它的质量有问题', '我收到的窗帘破了', '刻字做错了', '尺寸与确认的尺寸不一致']:
            with self.subTest(text=text):
                self.assertEqual(quality_context(text)['kind'], 'reported')
        self.assertEqual(quality_context('只是问一下价格')['kind'], 'none')

    def test_07_generated_customer_copy_has_no_internal_policy_phrase(self):
        for reported in [False, True]:
            with self.subTest(reported=reported):
                content = customer_quality_reply(self.order, reported)
                self.assert_customer_review_notice(content)

    def test_22_conditional_scope_survives_a_comma_before_quality_description(self):
        self.assertEqual(quality_context('如果收到后，发现质量有问题，能申请售后吗')['kind'], 'conditional')

    def test_23_third_party_scope_survives_a_comma(self):
        self.assertEqual(quality_context('朋友说，他买的窗帘质量有问题')['kind'], 'third_party')

    def test_24_negated_defects_do_not_become_reported_quality_problems(self):
        for text in ['没有漏水，就是不喜欢', '没有瑕疵，只是想退', '没有做错尺寸']:
            with self.subTest(text=text):
                self.assertEqual(quality_context(text)['kind'], 'denied')

    def test_30_conditional_question_about_human_review_is_not_a_transfer_request(self):
        self.first_notice()
        result = self.chat('如果有质量问题，需要人工审核吗？')
        self.assertEqual(result['session']['status'], 'ongoing')
        self.assertEqual(self.store.tickets(self.user['id']), [])
        self.assertFalse(result['message']['handoff_offer']['quality_reported'])
        self.assert_customer_review_notice(result['message']['content'])

    def test_31_consumer_denial_in_confirmation_corrects_previous_quality_report(self):
        self.first_notice()
        offer = self.chat('它的质量有问题')['message']['handoff_offer']
        self.assertTrue(offer['quality_reported'])
        self.engine.request_handoff(self.user, self.session['id'], offer['id'], '没有质量问题，只是不喜欢')
        tickets = self.store.tickets(self.user['id'])
        self.assertEqual(len(tickets), 1)
        self.assertIs(tickets[0]['review_context']['customer_reported_quality_issue'], False)

    def test_08_unreported_offer_requires_problem_description_before_handoff(self):
        offer = self.first_notice()['message']['handoff_offer']
        with self.assertRaises(ValueError):
            self.engine.request_handoff(self.user, self.session['id'], offer['id'])
        self.assertEqual(self.store.tickets(self.user['id']), [])
        self.assertEqual(self.store.session(self.user['id'], self.session['id'])['status'], 'ongoing')

    def test_09_confirm_handoff_creates_one_review_handoff_without_order_or_refund_mutation(self):
        self.first_notice()
        offer = self.chat('它的质量有问题')['message']['handoff_offer']
        before = copy.deepcopy(self.store.order(self.user['id'], self.order['id']))
        result = self.engine.request_handoff(self.user, self.session['id'], offer['id'])
        self.assertEqual(result['session']['status'], 'transferred')
        self.assertTrue(result['message'].get('handoff', {}).get('id'))
        self.assert_customer_review_notice(result['message']['content'])
        self.assertEqual(len(self.store.tickets(self.user['id'])), 1)
        self.assertEqual(self.store.order(self.user['id'], self.order['id']), before)
        self.assertIsNone(before['refund'])

    def test_10_handoff_retry_is_idempotent(self):
        self.first_notice()
        offer = self.chat('它的质量有问题')['message']['handoff_offer']
        first = self.engine.request_handoff(self.user, self.session['id'], offer['id'])
        count = len(self.store.messages(self.user['id'], self.session['id']))
        second = self.engine.request_handoff(self.user, self.session['id'], offer['id'])
        self.assertTrue(second['replayed'])
        self.assertEqual(first['message']['id'], second['message']['id'])
        self.assertEqual(len(self.store.tickets(self.user['id'])), 1)
        self.assertEqual(len(self.store.messages(self.user['id'], self.session['id'])), count)

    def test_11_foreign_customer_cannot_confirm_offer(self):
        offer = self.first_notice()['message']['handoff_offer']
        with self.assertRaises((LookupError, PermissionError)):
            self.engine.request_handoff(self.other, self.session['id'], offer['id'], '窗帘有破损')
        self.assertEqual(self.store.tickets(self.user['id']), [])
        self.assertEqual(self.store.tickets(self.other['id']), [])

    def test_12_unknown_or_stale_offer_cannot_transfer_a_different_order(self):
        offer = self.first_notice()['message']['handoff_offer']
        with self.assertRaises(ValueError):
            self.engine.request_handoff(self.user, self.session['id'], 'unknown-offer', '窗帘有破损')
        session = self.store.session(self.user['id'], self.session['id'])
        other_order = next(o for o in self.store.orders(self.user['id']) if o['id'] != self.order['id'])
        session['state']['slots'] = dict(order_id=other_order['id'], product_name=other_order['product_name'])
        self.store.update_session(self.user['id'], session)
        with self.assertRaises(ValueError):
            self.engine.request_handoff(self.user, self.session['id'], offer['id'], '窗帘有破损')
        self.assertEqual(self.store.tickets(self.user['id']), [])

    def test_13_closed_session_offer_is_not_executable(self):
        offer = self.first_notice()['message']['handoff_offer']
        self.store.end_session(self.user['id'], self.session['id'], 'closed')
        with self.assertRaises(ValueError):
            self.engine.request_handoff(self.user, self.session['id'], offer['id'], '窗帘有破损')

    def test_14_unreported_offer_can_be_confirmed_with_consumer_problem_description(self):
        offer = self.first_notice()['message']['handoff_offer']
        result = self.engine.request_handoff(self.user, self.session['id'], offer['id'], '窗帘边缘开线，想申请人工核实')
        self.assertEqual(result['session']['status'], 'transferred')
        self.assertEqual(len(self.store.tickets(self.user['id'])), 1)
        self.assertIsNone(self.store.order(self.user['id'], self.order['id'])['refund'])

    def test_15_confirm_dialog_rejects_sensitive_problem_description(self):
        offer = self.first_notice()['message']['handoff_offer']
        with self.assertRaises(ValueError):
            self.engine.request_handoff(self.user, self.session['id'], offer['id'], '我的支付密码是123456')
        self.assertEqual(self.store.tickets(self.user['id']), [])


class QualityAnswerContractTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.temp.name) / 'contract.sqlite')
        self.answer = LLM(self.store, 'answer')
        self.answer.last_call = dict(role='answer', actual_called=False, status='skipped')
        self.evidence = [dict(id='quality_rule', text=COMPLETE_NOTICE)]
        self.fallback = COMPLETE_NOTICE

    def tearDown(self):
        self.temp.cleanup()

    def respond(self, sentence, requirements=None):
        payload = dict(content=json.dumps(dict(sentences=[dict(text=sentence, evidence_ids=['quality_rule'])]), ensure_ascii=False),
                       model='controlled-test-answer', usage={})
        self.answer.call = Mock(return_value=(payload, None))
        return self.answer.answer('定制商品能退吗？', 'return_consult', self.evidence, [], self.fallback,
                                  requirements=requirements or dict(quality_review=True, custom_return=True))

    def test_16_llm_omitting_quality_exception_cannot_remove_mandatory_notice(self):
        reply, meta = self.respond('定制商品不适用七十日无理由退货。')
        self.assertEqual(reply, self.fallback)
        self.assertEqual(meta['source'], 'evidence_template')

    def test_17_internal_rule_sentence_is_never_accepted_as_customer_answer(self):
        reply, meta = self.respond(COMPLETE_NOTICE + INTERNAL_PHRASE)
        self.assertEqual(reply, self.fallback)
        self.assertEqual(meta['source'], 'evidence_template')
        self.assertNotIn(INTERNAL_PHRASE, reply)

    def test_18_approval_and_refund_condition_must_be_present(self):
        reply, meta = self.respond('定制商品不适用七十日无理由退货。有质量问题可以找人工处理退款。')
        self.assertEqual(reply, self.fallback)
        self.assertEqual(meta['source'], 'evidence_template')

    def test_19_complete_consumer_notice_can_be_used(self):
        reply, meta = self.respond(COMPLETE_NOTICE)
        self.assertEqual(reply, COMPLETE_NOTICE)
        self.assertEqual(meta['source'], 'llm')

    def test_20_timeout_returns_same_safe_consumer_notice(self):
        self.answer.call = Mock(return_value=(None, '测试回答超时'))
        reply, meta = self.answer.answer('它的质量有问题', 'return_consult', self.evidence, [], self.fallback,
                                        requirements=dict(quality_review=True))
        self.assertEqual(reply, self.fallback)
        self.assertEqual(meta['source'], 'evidence_template')

    def test_21_reported_quality_need_not_repeat_custom_no_reason_restriction(self):
        notice = '你反馈商品有质量问题，可以申请人工核实；审核通过且符合退款条件后，按售后流程办理退款。'
        reply, meta = self.respond(notice, dict(quality_review=True))
        self.assertEqual(reply, notice)
        self.assertEqual(meta['source'], 'llm')

    def test_25_unconditional_refund_claim_is_rejected_despite_review_disclaimer(self):
        reply, meta = self.respond(COMPLETE_NOTICE + '我们支持无条件退款，审核结果以实际为准。')
        self.assertEqual(reply, self.fallback)
        self.assertEqual(meta['source'], 'evidence_template')

    def test_26_unexecuted_review_submission_claim_is_rejected(self):
        reply, meta = self.respond(COMPLETE_NOTICE + '已为你提交审核申请。')
        self.assertEqual(reply, self.fallback)
        self.assertEqual(meta['source'], 'evidence_template')

    def test_27_available_offer_requires_a_consumer_application_entry(self):
        requirements = dict(quality_review=True, custom_return=True, offer_available=True)
        complete_without_entry = ('这笔定制商品不适用七十日无理由退货。如果商品有质量问题，'
            '可以由人工核实；审核通过且符合退款条件后，按售后流程办理退款。')
        reply, meta = self.respond(complete_without_entry, requirements)
        self.assertEqual(reply, self.fallback)
        self.assertEqual(meta['source'], 'evidence_template')
        reply, meta = self.respond(COMPLETE_NOTICE, requirements)
        self.assertEqual(reply, COMPLETE_NOTICE)
        self.assertEqual(meta['source'], 'llm')

    def test_28_unavailable_offer_cannot_claim_a_button_is_present(self):
        order = next(o for o in self.store.orders('u_jack') if o['custom_made'])
        self.fallback = customer_quality_reply(order, True, offer=False)
        notice = ('你反馈商品有质量问题，可以点击下方转人工申请按钮，由人工核实；'
            '审核通过且符合退款条件后，按售后流程办理退款。')
        reply, meta = self.respond(notice, dict(quality_review=True, offer_available=False))
        self.assertEqual(reply, self.fallback)
        self.assertEqual(meta['source'], 'evidence_template')
        self.assertNotRegex(reply, r'点击下方|转人工申请按钮')

    def test_29_unavailable_offer_allows_human_consultation_without_button_language(self):
        notice = '你反馈商品有质量问题，可以联系人工核实；审核通过且符合退款条件后，按售后流程办理退款。'
        reply, meta = self.respond(notice, dict(quality_review=True, offer_available=False))
        self.assertEqual(reply, notice)
        self.assertEqual(meta['source'], 'llm')

    def test_32_model_cannot_invent_an_existing_quality_report_when_none_was_made(self):
        notice = ('你反馈这件商品有质量问题，可以转人工申请，由人工核实；'
            '审核通过且符合退款条件后，按售后流程办理退款。')
        reply, meta = self.respond(notice, dict(quality_review=True, quality_reported=False))
        self.assertEqual(reply, self.fallback)
        self.assertEqual(meta['source'], 'evidence_template')

    def test_33_unexecuted_review_creation_claim_is_rejected(self):
        reply, meta = self.respond(COMPLETE_NOTICE + '已为你创建审核申请。')
        self.assertEqual(reply, self.fallback)
        self.assertEqual(meta['source'], 'evidence_template')


if __name__ == '__main__':
    unittest.main(verbosity=2)
