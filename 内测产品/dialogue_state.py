"""Serializable task state for multi-turn service conversations.

History is an audit trail; the active task is the source for routing, retrieval
and business decisions.  Order and task changes invalidate pending operations.
"""
import copy
import re
import uuid
from campaign_policy import references

VERSION = 4
BUSINESS = {'return_consult', 'refund_progress', 'logistics', 'promo_1111'}
DEFAULT_QUERY = {
    'return_consult': '这笔订单退货需要满足什么条件',
    'refund_progress': '查询这笔订单的退款进度',
    'logistics': '查询这笔订单的物流状态',
    'promo_1111': '咨询活动优惠规则',
}
ACK = re.compile(r'好的?|好吧|嗯嗯?|行|可以|知道了|明白了|谢谢[你您]?|辛苦了[。！!]?')
CONTINUE = re.compile(r'继续|接着|下一个|下一项|继续下一个|继续处理下一项[。！!]?')
CANCEL = re.compile(r'不退了|不要退了|不用退了|不申请了|不用申请了|取消(?:退货|售后)?申请|不查了|不用查了|算了|先不办了')
TOPIC = re.compile(r'双(?:11|12|十一|十二|一一|一二)|活动|满减|优惠|快递|物流|包裹|退款|到账|退货|退换|运费|包装|拆封|质量|故障|破损|瑕疵|取消.{0,8}订单|改.{0,5}地址|签收|没收到')


def is_ack(text):
    return bool(ACK.fullmatch(text.strip(' ，,。！!')))


def is_continue(text):
    return bool(CONTINUE.fullmatch(text.strip(' ，,。！!')))


def topic_hint(text):
    if re.search(r'退货|退换|退券|返券|质量|运费|包装|拆封|取消.{0,8}订单|改.{0,5}地址', text): return 'return_consult'
    if re.search(r'双(?:11|12|十一|十二|一一|一二)|活动|满减|优惠券|促销', text): return 'promo_1111'
    if re.search(r'退款|到账|退钱|钱.{0,6}(?:没到|未到)', text): return 'refund_progress'
    if re.search(r'物流|快递|包裹|签收|没收到|没拿到|发货', text): return 'logistics'
    if re.search(r'退货|退换|运费|包装|拆封|质量|故障|破损|瑕疵|取消.{0,8}订单|改.{0,5}地址', text): return 'return_consult'
    return None


def action_kind(text):
    if re.search(r'取消(?:这笔|这个)?订单',text):return 'cancel'
    if re.search(r'修改.{0,5}地址|改(?:收货)?地址',text):return 'address'
    if re.search(r'签收.*(?:没|未).{0,5}(?:收|拿)|没拿到|没收到',text):return 'delivery_check'
    if re.search(r'我要退|想退|申请退|帮我退|办理退',text):return 'return'
    return None


def slot_reply(text):
    """Only high-information order selectors may bypass intent interpretation."""
    value = text.strip(' ，,。！!？?\"“”')
    if is_ack(value) or is_continue(value): return True
    if (re.search(r'记不清|不记得|想不起来|还是找不到|找不到(?:这笔|那笔)?订单|订单(?:号)?.{0,4}(?:忘了|找不到|不知道)|不知道(?:是)?哪(?:笔|单|个)',value)
            and not TOPIC.search(value)):
        return True
    if re.fullmatch(r'(?:就|是|选|选择|查|我要查|我要选)?(?:这|那)(?:一)?(?:笔|个|单|件)(?:订单|商品)?(?:吧|的)?', value): return True
    if re.fullmatch(r'(?:订单(?:号)?(?:是|为)?\s*)?DD\d{8,18}', value, re.I): return True
    if re.fullmatch(r'(?:不是.{0,30}[，,]?\s*(?:是|改成|换成)?)?(?:订单)?(?:尾号|后四位|末四位)[^\d]*\d{4}(?:的|那笔|那单|订单|这笔|吧)*', value): return True
    if re.fullmatch(r'(?:第(?:[一二三四五六七八九十]+|\d+)(?:个|笔|单)?|最后(?:一个|一笔|一单)?)(?:订单|吧)?', value): return True
    if re.search(r'不是|不对|错了|换成', value) and re.search(r'DD\d{8,18}|尾号|后四位|末四位', value, re.I): return not bool(TOPIC.search(re.sub(r'DD\d{8,18}', '', value, flags=re.I)))
    return False


def task_query(task):
    task=task or {}
    # A valid JSON rewrite can still contain only acknowledgement/slot text.
    # Preserve the original business question before falling back to a generic one.
    for raw in [task.get('normalized_query'),task.get('original_query')]:
        query=re.sub(r'DD\d{8,18}', '', str(raw or ''), flags=re.I).strip(' ，,。\"“”')
        if query and not slot_reply(query):return query
    return DEFAULT_QUERY.get(task.get('intent'),'')


def accept_rewrite(task, query):
    query=str(query or '').strip()[:1000]
    semantic=re.sub(r'DD\d{8,18}', '', query, flags=re.I).strip(' ，,。\"“”')
    campaign=task.get('campaign_id') or ''
    scoped=re.fullmatch(r'double(11|12)_(20\d{2})',campaign)
    refs=references(query)
    if scoped and any(ref['number']!=scoped.group(1) or (ref['year'] and ref['year']!=scoped.group(2)) for ref in refs):return task_query(task)
    if semantic and not slot_reply(semantic):task['normalized_query']=query
    return task_query(task)


def invalidate(state, reason):
    state['pending_action'] = None
    state['handoff_offer'] = None
    state['candidate_order_ids'] = []
    state['rag_cache'] = {}
    if state.get('active_task'):
        state['active_task']['delivery_ticket_id']=None
        state['active_task']['delivery_ticket_order_id']=None
    state['last_invalidation'] = reason


def archive(state, phase='superseded'):
    task = state.get('active_task')
    if task:
        prior = copy.deepcopy(task); prior['phase'] = phase
        state['task_history'] = (state.get('task_history', []) + [prior])[-12:]


def start_task(state, intent, query, quality=None, order_id=None, reason='new_task'):
    archive(state)
    invalidate(state, reason)
    task = dict(id='DT' + uuid.uuid4().hex[:12].upper(), intent=intent,
                original_query=query, normalized_query=query, quality_context=copy.deepcopy(quality or {'kind': 'none'}),
                quality_summary=query if (quality or {}).get('kind')=='reported' else '',
                action=None, order_id=order_id, phase='collecting', delivery_ticket_id=None,
                campaign_id=None,campaign_source=None,query_scope='unspecified',requires_order=True,scope_source='not_evaluated')
    state['active_task'] = task
    state['current_intent'] = intent
    state['followup_rounds'] = 0
    state['awaiting_order'] = False
    state['rag_cache'] = {}
    state['last_transition'] = reason
    return task


def ensure(state):
    for key, value in [('slots', {}), ('history', []), ('pending_intents', []), ('task_history', []),
                       ('candidate_order_ids', []), ('important_orders', []), ('rag_cache', {}),
                       ('awaiting_order', False), ('followup_rounds', 0), ('emotion', '中性')]:
        state.setdefault(key, copy.deepcopy(value))
    state['dialogue_state_version'] = VERSION
    task = state.get('active_task')
    if not isinstance(task, dict) or not task.get('id'):
        intent = state.get('current_intent')
        if intent in BUSINESS:
            query = next((row.get('content', '') for row in reversed(state['history'])
                          if row.get('role') == 'user' and not slot_reply(row.get('content', ''))
                          and TOPIC.search(row.get('content', ''))), DEFAULT_QUERY[intent])
            from quality_policy import quality_context
            task = dict(id='DT' + uuid.uuid4().hex[:12].upper(), intent=intent,
                        original_query=query, normalized_query=query, quality_context=quality_context(query),
                        quality_summary=query if quality_context(query).get('kind')=='reported' else '',
                        action=None, order_id=state['slots'].get('order_id'),
                        phase='awaiting_order' if state['awaiting_order'] else 'answered', delivery_ticket_id=None,
                        campaign_id=None,campaign_source=None)
            state['active_task'] = task
        else: state.setdefault('active_task', None)
        # Legacy confirmations have no task binding and must be reconfirmed.
        if state.get('pending_action') and not state['pending_action'].get('task_id'):
            state['pending_action'] = None
    if state.get('active_task'):
        state['active_task'].setdefault('campaign_id',None)
        state['active_task'].setdefault('campaign_source',None)
        state['active_task'].setdefault('query_scope','unspecified')
        state['active_task'].setdefault('requires_order',True)
        state['active_task'].setdefault('scope_source','legacy_not_evaluated')
    return state


def update_quality(task, quality, text=None):
    if quality.get('kind') != 'none':
        task['quality_context'] = copy.deepcopy(quality)
        if quality.get('kind')=='reported' and text:task['quality_summary']=text
        elif quality.get('kind')!='reported':task['quality_summary']=''


def ready_for_next(state):
    task = state.get('active_task') or {}
    return not state.get('awaiting_order') and not state.get('pending_action') and task.get('phase') in ['answered', 'completed', 'cancelled']
