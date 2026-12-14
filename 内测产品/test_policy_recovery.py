"""Question-focused fallback must remain grounded when an answer provider fails."""
import unittest
from datetime import datetime
from campaign_policy import fallback,consistent
from general_policy_reply import general_reply,select_general_hits
from seed import TZ


def hit(title,body):return dict(article_title=title,text='### '+title+'\n\n'+body)


class FocusedCampaignFallbackTests(unittest.TestCase):
    def setUp(self):
        self.campaign=dict(id='double11_2026',label='2026年双11',number='11',year='2026',
            campaign_start='2026-10-14T20:00:00+08:00',campaign_end='2026-11-11T23:59+08:00',threshold_yuan=300,discount_yuan=50)
        self.now=datetime(2026,11,19,tzinfo=TZ)
        self.stacking=hit('优惠叠加','优惠券、跨店满减、红包和支付优惠是否可以叠加，按照各项权益的互斥条件及结算结果执行。不得仅凭优惠名称承诺所有权益可以同时使用。')
        self.time=hit('活动时间','活动时间为2026年10月14日20:00至2026年11月11日23:59。限时专场、优惠券和其他活动权益的生效时间及使用期限，按对应活动页面展示执行。')
        self.discount=hit('跨店满减','参加该档跨店满减的商品，每满300元减50元。')
    def test_stacking_answers_first_without_repeating_threshold_or_dates(self):
        text=fallback(self.campaign,[self.time,self.discount,self.stacking],self.now,query='2026年双11每满300减50，优惠券可以一起用吗？')
        self.assertTrue(text.startswith('不一定能一起用。'));self.assertIn('互斥',text)
        self.assertNotIn('不得仅凭',text);self.assertNotIn('每满300',text);self.assertNotIn('10月14',text)
        self.assertIn('活动已经结束',text);self.assertTrue(consistent(text,self.campaign,self.now))
    def test_missing_stacking_rule_does_not_invent_coupon_compatibility(self):
        text=fallback(self.campaign,[self.discount],self.now,query='优惠券和满减能叠加吗')
        self.assertIn('不足以确认',text);self.assertNotIn('可以叠加',text);self.assertNotIn('每满300',text)
        self.assertTrue(consistent(text,self.campaign,self.now))
    def test_time_question_uses_requested_end_not_discount(self):
        text=fallback(self.campaign,[self.discount,self.time],self.now,query='双11活动什么时候结束')
        self.assertIn('已于2026年11月11日23:59结束',text);self.assertNotIn('每满',text);self.assertNotIn('10月14',text)
        self.assertTrue(consistent(text,self.campaign,self.now))
    def test_threshold_question_uses_verified_campaign_discount(self):
        text=fallback(self.campaign,[self.stacking,self.time],self.now,query='双11跨店满减门槛是多少')
        self.assertIn('每满300元减50元',text);self.assertNotIn('互斥',text);self.assertTrue(consistent(text,self.campaign,self.now))
    def test_coupon_restoration_is_not_answered_as_stacking(self):
        restore=hit('返券','取消或退货后优惠券是否返还，按券种、拆单和退货范围核实。')
        text=fallback(self.campaign,[self.stacking,restore],self.now,query='双11退货会返券吗')
        self.assertIn('返还',text);self.assertNotIn('互斥',text);self.assertNotIn('每满300',text)
    def test_double12_active_fallback_preserves_own_campaign_and_amount(self):
        active={**self.campaign,'id':'double12_2026','label':'2026年双12','number':'12','campaign_start':'2026-11-14T20:00:00+08:00','campaign_end':'2026-12-18T23:59+08:00','discount_yuan':200}
        text=fallback(active,[],self.now,query='双12满减是多少')
        self.assertIn('减200',text);self.assertIn('正在进行',text);self.assertNotIn('双11',text)
        self.assertTrue(consistent(text,active,self.now))
    def test_old_signature_remains_compatible(self):
        text=fallback(self.campaign,[self.stacking],self.now)
        self.assertIn('已于2026年11月11日23:59结束',text);self.assertIn('每满300元减50元',text)


class GeneralPolicyFallbackTests(unittest.TestCase):
    def setUp(self):
        self.deadline=hit('七十日无理由退货','符合适用条件的商品，消费者可自签收次日起七十个自然日内提出无理由退货通知。')
        self.intact=hit('商品完好','无理由退货商品应保持原有品质、功能，配件及标识应齐全。')
        self.exception=hit('不适用无理由退货的商品','消费者定作的商品不适用法定七十日无理由退货。')
    def test_general_deadline_explains_conditions_without_an_order(self):
        text=general_reply('商品收到货几天内可以无条件退款',[self.exception,self.intact,self.deadline])
        self.assertTrue(text.startswith('无理由退货需要符合适用条件'))
        self.assertIn('签收次日起七十个自然日',text);self.assertIn('配件',text);self.assertIn('定作',text)
        self.assertNotIn('法定七十日',text);self.assertNotIn('提供订单',text)
    def test_missing_exception_evidence_is_not_fabricated(self):
        text=general_reply('退货有哪些条件',[self.deadline])
        self.assertIn('七十',text);self.assertNotIn('定作',text);self.assertNotIn('质量',text)
    def test_refund_arrival_selects_arrival_rule_without_promising_order_result(self):
        arrival=hit('渠道入账','银行卡退款通常可参考一至五个工作日，具体以退款明细和收款账户记录为准。')
        text=general_reply('退款到账一般多久',[self.deadline,arrival])
        self.assertIn('一至五个工作日',text);self.assertNotIn('七十',text);self.assertNotIn('已经退款',text)
    def test_unrelated_hits_cannot_answer_a_specific_arrival_question(self):
        text=general_reply('退款到账需要多久',[self.deadline])
        self.assertIn('不足以准确说明',text);self.assertNotIn('七十',text)
    def test_general_custom_rule_does_not_claim_current_product_is_custom(self):
        text=general_reply('定制商品适用无理由退货吗',[self.deadline,self.exception])
        self.assertIn('定作',text);self.assertNotIn('这笔',text);self.assertNotIn('您的商品',text)
    def test_internal_quality_warning_is_customerized(self):
        quality=hit('质量问题','质量问题仍可申请售后。不能把无理由限制扩大为所有售后都不处理。')
        text=general_reply('质量问题的规则是什么',[quality])
        self.assertNotIn('不能把无理由限制扩大',text);self.assertIn('申请售后核实',text)
    def test_empty_results_have_explicit_evidence_gap(self):
        self.assertIn('不足以准确说明',general_reply('退款规则',[]))
    def test_application_deadline_filters_refund_processing_time_from_same_number(self):
        processing=hit('退款期限','商家应当自收到退回商品之日起七十日内退款。')
        applicability=hit('规则适用','平台不得排除消费者依法享有的退货权利。')
        hits=[processing,self.deadline,applicability];before=list(hits)
        selected=select_general_hits('商品收到货几天内可以无条件退款',hits)
        self.assertEqual(selected,[self.deadline]);self.assertIs(selected[0],self.deadline)
        self.assertEqual(hits,before)
        self.assertNotIn('退回商品之日',general_reply('商品收到货几天内可以无条件退款',selected))
    def test_selection_retains_retrieved_conditions_and_exceptions(self):
        hits=[self.exception,self.intact,self.deadline]
        selected=select_general_hits('退货需要什么条件，签收后多少天可以申请',hits)
        self.assertEqual(selected,[self.deadline,self.intact,self.exception])
        self.assertEqual(general_reply('退货需要什么条件',selected),general_reply('退货需要什么条件',hits))


if __name__=='__main__':unittest.main()
