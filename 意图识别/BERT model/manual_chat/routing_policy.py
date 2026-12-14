"""Conservative complaint escalation; BERT scores remain unchanged.

This layer is not a sentiment classifier or a complete OOS/context router.
"""
import re
import unicodedata

POLICY_VERSION = 'complaint-1.0'
RULES = (
    ('explicit_complaint', '当前明确要求投诉处理',
     r'(?:我要|我想|我要求|现在要|必须|正式|我得|准备)(?:向你们|对你们|进行|提出)?投诉'),
    ('quality_complaint', '质疑商品质量或做工，带有明显贬责',
     r'(?:质量|品质|做工|品控).{0,12}(?:就这样|就这水平|就这\b|差得|差到|差成|太差|这么差|很差|真差|太烂|垃圾|不过关|不合格|不行|敷衍|也敢卖|好意思卖|太离谱|烂成)'),
    ('quality_rhetorical', '以反问方式否定商家宣称的品质',
     r'(?:这就是|就这).{0,10}(?:你们|你家|所谓).{0,8}(?:质量|品质|做工)'),
    ('product_abuse', '直接贬责收到的商品',
     r'(?:你们卖的|你家卖的|收到的东西|收到的货|这东西|这商品|这产品|这货|这玩意).{0,12}(?:破玩意|垃圾|破烂|烂成|太烂|差劲|次品)'),
    ('defect_with_anger', '商品损坏伴随强烈贬责',
     r'(?:刚|才|只).{0,8}(?:坏了|坏掉|开裂|散架|断了).{0,18}(?:垃圾|离谱|糊弄|太烂|坑人)'),
    ('service_complaint', '直接贬责服务态度或处理方式',
     r'(?:服务|客服|售后|态度|处理|答复).{0,12}(?:就这样|恶劣|太差|差劲|敷衍|踢皮球|不耐烦|很不满意|太不负责|答非所问|不把.{0,6}当回事)'),
    ('service_rhetorical', '以反问方式贬责服务态度',
     r'(?:就这|就这么个)(?:服务|态度)'),
    ('merchant_accusation', '指责商家欺骗、推诿或敷衍',
     r'(?:你们|你家|贵店|这家店).{0,16}(?:骗人|欺骗|坑骗|糊弄|敷衍|踢皮球|打发|推卸责任|不负责任|不把.{0,6}当回事)'),
    ('bot_failure_complaint', '抱怨机器人反复无效答复',
     r'(?:机器人|自动回复).{0,12}(?:答非所问|根本解决不了|完全没用)'),
    ('directed_frustration', '对商家表达强烈不满',
     r'(?:我对你们.{0,10}(?:很不满意|太失望)|(?:受够了|忍无可忍).{0,8}(?:你们|你家|这家店))'),
)
COMPILED = [(key, reason, re.compile(pattern)) for key, reason, pattern in RULES]
REFUSAL = re.compile(r'(?:不用|不需要|不要|别|无需|暂不|不想)(?:再|给我|帮我|为我|先)?(?:转接?|接入|找|安排|联系)?(?:人工|真人|专员)')
REPORTED_QUOTE = re.compile(r'(?:有人|别人|朋友|客户|样本|例句|原话|他说|她说)[^。！？\n]{0,14}[“「\"]([^”」\"]*)[”」\"]')
RESOLVED = re.compile(r'(?:已经|现已|现在已|都已|已)(?:处理好|解决|和解|满意)')


def complaint_match(text):
    text = re.sub(r'\s+', '', unicodedata.normalize('NFKC', text).lower())
    if re.search(r'(?:这句话|这句表达|这句测试).{0,12}(?:意图|标签|分类)|(?:帮我|请).{0,5}(?:写|分析).{0,10}(?:话术|回复|意图)', text):
        return None
    if REFUSAL.search(text):
        return None
    text = REPORTED_QUOTE.sub('', text)
    # Prior complaints are background when the message explicitly switches to now.
    if re.search(r'之前|昨天|以前|上次|曾经', text):
        parts = re.split(r'现在|目前|这次', text)
        if len(parts) > 1:
            text = parts[-1]
    if RESOLVED.search(text) and not re.search(r'(?:但是|不过|然而|但).*(?:不满|敷衍|投诉|糊弄|垃圾|太差)', text):
        return None
    clauses = re.split(r'[，,。.!！？?；;\n]', text)
    active = []
    for clause in clauses:
        # Hypothetical and denied allegations are not a current complaint.
        if re.match(r'(?:我)?(?:如果|假如|假设|要是|万一|并不是|不是说|不是|并非|没有说|不觉得|并不觉得)', clause):
            continue
        if re.search(r'(?:(?<!是)不是|并非|没有|并未|不算|谈不上).{0,10}(?:敷衍|欺骗|骗人|糊弄|太差|很差|就这样|恶劣|垃圾)', clause):
            continue
        active.append(clause)
    current = '，'.join(active)
    for key, reason, pattern in COMPILED:
        match = pattern.search(current)
        if match:
            return dict(rule_id=key, reason=reason, matched_text=match.group(0))
    return None


def apply_routing(text, prediction):
    """Return a new prediction with separate routing evidence, no fake probabilities."""
    match = complaint_match(text)
    intent = 'transfer_human' if match else prediction['intent']
    routing = dict(action='route', intent=intent, source='complaint_policy' if match else 'bert',
                   policy_version=POLICY_VERSION, overridden=intent != prediction['intent'],
                   rule_id=match['rule_id'] if match else None,
                   reason=match['reason'] if match else '沿用原始 BERT 分类',
                   matched_text=match['matched_text'] if match else None)
    return dict(prediction, routing=routing)


def final_intent(prediction):
    return prediction.get('routing', {}).get('intent', prediction['intent'])
