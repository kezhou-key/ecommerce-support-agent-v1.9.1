"""Resolve consultation scope separately from the six top-level intents.

Literal user intent and current facts bound model suggestions. A bound order is
context, not proof that an otherwise general question concerns that order.
"""
import re

SCOPES={'general_policy','order_specific','action_request','unspecified'}
RULE_WORDS=re.compile(r'规则|政策|条件|期限|时限|几天|多少天|多久|运费|拆封|包装|定制|无理由|无条件|退换|退货|退款|到账')
RULE_FOLLOWUP=re.compile(r'^(?:(?:我|就|先|只|想|要|是|的|下|一下|了解|咨询|问|看看|看|平台|通用|一般|相关|这些|这个|那个|退货|退款|售后|规则|政策|条件)|\s|[，,。？！!?])+$')
NO_ORDER=re.compile(r'(?:不用|不必|无需|不需要|不要)(?:管|关联|绑定|提供|指定|查询|查|看).{0,8}(?:哪笔|具体|任何|这笔|订单)|只(?:是|想|要)?(?:了解|咨询|问|看).{0,10}(?:通用|平台|规则|政策)|(?:通用|一般)(?:的)?(?:规则|政策)|不(?:是)?问.{0,8}(?:这笔|具体订单)')
SPECIFIC=re.compile(r'DD\d{8,18}|这(?:一)?(?:笔|件|单)|这(?:个)?订单|我这个|该订单|我的(?:订单|退款|快递|包裹|商品)|我(?:买|收到|退回|申请|支付|付了)|(?:钱|退款).{0,8}(?:还没|没到|未到)|拆封了|已经拆|已拆|尾号|后四位|末四位',re.I)
ACTION=re.compile(r'(?:我要|我想|我现在要|帮我|请帮我|给我|立即|马上)(?:办理|提交|申请|取消|修改|更改)?(?:退货|退款|退钱|取消订单|改地址)|^申请退货[。！!]*$|取消(?:这笔|这个)?订单|修改.{0,5}地址|改(?:收货)?地址')
GENERAL_REFUND=re.compile(r'(?:退款|退钱).{0,10}(?:一般|通常|规则|流程|期限|时限|多久|几天|多少天|到账时间)|(?:一般|通常).{0,8}(?:退款|到账)')
GENERAL_RETURN=re.compile(r'(?:商品|收到货|签收|退货|退换|无理由|无条件).{0,14}(?:几天|多少天|期限|条件|规则|政策|流程)|(?:退货|退换|运费|包装|拆封|定制商品|质量问题).{0,14}(?:怎么|如何|谁|规则|条件|可以|适用|不适用)')


def is_rule_request(text):
    return bool(NO_ORDER.search(text) or re.search(r'规则|政策|通用|一般.{0,8}(?:退|物流|到账)',text))


def is_rule_followup(text):
    value=text.strip()
    return bool(NO_ORDER.search(value) or (re.search(r'规则|政策|条件',value) and RULE_FOLLOWUP.fullmatch(value)))


def policy_intent(text,task=None):
    """Domain for clearly general inquiries, including context-only followups."""
    prior=(task or {}).get('intent')
    if is_rule_followup(text) and prior in ['return_consult','refund_progress','logistics','promo_1111']:
        if not re.search(r'退货|退换|退款|到账|运费|物流|快递|活动|优惠|双',text):
            return prior
        if NO_ORDER.search(text) and not RULE_WORDS.search(NO_ORDER.sub('',text)):
            return prior
    if re.search(r'活动|优惠|满减|双(?:11|12|十一|十二)',text):
        return 'return_consult' if re.search(r'退货|退换|退券|返券',text) else 'promo_1111'
    if re.search(r'(?:物流|快递|包裹|发货|配送|签收).{0,12}(?:规则|政策|一般|通常|时限)|(?:规则|政策).{0,8}(?:物流|快递|发货)',text) and not SPECIFIC.search(text):return 'logistics'
    if GENERAL_REFUND.search(text) and not SPECIFIC.search(text):return 'refund_progress'
    if GENERAL_RETURN.search(text) and not SPECIFIC.search(text):return 'return_consult'
    if re.search(r'(?:退款|到账).{0,8}(?:规则|政策)|(?:规则|政策).{0,8}(?:退款|到账)',text):return 'refund_progress'
    if re.search(r'(?:退货|退换|运费).{0,8}(?:规则|政策)|(?:规则|政策).{0,8}(?:退货|运费)',text):
        return 'return_consult'
    return None


def recover_query(text,task,rewritten=None):
    """Keep the substantive rule question when this turn only rejects an order."""
    prior=(task or {}).get('normalized_query') or (task or {}).get('original_query') or ''
    if is_rule_followup(text) and prior and (NO_ORDER.search(text) or RULE_FOLLOWUP.fullmatch(text)):
        if re.search(r'几天|多少天|期限|退货|退换|退款|到账|物流|运费|活动|优惠',prior):return prior
    return rewritten or text


def resolve(text,intent,task=None,model_scope='unspecified',quality=None,explicit_order=None):
    """Return scope plus its auditable basis; no generated slot grants access."""
    quality=quality or {};prior=task or {}
    if ACTION.search(text) and not re.search(r'怎么|如何|条件|规则|流程|是否|能否',text):return 'action_request','explicit_action'
    if (prior.get('quality_context') or {}).get('kind')=='reported' and re.search(r'质量|故障|破损|瑕疵|售后',text) and not is_rule_request(text):
        return 'order_specific','reported_quality_followup'
    generic_quality=bool(re.search(r'(?:质量问题|瑕疵|破损|故障).{0,8}(?:规则|政策|一般|通常|怎么处理|如何处理)|(?:平台|一般|通常).{0,8}(?:质量|瑕疵|故障)',text))
    if quality.get('kind')=='reported' and not generic_quality:return 'order_specific','reported_quality_fact'
    if NO_ORDER.search(text):return 'general_policy','explicit_general_request'
    if explicit_order or SPECIFIC.search(text):return 'order_specific','explicit_order_reference'
    if (prior.get('quality_context') or {}).get('kind')=='reported' and re.match(r'那|那么|所以|刚才|还是',text) and not is_rule_request(text):
        return 'order_specific','reported_quality_followup'
    if re.search(r'查.{0,8}(?:退款|物流|快递|包裹|进度)|退款进度|到哪|多久到|发货了没|签收.*(?:没|未).{0,4}(?:收|拿)',text) and not re.search(r'规则|流程|一般|通常',text):
        return 'order_specific','specific_status_request'
    if is_rule_followup(text) and prior.get('query_scope')=='general_policy':return 'general_policy','general_task_continuation'
    if policy_intent(text,prior):return 'general_policy','general_rule_question'
    if re.search(r'规则|政策|一般|通常',text) and intent in ['return_consult','refund_progress','logistics']:
        return 'general_policy','general_rule_wording'
    if model_scope in SCOPES and model_scope!='unspecified':return model_scope,'fast_scope_suggestion'
    if intent=='promo_1111':return 'general_policy','campaign_rules'
    if prior.get('query_scope')=='general_policy' and is_rule_followup(text):return 'general_policy','general_task_continuation'
    return 'order_specific','order_business_default'
