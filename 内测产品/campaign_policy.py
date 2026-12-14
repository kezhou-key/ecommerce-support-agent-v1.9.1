"""Campaign scope comes from an explicit task or a verified order, never today's date."""
import re
from datetime import datetime, timedelta

GENERAL = '__general__'
PLATFORM_DOCUMENT = 'platform_rules_2026'
ACTIVITY = re.compile(r'(?:(20\d{2})\s*年?\s*的?\s*)?双\s*(11|12|十一|十二|一一|一二)')


def references(text):
    """Return explicit activities in order; an unspecified year is resolved by the catalog."""
    rows=[]
    for match in ACTIVITY.finditer(str(text or '')):
        number='11' if match.group(2) in ['11','十一','一一'] else '12'
        rows.append(dict(number=number,year=match.group(1),start=match.start(),end=match.end()))
    return rows


def catalog(chunks):
    campaigns={}
    for key, chunk in chunks.items():
        meta=chunk.get('metadata') or {};activity=meta.get('activity_id')
        if not activity:continue
        facts=meta.get('structured_facts') or {}
        if not isinstance(facts,dict):facts={}
        row=campaigns.setdefault(activity,dict(id=activity,label=meta.get('activity_label') or activity,
            document_id=meta.get('document_id'),source_file=meta.get('source_file'),evidence=[]))
        for field in ['campaign_start','campaign_end','campaign_end_exclusive']:
            value=meta.get(field) or facts.get(field)
            if value:row[field]=value
        for field in ['threshold_yuan','discount_yuan']:
            value=facts.get(field) or meta.get(field)
            if value is not None:row[field]=value
        # Legacy structured facts have different names; read the published text as evidence.
        match=re.search(r'每满\s*(\d+)\s*元?\s*减\s*(\d+)\s*元?',chunk.get('text',''))
        if match:row.setdefault('threshold_yuan',int(match.group(1)));row.setdefault('discount_yuan',int(match.group(2)))
        if meta.get('activity_label'):row['label']=meta['activity_label']
        row['evidence'].append(dict(id=evidence_id(chunk,key),text=chunk.get('text',''),metadata=meta))
    for activity,row in campaigns.items():
        match=re.fullmatch(r'double(11|12)_(20\d{2})',activity)
        if match:
            row['number'],row['year']=match.groups()
            row['label']=f'{row["year"]}年双{row["number"]}'
    return campaigns


def explicit(text,campaigns):
    refs=references(text)
    if not refs:return None,None
    # "不是双11，是双12" is a correction, while "双11和双12" is ambiguous.
    if len(refs)>1 and re.search(r'不是|改成|换成|我问的是|说的是',str(text)):
        refs=refs[-1:]
    ids=[]
    for ref in refs:
        matches=[key for key,row in campaigns.items() if row.get('number')==ref['number'] and (not ref['year'] or row.get('year')==ref['year'])]
        if len(matches)!=1:return None,'unsupported_or_ambiguous_year'
        ids.append(matches[0])
    if len(set(ids))!=1:return None,'multiple_campaigns'
    return ids[0],None


def order_campaign(order,campaigns):
    if not order:return None
    # A shopper saying "this is a 双12 order" is not an order-system fact.
    activity,error=explicit(order.get('promotion_label') or '',campaigns)
    return activity if not error else None


def eligible(metadata,activity_id=None,allow_general=False,document_id=None):
    meta=metadata or {};activity=meta.get('activity_id')
    if document_id and meta.get('document_id')!=document_id:return False
    if activity_id==GENERAL:return not activity
    if activity_id is not None:return activity==activity_id or (allow_general and not activity)
    return True


def evidence_id(chunk,key=None):
    meta=chunk.get('metadata') or {}
    value=chunk.get('chunk_id') or chunk.get('parent_chunk_id') or key
    if meta.get('document_id'):
        return 'chunk_'+str(value or (meta['document_id']+'_article_'+str(meta.get('article_number'))))
    return 'rule_'+str(chunk.get('article_number') or meta.get('article_number'))


def period(campaign,now):
    def parse(value):
        if not value:return None
        parsed=datetime.fromisoformat(str(value).replace('Z','+00:00'))
        return parsed.replace(tzinfo=now.tzinfo) if parsed.tzinfo is None else parsed
    start=parse(campaign.get('campaign_start'));end=parse(campaign.get('campaign_end'))
    exclusive=parse(campaign.get('campaign_end_exclusive'))
    if exclusive is None and end:exclusive=end+timedelta(minutes=1)
    status='upcoming' if start and now<start else 'ended' if exclusive and now>=exclusive else 'active' if start and exclusive else 'unknown'
    return dict(status=status,start=start,end=end,end_exclusive=exclusive,now=now)


def period_evidence(campaign,now):
    dates=period(campaign,now)
    return dict(id='campaign_'+campaign['id'],data=dict(activity_id=campaign['id'],activity_label=campaign['label'],
        campaign_start=campaign.get('campaign_start'),campaign_end=campaign.get('campaign_end'),
        campaign_end_exclusive=dates['end_exclusive'].isoformat() if dates['end_exclusive'] else None,
        current_time=now.isoformat(),status=dates['status'],
        current_status_label={'active':'当前活动正在进行','ended':'当前活动已经结束','upcoming':'当前活动尚未开始'}.get(dates['status'],'时间状态待核实'),
        threshold_yuan=campaign.get('threshold_yuan'),discount_yuan=campaign.get('discount_yuan')))


def fallback(campaign,hits,now,query=None):
    if query:
        return focused_fallback(campaign,hits,now,query)
    dates=period(campaign,now);label=campaign['label']
    fmt=lambda value:value.strftime('%Y年%m月%d日%H:%M')
    start,end=dates['start'],dates['end']
    if dates['status']=='ended':intro=f'{label}活动已于{fmt(end)}结束，目前可以查询该活动订单的优惠和售后规则。'
    elif dates['status']=='upcoming':intro=f'{label}活动将于{fmt(start)}开始。'
    elif dates['status']=='active':intro=f'{label}活动正在进行，活动时间为{fmt(start)}至{fmt(end)}。'
    else:intro=f'以下是{label}活动规则。'
    parts=[intro]
    if campaign.get('threshold_yuan') is not None and campaign.get('discount_yuan') is not None:
        parts.append(f'参与该档跨店满减的商品，每满{campaign["threshold_yuan"]}元减{campaign["discount_yuan"]}元；具体参与商品、优惠分摊和实付金额以结算页、订单优惠明细为准。')
    for hit in hits[:2]:
        body=hit.get('text','').split('\n\n',1)[-1].replace('法定七十日','平台七十日')
        body=customer_body(re.sub(r'^#{1,6}[^\n]*\n?', '',body).strip())
        if body and body not in '\n'.join(parts):parts.append(body)
    return '\n\n'.join(parts)[:1550]


def focused_fallback(campaign,hits,now,query):
    """A deterministic recovery answers the question, without inventing coupon rules."""
    query=str(query);dates=period(campaign,now);label=campaign['label']
    fmt=lambda value:value.strftime('%Y年%m月%d日%H:%M')
    def body(hit):
        value=hit.get('text','').split('\n\n',1)[-1]
        return customer_body(re.sub(r'^#{1,6}[^\n]*\n?', '',value).strip().replace('法定七十日','平台七十日'))
    def matching(pattern):
        return [hit for hit in hits if re.search(pattern,str(hit.get('article_title') or (hit.get('metadata') or {}).get('article_title') or '')+' '+hit.get('text',''))]
    def selected_text(rows):
        values=[]
        for row in rows[:2]:
            value=body(row)
            if value and value not in values:values.append(value)
        return '\n'.join(values)
    # "每满300减50，券能一起用吗" is about stacking, not a second request
    # for the already supplied threshold. Return/coupon restoration has its own rule.
    if re.search(r'返券|退券|券.{0,8}(?:退回|返还)|(?:退回|返还).{0,8}券',query):
        answer=selected_text(matching(r'返券|退券|券.{0,8}(?:退回|返还)|(?:退回|返还).{0,8}券'))
        if not answer:answer='现有活动规则不足以确认具体优惠券的返还方式。请补充券种及取消或退货范围，再核实适用规则。'
    elif re.search(r'叠加|一起(?:用|使用)|同时(?:用|使用)|能.{0,6}(?:同用|通用)',query):
        rows=matching(r'优惠叠加|叠加|互斥')
        if rows:
            answer=selected_text(rows)
            if re.search(r'互斥|是否可以|是否可|是否能',answer):answer='不一定能一起用。'+answer
        else:
            answer='现有活动规则不足以确认这张优惠券能否与跨店满减一起使用。请补充优惠券的使用条件，再核实是否支持叠加。'
    elif re.search(r'什么时候|何时|几号|截止|结束|开始|活动时间|有效期|期限',query):
        start,end=dates['start'],dates['end'];asks_end=bool(re.search(r'结束|截止|到期',query));asks_start=bool(re.search(r'开始',query))
        if asks_end and not asks_start and end:
            answer=f'{label}活动'+('已于' if dates['status']=='ended' else '将于')+fmt(end)+'结束。'
        elif asks_start and not asks_end and start:
            answer=f'{label}活动开始时间为{fmt(start)}。'
        elif start and end:answer=f'{label}活动时间为{fmt(start)}至{fmt(end)}。'
        else:answer=selected_text(matching(r'活动时间|生效时间|有效期|使用期限')) or '当前证据没有完整的活动起止时间，请补充需要查询的活动或权益。'
        # Benefit expiration is not assumed to equal the overall event period.
        if re.search(r'券|专场|权益',query):
            benefit=selected_text(matching(r'优惠券|专场|权益'))
            if benefit:answer+='\n'+benefit
    elif re.search(r'满减|满多少|减多少|门槛|每满|优惠金额',query):
        threshold,discount=campaign.get('threshold_yuan'),campaign.get('discount_yuan')
        if threshold is not None and discount is not None:
            answer=f'参与{label}该档跨店满减的商品，每满{threshold}元减{discount}元；计入门槛及实际减免，以结算页和订单优惠明细为准。'
        else:answer=selected_text(matching(r'跨店满减|满减|门槛')) or '当前证据没有明确这档满减的金额与门槛，暂时无法确认。'
    else:
        answer=selected_text(hits)
        if not answer:answer='现有证据不足以说明你关心的活动规则，请补充想了解的具体事项。'
    # The expired status remains explicit for historical queries, but no longer
    # takes over the first paragraph or repeats dates unrelated to the question.
    if dates['status']=='ended' and not re.search(r'(?:已|已经).{0,40}结束',answer):
        answer+=f'\n\n{label}活动已经结束，以上说明该活动的优惠规则。'
    elif dates['status']=='upcoming' and not re.search(r'将于|尚未开始|还未开始',answer):
        answer+=f'\n\n{label}活动尚未开始。'
    elif dates['status']=='active' and not re.search(r'正在进行|活动时间',answer):
        answer+=f'\n\n{label}活动正在进行。'
    return answer[:1550]


def customer_body(body):
    """Turn the published platform's normative clauses into consumer guidance."""
    replacements={
        '不得仅凭优惠名称承诺所有权益可以同时使用。':'是否可叠加，以各项优惠的使用条件及结算页显示为准。',
        '商品处于活动总期间，不代表其自动参加全部促销玩法。':'活动期间也需要商品支持对应优惠，具体请查看商品的活动标识。',
        '返券不当然延长有效期，部分退货不当然返还整张优惠券。':'返券后的有效期、部分退货能否返还整张券，以该券规则和退货范围为准。',
        '应按照下单时的优惠分摊及适用售后规则核算应退金额。':'退款金额会按下单时的优惠分摊和适用售后规则计算。',
        '应在退款明细中说明具体调整，不得任意扣减。':'具体调整会在退款明细中列明，退款金额应有明确依据。',
        '价格保护应核对订单是否支持该服务、适用期间、同款商品条件和可计入的降价类型。':'能否申请价保，要看订单是否支持价保、申请是否在服务期内，以及是否符合该订单的同款商品和降价条件。',
        '已经审核通过的，应提供对应款项状态和返还去向；价保返还可能与普通退货退款路径不同，应按该笔记录说明。':'价保审核通过后，可以在订单记录中查看返还状态和去向；返还路径可能与普通退款不同，请以该笔价保记录为准。',
        '应按照对应规则核对已经返还的差额，避免同一价差重复返还。不同优惠及资金调整应分别列明。':'退款时会核对已返还的差价，同一笔差价不会重复退回；各项优惠和款项调整会分别列明。',
    }
    for original,replacement in replacements.items():body=body.replace(original,replacement)
    return re.sub(r'不统一承诺所有双(?:11|12)商品适用同一天数。','具体可申请天数，请查看对应订单的价保说明。',body)


NUMBER=r'(?:\d+(?:\.\d+)?|[零〇一二两三四五六七八九十百千万]+)'


def amount(value):
    if re.fullmatch(r'\d+(?:\.\d+)?',value):return float(value)
    digits=dict(zip('零〇一二两三四五六七八九',[0,0,1,2,2,3,4,5,6,7,8,9]))
    units={'十':10,'百':100,'千':1000,'万':10000};total=section=number=0
    for char in value:
        if char in digits:number=digits[char]
        elif char in units:
            unit=units[char]
            if unit==10000:total+=(section+number)*unit;section=number=0
            else:section+=(number or 1)*unit;number=0
        else:return None
    return float(total+section+number)


def valid_reduction(reply,campaign):
    threshold=campaign.get('threshold_yuan');discount=campaign.get('discount_yuan')
    if threshold is None or discount is None:return True
    patterns=[
        rf'(?:每(?:满)?|满)\s*({NUMBER})\s*(?:元|块)?\s*(?:可享受|可享|可以|即可|可|即|就|能)?\s*(?:立减|减免|减|优惠)\s*({NUMBER})',
        rf'(?:满减)?门槛\s*(?:为|是|达到)?\s*({NUMBER})\s*(?:元|块)?[^。；;\n]{{0,18}}?(?:每档|每次)?\s*(?:立减|减免|减|优惠)\s*(?:金额)?\s*(?:为|是)?\s*({NUMBER})',
    ]
    for pattern in patterns:
        for match in re.finditer(pattern,reply):
            # Coupon denominations can differ from the campaign's cross-store reduction.
            prefix=re.split(r'[。；;\n，,]',reply[max(0,match.start()-20):match.start()])[-1]
            if '券' in prefix and not re.search(r'跨店|活动满减',prefix.split('券')[-1]):continue
            if amount(match.group(1))!=float(threshold) or amount(match.group(2))!=float(discount):return False
    return True


def consistent(reply,campaign,now,order_context=None):
    refs=references(reply)
    if any(ref['number']!=campaign.get('number') or (ref['year'] and ref['year']!=campaign.get('year')) for ref in refs):return False
    status=period(campaign,now)['status']
    if status=='active' and re.search(r'(?:本次|该|双12|双11|活动).{0,12}(?:已结束|已经结束|尚未开始|还未开始)',reply):return False
    if status=='ended' and re.search(r'(?:正在进行|当前可参与|现在可以参加)',reply):return False
    if status=='ended' and not re.search(r'(?:已|已经|早已)(?:(?:于|在)[^。！？\n]{0,40})?结束|已经?截止|结束了',reply):return False
    if re.search(r'不得仅凭优惠名称|不统一承诺所有|应在退款明细中说明|不得任意扣减|应提供对应款项状态',reply):return False
    if not valid_reduction(reply,campaign):return False
    if order_context and order_context.get('activity_id')!=campaign['id']:
        if re.search(r'(?:这笔订单|该订单|本订单|当前订单|你的订单|您的订单|这单|本单).{0,35}(?:每满|满\s*'+NUMBER+r'|享受|适用|参与|参加|可减|已减|立减)',reply):return False
    return True
