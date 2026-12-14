"""Customer-facing quality review policy; an allegation is not an approved refund."""
import re

INTERNAL_COPY=('不能把无理由限制扩大为所有售后都不处理','不向消费者展示','内部规则','事实门禁')

def quality_context(text):
    positive=r'质量.{0,6}(?:问题|不合格|不达标)|(?:存在|有|出现).{0,4}(?:故障|瑕疵|破损|裂口|质量问题)|坏了|损坏|漏水|瑕疵|破损|脱线|开线|破了|做错|刻字.{0,6}(?:错误|不对|错了)|尺寸.{0,5}(?:不对|不符|不一致)|(?:没|没有)按.{0,8}(?:尺寸|要求|约定)|与.{0,8}约定.{0,5}不符'
    if not re.search(positive,text):return dict(kind='none')
    # Conditions and quoted subjects can span commas; only a clear contrast starts a new scope.
    contrast=re.search(r'(?:但是|不过|但|而)(?:我|我的|这件|这笔|实际|现在)',text)
    if contrast:text=text[contrast.start():]
    if re.search(r'(?:之前|上次|以前|原来).{0,30}(?:质量|故障|坏|破损).{0,30}(?:已(?:经)?解决|处理好了|修好了)',text):return dict(kind='historical')
    first=re.search(positive,text)
    prefix=text[:first.start()] if first else text
    conditional=bool(re.search(r'如果|假如|假设|万一|要是|若(?:是|有)|比如|举例|会不会|是否会|一旦',prefix))
    third_party=bool(re.search(r'朋友|别人|同事|转述|只是引用|他(?:的|说|买的)|她(?:的|说|买的)',prefix))
    result='none'
    for clause in re.split(r'[，,。；;！？!?]|但是|不过|但',text):
        if not re.search(positive,clause):continue
        if re.search(r'质量.{0,4}(?:没|没有|不存在).{0,3}问题|(?:没有|并无|不存在|并未|不是|没|无).{0,5}(?:质量.{0,3}问题|漏水|瑕疵|破损|故障|做错|坏|损坏|脱线|开线|破了)',clause):result='denied';continue
        if conditional or re.search(r'如果|假如|假设|万一|要是|若(?:是|有)|比如|举例|会不会|是否会|一旦',clause):result='conditional';continue
        if third_party or (re.search(r'朋友|别人|同事|转述|只是引用|他(?:的|说)|她(?:的|说)',clause) and not re.search(r'我(?:这件|这笔|自己|收到的|买的)',clause)):result='third_party';continue
        return dict(kind='reported')
    return dict(kind=result)


def customer_quality_reply(order,reported,offer=True):
    name=order['product_name']
    if reported:
        start=f'了解，你反馈这笔{name}存在质量或与约定不符的问题，可以申请人工售后审核。'
    elif order.get('custom_made'):
        start=f'这笔{name}属于按个人要求定作的商品，不适用本平台七十日无理由退货。如果商品存在质量问题或与约定不符，仍可以申请人工售后审核。'
    else:
        start=f'如果这笔{name}存在质量问题或与约定不符，可以申请人工售后审核。'
    action='点击下方「转人工申请」，说明商品问题并提供相关凭证，由人工核实。' if offer else '如需人工核实，可以再告诉我具体问题。'
    return start+'\n'+action+'审核通过且符合退款条件后，可按售后流程办理退款；本次人工审核需提交后受理，退款结果以实际处理记录为准。'


def complete_quality_reply(reply,requirements):
    if any(phrase in reply for phrase in INTERNAL_COPY):return False
    if not requirements or not requirements.get('quality_review'):return True
    if not re.search(r'质量|约定|故障|破损|瑕疵',reply):return False
    if '人工' not in reply or not re.search(r'审核|核实',reply) or '退款' not in reply:return False
    if not re.search(r'审核.{0,12}(?:通过|结果)|符合.{0,8}(?:条件|要求)|核实.{0,8}(?:后|结果)|以.{0,12}(?:审核|核实)',reply):return False
    if re.search(r'一定.{0,8}退款|保证.{0,8}退款|(?:已(?:经)?|立即|直接)(?:给你|为你|帮你)?(?:办理)?退款|退款(?:已|已经|成功)|无需.{0,6}(?:审核|核实)',reply):return False
    if re.search(r'(?:无条件|必定|肯定|无须).{0,8}退款|(?:审核|核实).{0,5}(?:不需要|不用)',reply):return False
    if re.search(r'已(?:经)?(?:为你|为您|帮你|帮您)?(?:提交|创建|发起|申请).{0,12}(?:审核|人工|售后)|(?:审核|售后|人工)(?:申请)?已(?:经)?(?:提交|创建)|已(?:经)?(?:为你|为您|帮你)?转(?:接)?人工|转接成功',reply):return False
    if requirements.get('offer_available') is True and not re.search(r'转人工申请|点击.{0,12}(?:人工|审核)|(?:按钮|入口).{0,10}(?:人工|审核)',reply):return False
    if requirements.get('offer_available') is False and re.search(r'点击下方|下方.{0,5}(?:按钮|入口)|点击.{0,8}转人工|页面.{0,8}(?:入口|按钮)',reply):return False
    if requirements.get('quality_reported') is False and re.search(r'(?:你|您)(?:反馈|反映|表示|说).{0,12}(?:有|存在|出现).{0,6}(?:质量|故障|瑕疵|破损)|(?:你|您)(?:反馈|反映|表示|说).{0,12}质量.{0,4}问题',reply):return False
    if requirements.get('custom_return') and not ('无理由' in reply and re.search(r'不适用|不支持|不能|不属于',reply)):
        return False
    return True
