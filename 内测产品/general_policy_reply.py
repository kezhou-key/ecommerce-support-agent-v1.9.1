"""Consumer-facing recovery for general questions, using retrieved rules only."""
import re
from campaign_policy import customer_body


def select_general_hits(query,hits):
    """Share the same focused evidence between the answer LLM and its fallback.

    Return original hit objects without changing the audited retrieval result.
    Application deadlines and the time taken to refund returned goods are
    separate rules, even when both happen to contain the same number of days.
    """
    query=str(query or '')
    def title(hit):return str(hit.get('article_title') or (hit.get('metadata') or {}).get('article_title') or str(hit.get('text') or '').split('\n',1)[0])
    focused=True
    if re.search(r'到账|入账|几天.{0,5}(?:退回|退款)|退款.{0,6}(?:多久|几天|期限|时间)',query) and not re.search(r'签收|收到货|无理由|无条件',query):
        priorities=[r'渠道入账',r'退款期限',r'退款环节']
    elif re.search(r'退(?:到|回|往)哪|原路|路径|银行卡|支付渠道',query):priorities=[r'退款路径',r'礼品卡|补偿款',r'渠道入账']
    elif re.search(r'运费|谁出|谁承担|报销',query):priorities=[r'退货运费',r'运费保障']
    elif re.search(r'定制|定作|不适用|哪些.{0,6}不(?:能|可以)退',query):priorities=[r'不适用|定制例外',r'质量问题',r'问题核实']
    elif re.search(r'质量|故障|破损|瑕疵|描述不符',query):priorities=[r'质量问题',r'问题核实',r'不适用|定制例外']
    elif re.search(r'包装|拆封|完好|试用|调试',query):priorities=[r'商品完好',r'不适用|定制例外']
    else:
        priorities=[r'七十日无理由',r'商品完好',r'不适用|定制例外']
        focused=bool(re.search(r'退货|无理由|无条件|收到货|签收',query))
    selected=[]
    for pattern in priorities:
        for hit in hits:
            if re.search(pattern,title(hit)) and hit not in selected:selected.append(hit)
    if not selected and not focused:selected=list(hits[:2])
    return selected[:3]


def general_reply(query,hits):
    """Never turn a general policy explanation into a decision about an order."""
    query=str(query or '')
    selected=select_general_hits(query,hits)
    parts=[]
    replacements={
        '不能把无理由限制扩大为所有售后都不处理。':'无理由退货的限制不影响您就质量问题申请售后核实。',
        '不得以内部审批尚未完成为由无限期延后退款。':'商家不能以内部审批为由无限延后退款。',
        '不应要求消费者反复提供相同证明；责任存在争议的，交由人工核实。':'已能确认的问题无需反复提供相同证明；责任有争议时，可由人工核实。',
        '不作固定到账日期保证。':'具体到账时间以退款明细和收款账户记录为准。',
    }
    for hit in selected:
        raw=str(hit.get('text') or '')
        body=re.sub(r'^#{1,6}[^\n]*(?:\n|$)','',raw,flags=re.M).strip()
        body=customer_body(body.replace('法定七十日','平台七十日'))
        for before,after in replacements.items():body=body.replace(before,after)
        if body and body not in parts:parts.append(body)
    if not parts:return '当前检索到的规则不足以准确说明这项政策，请补充想了解的具体规则；通用规则咨询无需先关联订单。'
    joined='\n\n'.join(parts)
    if re.search(r'无条件',query) and re.search(r'符合|适用条件|商品完好',joined):
        joined='无理由退货需要符合适用条件，不是所有商品都能无条件退款。\n\n'+joined
    return joined[:1550]
