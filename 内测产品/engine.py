import copy,inspect,json,re,secrets,time
from datetime import datetime,timedelta
from seed import CLOCK,TZ,SCENARIOS,STATUS_LABEL,stamp,money
from store import identifier
from services import LABELS,LLM
from quality_policy import quality_context,customer_quality_reply
import dialogue_state as dialogue
import campaign_policy as campaigns
import query_scope as consultation
from general_policy_reply import general_reply,select_general_hits

SENSITIVE=[('银行卡号',r'(?<!\d)\d{16,19}(?!\d)'),('支付密码',r'(?:密码[^\d]{0,8}\d{6}(?!\d)|(?<!\d)\d{6}[^\d]{0,8}密码)'),
    ('身份证号',r'(?<!\d)\d{17}[\dXx](?!\d)'),('安全码',r'(?i)(?:cvv|安全码)[^\d]{0,8}\d{3,4}(?!\d)')]
ALIASES=['耳机','羽绒服','咖啡壶','充电宝','窗帘','运动鞋','水壶','床品','笔记本','保鲜盒','咖啡','护眼灯']
SHORTCUT=re.compile(r'谢谢[你您]?|辛苦了|好的|好|嗯|你好|在吗|再见|拜拜')
HUMAN_REFUSAL=re.compile(r'(?:不用|不想|不要|不需要|无需|先别|暂时别|暂别|暂不|先不|别(?!的|人))[^，,。；;！？!?\n]{0,8}(?:人工|真人|主管|专员)')

class Engine:
    def __init__(self,store,services):
        self.store=store;self.services=services;self.fast_llm=LLM(store,'fast');self.answer_llm=LLM(store,'answer')
    def llm_status(self):return dict(fast=self.fast_llm.status(),answer=self.answer_llm.status())
    def fast_context(self,state,candidates=None):
        return dict(current_intent=state.get('current_intent'),slots=state.get('slots',{}),awaiting_order=state.get('awaiting_order',False),
            active_task=copy.deepcopy(state.get('active_task')),pending_intents=copy.deepcopy(state.get('pending_intents',[])[:6]),
            memory_summary=(state.get('memory') or {}).get('summary'),
            bert_prediction={key:(state.get('prediction') or {}).get(key) for key in ['intent','confidence','top3']},
            recent_key_orders=(state.get('memory') or {}).get('key_orders',[]),
            candidate_orders=[{key:o[key] for key in ['id','product_name','sku','created_at','status_label']} for o in (candidates or [])[:6]])
    def trace(self,state,node,title,start=None,**detail):
        if (detail.get('prediction') or {}).get('mode')=='demo':
            title=title.replace('BERT','演示规则')
            detail.pop('threshold',None)
        entry=dict(node=node,title=title,**detail)
        call=detail.get('llm_call') or {}
        prediction=detail.get('prediction') or {}
        if start is not None:
            entry['latency_ms']=round((time.perf_counter()-start)*1000,3)
            entry['latency_scope']='node_processing_including_subcalls'
        elif 'latency_ms' not in entry and call.get('actual_called'):
            entry['latency_ms']=call.get('call_and_validation_ms',call.get('latency_ms',0))
            entry['latency_scope']='api_call_and_client_validation'
        elif 'latency_ms' not in entry and isinstance(prediction.get('latency_ms'),(int,float)):
            entry['latency_ms']=prediction['latency_ms'];entry['latency_scope']='rule_matching' if prediction.get('mode')=='demo' else 'bert_inference'
        if isinstance(entry.get('latency_ms'),(int,float)):
            entry['timing_kind']='measured'
            entry.setdefault('latency_scope','knowledge_retrieval' if node=='N3a' else 'node_processing')
        else:
            entry['latency_ms']=None;entry['timing_kind']='diagnostic_event'
        state['node_trace'].append(entry)
    def finish(self,uid,session,text,reply,intent,started,**extra):
        state=session['state'];state['current_intent']=intent
        task=state.get('active_task')
        if task and task.get('intent')==intent:
            task['order_id']=None if task.get('query_scope')=='general_policy' else state['slots'].get('order_id')
            if state.get('awaiting_order'):task['phase']='awaiting_order'
            elif state.get('pending_action'):task['phase']='awaiting_confirmation'
            elif task.get('phase') not in ['cancelled','transferred']:task['phase']='answered'
        state['history']=(state['history']+[dict(role='user',content=text),dict(role='assistant',content=reply)])[-12:]
        state.setdefault('intent_counts',{})[intent]=state.get('intent_counts',{}).get(intent,0)+1
        if state['slots'].get('order_id'):
            oid=state['slots']['order_id'];state['important_orders']=[oid]+[x for x in state['important_orders'] if x!=oid]
        self.store.message(uid,session['id'],'user',text)
        message=self.store.message(uid,session['id'],'assistant',reply,intent=intent,intent_name=LABELS[intent],
            trace=copy.deepcopy(state['node_trace']),latency_ms=round((time.perf_counter()-started)*1000,1),
            prediction=state.get('prediction'),emotion=state['emotion'],response_source=extra.pop('response_source','evidence_template'),**extra)
        self.store.update_session(uid,session)
        if state.get('transfer_requested'):
            self.store.end_session(uid,session['id'],'transferred')
        return dict(message=message,session=self.store.session(uid,session['id']))
    def non_human_intent(self,intent,text,state,quality,source):
        if not HUMAN_REFUSAL.search(text):return intent
        current=(state.get('active_task') or {}).get('intent')
        replacement=('return_consult' if quality.get('kind') in ['reported','conditional'] else
            dialogue.topic_hint(text) or (current if intent=='transfer_human' and current in dialogue.BUSINESS else
                'chitchat' if intent=='transfer_human' else intent))
        if replacement==intent:return intent
        self.trace(state,'HandoffGuard','尊重本轮暂不转人工',source=source,proposed_intent=intent,effective_intent=replacement)
        return replacement
    def clarify_policy(self,uid,session,text,started,reason,general_only=True):
        state=session['state']
        if general_only:state['awaiting_order']=False;state['followup_rounds']=0
        self.trace(state,'PolicyScope','澄清规则主题，不创建人工交接单' if general_only else '核查当前真实诉求，不按模型标签直接转人工',reason=reason,requires_order=False if general_only else None)
        reply=('可以直接了解平台规则，无需先关联订单。你想了解退换货条件、退款到账规则，还是活动优惠规则？' if general_only else
            '我先确认你希望处理的问题：你是想了解平台规则，还是查询某笔订单的物流、退款或售后？')
        return self.finish(uid,session,text,reply,'chitchat',started,needs_clarification=True,
            suggestions=['退货需要什么条件','退款一般多久到账','查询物流'])
    def classify_scope(self,state,task,text,intent,fast_result,explicit_order=None):
        scope,source=consultation.resolve(text,intent,task,(fast_result or {}).get('query_scope','unspecified'),
            quality_context(text),explicit_order)
        prior=task.get('query_scope')
        if scope=='general_policy':
            if prior!=scope:dialogue.invalidate(state,'consultation_scope_changed')
            state['awaiting_order']=False;state['followup_rounds']=0;state['candidate_order_ids']=[]
            task['order_id']=None;task['quality_context']={'kind':'none'};task['quality_summary']=''
        task['query_scope']=scope;task['requires_order']=scope!='general_policy';task['scope_source']=source
        self.trace(state,'PolicyScope','识别咨询范围',query_scope=scope,requires_order=task['requires_order'],source=source,
            original_query=task.get('original_query'),normalized_query=dialogue.task_query(task))
        return scope
    def continue_without_handoff(self,uid,session,text,reason,started):
        state=session['state'];quality=quality_context(text)
        intent=self.non_human_intent('transfer_human',text,state,quality,'automatic_transfer_guard')
        task=state.get('active_task')
        if intent in dialogue.BUSINESS:
            if not task or task.get('intent')!=intent:
                task=dialogue.start_task(state,intent,text,quality,state['slots'].get('order_id'),'automatic_handoff_declined')
            else:dialogue.update_quality(task,quality,text)
        state['handoff_offer']=None;state['transfer_requested']=False
        reported=(quality.get('kind')=='reported' or (task or {}).get('quality_context',{}).get('kind')=='reported')
        reply='已记录你反馈商品存在质量问题，暂不转人工，我先继续协助你。' if reported else '好的，暂不转人工，我先继续协助你。'
        if intent in ['return_consult','refund_progress','logistics'] and not state['slots'].get('order_id'):
            state['awaiting_order']=True
            if task:task['phase']='awaiting_order'
            reply+='请提供订单号，或关联你要查询的订单，方便继续核实。'
        else:
            reply+='目前的信息还不足以完成核实，请补充你希望查询或处理的具体问题。'
        self.trace(state,'HandoffGuard','已阻止自动创建人工交接单',blocked_reason=reason,customer_refused=True)
        return self.finish(uid,session,text,reply,intent,started,needs_clarification=True,handoff_blocked=True)
    def transfer(self,uid,session,text,reason,started,review_context=None,*,confirmed=False):
        transfer_started=time.perf_counter()
        if not confirmed and HUMAN_REFUSAL.search(text):
            return self.continue_without_handoff(uid,session,text,reason,started)
        state=session['state'];state['awaiting_order']=False;state['pending_intents']=[];state['pending_action']=None
        if state.get('active_task'):state['active_task']['phase']='transferred'
        state['handoff_offer']=None
        ticket=self.store.ticket(uid,state['slots'].get('order_id'),'handoff',dict(reason=reason,emotion=state['emotion'],
            summary=' / '.join(x['content'][:60] for x in state['history'][-4:])+(' / '+text[:120]),status_note='模拟人工队列，尚未接入真实坐席',review_context=review_context))
        state['transfer_requested']=True
        self.trace(state,'N5','转人工交接',reason=reason,ticket_id=ticket['id'],actual_status='模拟队列待接入',
            summary=ticket['summary'],emotion=state['emotion'],slots=state['slots'],start=transfer_started)
        reply='我理解你的诉求，已为这次问题创建模拟人工交接单。你的订单和沟通记录会一并保留，无需从头说明。\n当前状态：等待模拟人工接入。'
        if review_context:reply='已为这笔订单创建人工售后审核交接单，当前等待模拟人工接入。人工将核实商品质量或与约定不符的问题及相关凭证；审核通过且符合退款条件后，可按售后流程办理退款。\n本次仅提交人工审核请求，未据此执行退款。'
        return self.finish(uid,session,text,reply,
            'transfer_human',started,handoff=ticket,response_source='handoff')
    def quality_offer(self,session,order,reported,text):
        state=session['state']
        if HUMAN_REFUSAL.search(text):
            state['handoff_offer']=None;return None
        previous=state.get('handoff_offer') or {}
        offer=dict(id=previous['id'] if previous.get('order_id')==order['id'] else identifier('HO'),kind='quality_review',
            title='质量问题可申请人工售后审核',description='由人工核实商品问题及相关凭证；审核通过且符合退款条件后，按售后流程办理退款。',
            button_label='转人工申请',order_id=order['id'],product_name=order['product_name'],quality_reported=reported,
            issue_summary=((state.get('active_task') or {}).get('quality_summary') or text)[:500] if reported else '')
        offer['task_id']=(state.get('active_task') or {}).get('id')
        state['handoff_offer']=offer;return offer
    def request_handoff(self,user,sid,offer_id,issue_description=''):
        uid=user['id'];session=self.store.session(uid,sid);state=dialogue.ensure(session['state'])
        completed=state.get('completed_handoff') or {}
        if completed.get('offer_id')==offer_id:
            message=next((m for m in self.store.messages(uid,sid) if m['id']==completed['message_id']),None)
            if message:return dict(message=message,session=session,replayed=True)
        if session['status']!='ongoing':raise ValueError('会话已结束，请新建会话后申请')
        offer=state.get('handoff_offer') or {}
        if not isinstance(offer_id,str) or not offer_id or offer.get('id')!=offer_id or offer.get('kind')!='quality_review':raise ValueError('人工申请入口已失效，请重新确认当前订单')
        order=self.store.order(uid,offer['order_id'])
        if offer.get('task_id')!=(state.get('active_task') or {}).get('id'):raise ValueError('人工申请入口已失效，请重新确认当前诉求')
        if state.get('slots',{}).get('order_id')!=order['id']:raise ValueError('当前订单已变更，请重新确认后申请')
        if not isinstance(issue_description,str) or len(issue_description)>500:raise ValueError('请填写500字以内的商品问题说明')
        issue=issue_description.strip() or (offer.get('issue_summary','') if offer.get('quality_reported') else '')
        if len(issue)<2:raise ValueError('请先说明需要人工核实的商品问题')
        if any(re.search(pattern,issue) for _,pattern in SENSITIVE):raise ValueError('问题说明包含敏感信息，请删除后再提交')
        latest_quality=quality_context(issue)['kind']
        reported=latest_quality=='reported' if latest_quality!='none' else bool(offer.get('quality_reported'))
        context=dict(kind='quality_review',order_id=order['id'],product_name=order['product_name'],
            customer_reported_quality_issue=reported,
            issue_description=issue,review_status='待人工核实',refund_status='未审核、未退款')
        state['node_trace']=[];state['prediction']=None;self.trace(state,'N2','人工审核申请校验',passed=True,order_id=order['id'],offer_id=offer_id)
        result=self.transfer(uid,session,'申请转人工售后审核：'+issue,'客户确认申请人工售后审核',time.perf_counter(),context,confirmed=True)
        latest=result['session'];latest['state']['completed_handoff']=dict(offer_id=offer_id,message_id=result['message']['id'])
        latest['state']['handoff_offer']=None;self.store.update_session(uid,latest,False)
        result['session']=self.store.session(uid,sid);return result
    def single_order_confirmation(self,intent,business_text):
        action=dialogue.action_kind(business_text)
        progress=bool(re.search(r'进度|到账|审核|退款状态|退款记录|处理状态|处理情况|处理到|到哪(?:一步)?|多久|几天|什么时候',business_text))
        consultation=bool(re.search(r'条件|规则|流程|怎么|如何|能否|是否|能不能|可以.{0,4}吗',business_text))
        if action=='cancel':question='您是要取消这笔订单吗？'
        elif action=='address':question='您是要修改这笔订单的收货地址吗？'
        elif action=='return' and re.search(r'退款|退钱',business_text) and not progress and not consultation:
            question='您是要对这笔订单进行退款申请吗？'
        elif intent=='refund_progress':question='您是要查询这笔订单的退款进度吗？'
        elif intent=='logistics':question='您是要查询这笔订单的物流情况吗？'
        elif action=='return' and not consultation:question='您是要对这笔订单进行退货申请吗？'
        elif intent=='return_consult':question='您是要了解这笔订单的退货条件吗？'
        else:question='您是要咨询这笔订单吗？'
        return question+'请点击下方订单确认。'
    def resolve_order(self,uid,text,state,explicit=None):
        ids=re.findall(r'DD\d{8,18}',text.upper())
        if explicit or ids:return self.store.order(uid,ids[-1] if ids else explicit),[],'explicit'
        owned=self.store.orders(uid)
        tail=re.search(r'(?:尾号|后四位|末四位)[^\d]*(\d{4})',text)
        if tail:
            found=[o for o in owned if o['id'].endswith(tail.group(1))]
            if len(found)==1:return found[0],[],'order_suffix'
            return None,found,'suffix_candidates'
        prior=state.get('candidate_order_ids',[])
        if prior:
            ordinal=re.search(r'第([一二三四五六七八九十]+|\d+)(?:个|笔|单)?|最后(?:一个|一笔|一单|那笔)?',text)
            if ordinal:
                raw=ordinal.group(1)
                value=int(raw) if raw and raw.isdigit() else {'一':1,'二':2,'三':3,'四':4,'五':5,'六':6,'七':7,'八':8,'九':9,'十':10}.get(raw)
                if ordinal.group().startswith('最后'):return self.store.order(uid,prior[-1]),[],'candidate_ordinal'
                if value is not None and 1<=value<=len(prior):return self.store.order(uid,prior[value-1]),[],'candidate_ordinal'
                return None,[self.store.order(uid,oid) for oid in prior],'candidate_ordinal_out_of_range'
        if re.search(r'上次|上一笔|之前那个',text) and state.get('memory',{}):
            for oid in state['memory'].get('key_orders',[]):
                try:return self.store.order(uid,oid),[],'long_term_memory'
                except LookupError:pass
        owned=self.store.orders(uid)
        # Match the current customer's catalog, including natural short names.
        # Prefer a specific product phrase over a shorter category substring.
        scores={o['id']:max([len(term) for term in [o['product_name']]+o.get('product_aliases',[])+[a for a in ALIASES if a in o['product_name']] if term and term in text] or [0]) for o in owned}
        best=max(scores.values(),default=0)
        if best:
            found=[order for order in owned if scores[order['id']]==best]
            if state['slots'].get('order_id'):
                selected=[o for o in found if o['id']==state['slots']['order_id']]
                if selected:return selected[0],[],'session_slot'
            if len(found)==1:return found[0],[],'product_name'
            return None,found[:6],'product_candidates'
        if state['slots'].get('order_id'):return self.store.order(uid,state['slots']['order_id']),[],'session_slot'
        return None,[],'missing'
    def bind_order(self,user,sid,order_id):
        uid=user['id'];session=self.store.session(uid,sid);state=dialogue.ensure(session['state'])
        if session['status']!='ongoing':raise ValueError('请先新建会话')
        order=self.store.order(uid,order_id);old=state['slots'].get('order_id');task=state.get('active_task')
        if old!=order['id'] or (task or {}).get('order_id') not in [None,order['id']]:
            waiting=bool(task and (state.get('awaiting_order') or task.get('phase') in ['collecting','awaiting_order']))
            dialogue.invalidate(state,'order_binding_changed')
            if task and not waiting:
                task=dialogue.start_task(state,task['intent'],dialogue.DEFAULT_QUERY.get(task['intent'],'查询这笔订单'),order_id=order['id'],reason='new_order_bound')
            elif task:task['order_id']=order['id']
        state['slots']=dict(order_id=order['id'],product_name=order['product_name'])
        self.store.update_session(uid,session)
        return dict(session=self.store.session(uid,sid),order=order)
    def prepare_action(self,user,sid,order_id,kind):
        uid=user['id'];session=self.store.session(uid,sid);state=dialogue.ensure(session['state'])
        if session['status']!='ongoing':raise ValueError('请新建会话')
        if kind not in ['return','cancel','address']:raise ValueError('不支持的业务操作')
        order=self.store.order(uid,order_id)
        query={'return':'我要申请退货','cancel':'我要取消这笔订单','address':'我要修改收货地址'}[kind]
        task=dialogue.start_task(state,'return_consult',query,order_id=order['id'],reason='explicit_action_request')
        state['slots']=dict(order_id=order['id'],product_name=order['product_name']);task['action']=kind
        proposal=self.proposal(session,order,kind);self.store.update_session(uid,session)
        return dict(proposal=proposal,session=self.store.session(uid,sid))
    def policy_evidence(self,numbers):
        chunks=[]
        legacy=not any((row.get('metadata') or {}).get('document_id') for row in self.services.assets.chunks.values())
        for key,row in self.services.assets.chunks.items():
            meta=row['metadata']
            # Article numbers are local to a document, not global identifiers.
            if (meta.get('document_id')==campaigns.PLATFORM_DOCUMENT or (legacy and not meta.get('document_id'))) and meta['article_number'] in numbers:
                chunks.append(dict(id=campaigns.evidence_id(row,key),text=row['text'],metadata=meta))
        return chunks
    def retrieve_rules(self,query,intent,state,threshold,activity_id,allow_general):
        # Preserve compatibility with offline test adapters; the production service always supports scope.
        params=inspect.signature(self.services.rag).parameters
        if 'activity_id' in params or any(p.kind==inspect.Parameter.VAR_KEYWORD for p in params.values()):
            return self.services.rag(query,intent,state,threshold,activity_id=activity_id,allow_general=allow_general)
        return self.services.rag(query,intent,state,threshold)
    def campaign_clarification(self,uid,session,text,intent,started,catalog,reason):
        state=session['state'];state['rag_cache']={};state['awaiting_campaign']=True
        if state.get('active_task'):
            state['active_task']['campaign_id']=None;state['active_task']['campaign_source']=None
        labels=[row['label'] for row in catalog.values()]
        reply=('当前知识库没有你所说年份的活动规则。' if reason=='unsupported_or_ambiguous_year' else '')+'请确认你要咨询哪场活动：'+'、'.join(labels)+'？'
        self.trace(state,'Campaign','确认活动范围',reason=reason,available_campaigns=list(catalog),downstream_skipped=True)
        return self.finish(uid,session,text,reply,intent,started,needs_clarification=True,suggestions=labels)
    def proposal(self,session,order,kind):
        if kind in ['cancel','address'] and order['status']!='awaiting_shipment':raise ValueError('只有未发货订单可在这里'+('取消' if kind=='cancel' else '改址')+'；已发货需人工确认拦截或改投结果')
        if kind=='return':
            if order.get('after_sale'):raise ValueError('该订单已有售后单，请先查看现有处理进展')
            if not order['signed_at']:raise ValueError('该订单尚未签收，请先确认履约状态')
            if order['custom_made']:raise ValueError('定作商品不适用本平台无理由退货；有质量问题可由人工核实质量售后')
            elapsed=(CLOCK.date()-datetime.fromisoformat(order['signed_at']).date()).days
            if elapsed>70:raise ValueError('已超过七十日无理由申请期限；如有质量问题可由人工核实')
        state=dialogue.ensure(session['state']);task=state.get('active_task')
        if not task:
            task=dialogue.start_task(state,'return_consult',{'return':'我要申请退货','cancel':'取消这笔订单','address':'修改收货地址'}[kind],order_id=order['id'],reason='explicit_action_request')
        if task.get('order_id') not in [None,order['id']]:raise ValueError('订单已变更，请重新申请当前订单的操作')
        state['slots']=dict(order_id=order['id'],product_name=order['product_name']);task['order_id']=order['id'];task['action']=kind;task['phase']='awaiting_confirmation'
        action=dict(id=identifier('AC'),kind=kind,order_id=order['id'],product_name=order['product_name'],task_id=task['id'],
            title={'return':'确认申请退货','cancel':'确认取消订单','address':'确认修改地址'}[kind],
            description={'return':'仅创建模拟退货工单，不直接退款；商品完好与责任由售后核实。','cancel':'取消未发货模拟订单；已付款的退款仍待审核，不会直接改成到账。',
                'address':'仅修改这笔未发货订单的收货地址，不影响其他订单。'}[kind])
        session['state']['pending_action']=action;return action
    def chat(self,user,sid,text,order_id=None):
        started=time.perf_counter();uid=user['id'];session=self.store.session(uid,sid);state=dialogue.ensure(session['state'])
        if session['status']!='ongoing':raise ValueError('这段会话已结束，请新建会话继续测试')
        if not isinstance(text,str) or not text.strip() or len(text)>3000:raise ValueError('请输入1至3000字的问题')
        text=text.strip();state['node_trace']=[];state['prediction']=None;state['emotion']='中性'
        for label,pattern in SENSITIVE:
            if re.search(pattern,text):
                self.trace(state,'N0','敏感信息拦截',passed=False,detected_type=label,downstream_skipped=True,start=started)
                return self.finish(uid,session,'[敏感信息已拦截，原文未记录]','涉及敏感信息，请通过官方 APP 操作。本条消息已拦截，不会交给模型处理。','chitchat',started,blocked=True,response_source='safety')
        self.trace(state,'N0','身份与输入检查',passed=True,user=user['name'],scope='仅当前客户订单',start=started)
        if self.services.state!='ready':raise RuntimeError('模型正在加载，请稍后再发送')
        state['timeout_stage']=0;settings=self.store.get_settings()
        quality=quality_context(text)
        # A current merchant-directed complaint always interrupts slot follow-ups.
        complaint=self.services.complaint_match(text)
        denied=bool(re.search(r'转述|别人说|朋友说|只是引用|不是.*投诉|并非.*投诉|已经解决|已处理好',text))
        explicit_human=bool(re.search(r'(?:我要|我想|帮我|请|需要|给我|转到|换成).{0,8}(?:真人|人工|主管)|^(?:转人工|人工客服)[。！!？?]?$',text))
        another_handler=re.search(r'(?:请|帮我|我要|我想).{0,6}(?:换|找)(?:个|一位|一个|位)?(?:别人|其他人|人)(?:来)?(?:处理|接待|跟进|解决|聊|谈)',text)
        if another_handler and not re.search(r'不要|不用|不想|先别|暂时别|别(?!人|的)',text[:another_handler.end()]):explicit_human=True
        if quality['kind']=='conditional' or re.search(r'(?:需要|是否|是不是|能否|可以|怎么|如何).{0,8}(?:人工|真人).{0,8}(?:审核|申请|核实|处理).{0,5}(?:吗|呢|[?？])',text):
            explicit_human=False
        human_refused=bool(HUMAN_REFUSAL.search(text))
        if explicit_human and not human_refused and not denied:
            state['prediction']=self.services.predict(text)
            self.trace(state,'N1','明确人工诉求优先',prediction=state['prediction'],override='transfer_human')
            return self.transfer(uid,session,text,'客户明确要求人工承接',started)
        if not denied and re.search(r'(?:你们|你家|店家|售后|客服).{0,22}(?:垃圾|烂成|推卸|糊弄|甩锅|踢皮球|耍我)|(?:东西|货|服务).{0,12}(?:太烂|烂成|一塌糊涂)',text):
            complaint=complaint or dict(reason='对当前商品或服务表达强烈指责',rule_id='lab_directed_complaint')
        if complaint:
            state['emotion']='愤怒';prediction=self.services.predict(text);state['prediction']=prediction
            self.trace(state,'N1','BERT与投诉优先路由',prediction=prediction,override='transfer_human',emotion_source='规则',reason=complaint['reason'])
            return self.transfer(uid,session,text,complaint['reason'],started)
        if re.search(r'着急|好急|赶时间|急着|多久了',text):state['emotion']='焦急'
        order_context_started=time.perf_counter()
        try:quality_order,_,_=self.resolve_order(uid,text,state,order_id)
        except LookupError:quality_order=None
        self.trace(state,'N0-Order','订单上下文预核验',start=order_context_started,order_found=bool(quality_order))
        quality_flow=bool((quality_order and quality_order.get('custom_made') and quality['kind'] in ['reported','conditional']) or
                          (quality['kind']=='conditional' and re.search(r'人工|退|售后|审核|核实',text)) or
                          (human_refused and quality['kind'] in ['reported','conditional']))
        campaign_catalog=campaigns.catalog(self.services.assets.chunks)
        # The active task survives slot-only replies. A new explicit request is
        # interpreted before reusing old intent or order state.
        queued=None;fast_result=None;slot_text=text
        task=state.get('active_task');cancelled=bool(dialogue.CANCEL.search(text))
        if cancelled:
            dialogue.invalidate(state,'customer_cancelled_task')
            if task:task['phase']='cancelled'
            state['awaiting_order']=False;state['followup_rounds']=0
            remainder=dialogue.CANCEL.sub('',text).strip(' ，,。！!')
            if not dialogue.topic_hint(remainder):
                intent=(task or {}).get('intent') or state.get('current_intent') or 'chitchat'
                self.trace(state,'Task','取消当前任务',task_id=(task or {}).get('id'))
                return self.finish(uid,session,text,'好的，已停止本次申请或查询，尚未确认的操作已失效。需要处理其他问题可以继续告诉我。',intent,started)
        if task and dialogue.is_ack(text):
            intent=task['intent']
            if not state.get('awaiting_order'):
                reply='好的。'
                if state.get('pending_action'):reply+='当前申请尚未提交，请核对确认信息；如果不需要，可以告诉我取消申请。'
                elif state['pending_intents']:reply+='当前问题已答复；回复“继续”可处理下一项。'
                else:reply+='还有其他问题可以继续告诉我。'
                self.trace(state,'Task','保留当前任务的简短确认',task_id=task['id'],pending_count=len(state['pending_intents']))
                return self.finish(uid,session,text,reply,intent,started)
        if task and dialogue.is_continue(text) and state.get('pending_action'):
            self.trace(state,'Task','等待当前操作确认',task_id=task['id'])
            return self.finish(uid,session,text,'当前退货或订单操作尚未确认。请先确认提交，或告诉我取消申请，再继续下一项。',task['intent'],started)
        can_resume=bool(state['pending_intents'] and dialogue.is_continue(text) and dialogue.ready_for_next(state))
        selector=dialogue.slot_reply(text)
        correction=bool(re.search(r'不是|不对|错了|换成',text) and (order_id or re.search(r'DD\d{8,18}|尾号|后四位|末四位',text,re.I)))
        if can_resume:
            queued=state['pending_intents'].pop(0);text_for_intent=queued['query'];intent=queued['intent'];slot_text=text_for_intent
            state['slots']=copy.deepcopy(queued.get('slots',{}))
            task=dialogue.start_task(state,intent,text_for_intent,quality_context(text_for_intent),state['slots'].get('order_id'),'pending_task_resumed')
            self.trace(state,'N1','恢复pending队列',source='pending_queue',intent=intent,original_query=text_for_intent,task_id=task['id'])
        elif task and task.get('intent') in dialogue.BUSINESS and not cancelled and (selector or correction):
            intent=task['intent'];text_for_intent=dialogue.task_query(task)
            self.trace(state,'N1','追问轮直接补槽',source='slot_followup',intent=intent,bert_skipped=True,task_id=task['id'],restored_query=text_for_intent)
        else:
            clauses=[c.strip(' ，,。') for c in re.split(r'顺便|另外|同时|还有',text) if c.strip(' ，,。')]
            text_for_intent=clauses[0] if len(clauses)>1 else text
            slot_text=text_for_intent
            prediction=self.services.predict(text_for_intent);state['prediction']=prediction;intent=prediction['routing']['intent']
            self.trace(state,'N1','BERT意图识别',prediction=prediction,threshold=settings['intent_threshold'])
            hint=dialogue.topic_hint(text_for_intent)
            # Double12 is a newly published activity, not a new classifier label.
            activity_hint=bool(campaign_catalog and (campaigns.references(slot_text) or
                ((task or {}).get('intent')=='promo_1111' and re.search(r'叠加|满减|优惠|门槛|活动|规则|何时|什么时候|几号',slot_text)))) and hint not in ['return_consult','refund_progress','logistics']
            if activity_hint:
                intent='promo_1111'
                self.trace(state,'Campaign','活动咨询范围提示',source='explicit_activity_or_task_continuation')
            if (state.get('awaiting_order') or cancelled) and hint and hint!=state.get('current_intent'):
                intent=hint
                self.trace(state,'Task','补槽期间明确切换话题',source='explicit_topic',new_intent=intent)
            if quality_flow:
                intent='return_consult'
                self.trace(state,'N1','质量售后咨询上下文',source='quality_review_policy',quality_context=quality['kind'],order_id=quality_order['id'] if quality_order else None)
            intent=self.non_human_intent(intent,text,state,quality,'demo_rules' if prediction.get('mode')=='demo' else 'bert_route')
            if len(clauses)>1:
                queue=[]
                for clause in clauses[1:]:
                    sub=self.services.predict(clause);sub_intent=sub['routing']['intent']
                    self.trace(state,'N1','多意图子句BERT识别',prediction=sub,source='pending_clause')
                    if campaigns.references(clause):sub_intent=dialogue.topic_hint(clause) or sub_intent
                    queue.append(dict(query=clause,intent=sub_intent))
                state['pending_intents']=(state['pending_intents']+queue)[:12]
                self.trace(state,'N1','多意图分句排队',pending=queue)
            policy_hint=consultation.policy_intent(slot_text,task)
            rule_request=consultation.is_rule_request(slot_text) or bool(policy_hint)
            review_transfer=intent=='transfer_human'
            low_confidence=prediction['confidence'] is not None and prediction['confidence']<float(settings['intent_threshold'])
            if review_transfer or low_confidence or (intent=='chitchat' and not SHORTCUT.fullmatch(text_for_intent)):
                resolved,error=self.fast_llm.contextual_intent(text_for_intent,state['history'],self.fast_context(state))
                if resolved:
                    fast_result=resolved;state['emotion']=resolved['emotion']
                    if consultation.is_rule_followup(slot_text) and not policy_hint and not consultation.policy_intent(slot_text):
                        return self.clarify_policy(uid,session,text,started,'通用规则咨询尚未明确主题')
                    intent=resolved['intent']
                    if policy_hint and quality_context(slot_text).get('kind')!='reported':intent=policy_hint
                    elif intent=='transfer_human' and rule_request:
                        return self.clarify_policy(uid,session,text,started,'模型人工标签与规则咨询冲突')
                    proposed_rewrite=str(resolved.get('rewritten_query') or '')[:1000]
                    expected_campaign=campaigns.explicit(slot_text,campaign_catalog)[0] or (task or {}).get('campaign_id')
                    rewritten_campaign,rewrite_error=campaigns.explicit(proposed_rewrite,campaign_catalog)
                    wrong_campaign=bool(campaign_catalog and campaigns.references(proposed_rewrite) and
                        (rewrite_error or (expected_campaign and rewritten_campaign!=expected_campaign)))
                    refused_model_handoff=human_refused and resolved['intent']=='transfer_human'
                    if proposed_rewrite and not dialogue.slot_reply(proposed_rewrite) and not wrong_campaign and not refused_model_handoff:text_for_intent=proposed_rewrite
                    elif wrong_campaign:self.trace(state,'Campaign','拒绝改变活动范围的模型改写',expected_activity=expected_campaign,rewritten_query=proposed_rewrite)
                    if policy_hint:text_for_intent=consultation.recover_query(slot_text,task,text_for_intent)
                    if quality_flow:intent='return_consult'
                    elif activity_hint:intent='promo_1111'
                    intent=self.non_human_intent(intent,text,state,quality,'fast_n1_route')
                    self.trace(state,'N1-LLM','快速LLM上下文澄清',result=resolved,trigger='unverified_transfer' if review_transfer else 'low_confidence' if low_confidence else 'chitchat_context',llm_role='fast',llm_call=copy.deepcopy(self.fast_llm.last_call))
                    if intent=='transfer_human':return self.transfer(uid,session,text,'快速LLM识别为当前人工诉求',started)
                else:
                    if policy_hint and quality_context(slot_text).get('kind')!='reported':
                        intent=policy_hint;text_for_intent=consultation.recover_query(slot_text,task)
                        self.trace(state,'N1-LLM','规则咨询上下文辅助降级',reason=error,llm_role='fast',llm_call=copy.deepcopy(self.fast_llm.last_call),source='verified_general_policy_question')
                    elif (review_transfer or rule_request) and not quality_flow and not (human_refused and dialogue.topic_hint(slot_text) in dialogue.BUSINESS):
                        self.trace(state,'N1-LLM','人工标签核查未完成',reason=error,llm_role='fast',llm_call=copy.deepcopy(self.fast_llm.last_call))
                        return self.clarify_policy(uid,session,text,started,'人工标签无当前明确人工或投诉依据',general_only=rule_request)
                    elif quality_flow:
                        intent='return_consult'
                        self.trace(state,'N1-LLM','质量售后上下文辅助降级',reason=error,llm_role='fast',llm_call=copy.deepcopy(self.fast_llm.last_call),source='verified_order_quality_policy')
                    elif activity_hint:
                        intent='promo_1111';text_for_intent=slot_text
                        self.trace(state,'N1-LLM','活动范围辅助降级',reason=error,llm_role='fast',llm_call=copy.deepcopy(self.fast_llm.last_call))
                    elif human_refused and dialogue.topic_hint(slot_text) in dialogue.BUSINESS:
                        intent=self.non_human_intent(intent,slot_text,state,quality,'fast_n1_unavailable');text_for_intent=slot_text
                        self.trace(state,'N1-LLM','拒绝人工时保留明确业务诉求',reason=error,llm_role='fast',llm_call=copy.deepcopy(self.fast_llm.last_call))
                    elif not low_confidence and intent=='chitchat':
                        self.trace(state,'N1-LLM','闲聊上下文辅助降级',reason=error,llm_role='fast',llm_call=copy.deepcopy(self.fast_llm.last_call))
                    elif SHORTCUT.fullmatch(text):intent='chitchat'
                    else:
                        state['followup_rounds']+=1
                        self.trace(state,'N1-LLM','低置信度澄清',llm_available=False,reason=error,followup_rounds=state['followup_rounds'],llm_role='fast',llm_call=copy.deepcopy(self.fast_llm.last_call))
                        if state['followup_rounds']>2:return self.transfer(uid,session,text,'两轮澄清后仍无法确定诉求',started)
                        return self.finish(uid,session,text,'为了准确帮你处理，请确认：你是要查退款进度、办理退换货、查询物流，还是了解活动优惠？','chitchat',started,
                            suggestions=['查询物流','退换货咨询','退款进度','活动优惠'],needs_clarification=True)
            if policy_hint and consultation.resolve(slot_text,intent,task,quality=quality_context(slot_text),explicit_order=order_id)[0]=='general_policy':
                intent=policy_hint;text_for_intent=consultation.recover_query(slot_text,task,text_for_intent)
            if intent=='transfer_human':return self.transfer(uid,session,text,'明确转人工或模型识别为人工诉求',started)
            if re.search(r'取消(?:这笔|这个)?订单|修改.{0,5}地址|改(?:收货)?地址',text):intent='return_consult'
            old_intent=state.get('current_intent')
            requested_campaign,campaign_error=campaigns.explicit(slot_text,campaign_catalog)
            campaign_changed=bool(task and requested_campaign and task.get('campaign_id') not in [None,requested_campaign])
            previous_campaign=(task or {}).get('campaign_id')
            if not task or task.get('intent')!=intent or cancelled or campaign_changed or task.get('phase') in ['cancelled','transferred']:
                # An explicit deictic reference may keep a verified order across intents.
                keep_order=bool(old_intent==intent or re.search(r'这笔|这个订单|该订单|刚才那笔',text) or order_id)
                if old_intent and old_intent!=intent:
                    if not keep_order and not quality_flow:state['slots']={}
                    self.trace(state,'Loop','话题切换',old_intent=old_intent,new_intent=intent)
                task=dialogue.start_task(state,intent,slot_text,quality,state['slots'].get('order_id'),'campaign_changed' if campaign_changed else 'topic_changed' if old_intent!=intent else 'new_question')
                if previous_campaign and not requested_campaign and not cancelled and re.search(r'这个活动|这次活动|该活动|^那.{0,6}(?:退货|退券|返券|退款)',slot_text):
                    task['campaign_id']=previous_campaign;task['campaign_source']='task_continuation'
            else:
                old_quality=(task.get('quality_context') or {}).get('kind')
                if quality.get('kind')!='none' and quality.get('kind')!=old_quality:
                    dialogue.invalidate(state,'quality_facts_changed')
                task['normalized_query']=text_for_intent
                if not selector and not (policy_hint and consultation.is_rule_followup(slot_text)):task['original_query']=slot_text
                dialogue.update_quality(task,quality,slot_text)
            task['normalized_query']=text_for_intent
        state['current_intent']=intent
        if task and task['intent']==intent:
            scope_text=slot_text if queued or not selector else text
            requested_campaign,campaign_error=campaigns.explicit(scope_text,campaign_catalog)
            if campaign_catalog and campaign_error and intent in ['promo_1111','return_consult']:
                return self.campaign_clarification(uid,session,text,intent,started,campaign_catalog,campaign_error)
            if requested_campaign:
                if task.get('campaign_id')!=requested_campaign:state['rag_cache']={}
                task['campaign_id']=requested_campaign;task['campaign_source']='explicit_customer_question';state['awaiting_campaign']=False
            if fast_result:
                rewrite=consultation.recover_query(slot_text,task,fast_result.get('rewritten_query')) if consultation.policy_intent(slot_text,task) else fast_result.get('rewritten_query')
                dialogue.accept_rewrite(task,rewrite)
            text_for_intent=dialogue.task_query(task)
            dialogue.update_quality(task,quality,text if not selector else None)
            quality=copy.deepcopy(task.get('quality_context',quality))
        business_text='；'.join(dict.fromkeys([(task or {}).get('original_query',''),text_for_intent]))
        query_scope=self.classify_scope(state,task,slot_text,intent,fast_result,order_id) if task and intent in dialogue.BUSINESS else 'unspecified'
        if task:task['action']=None if query_scope=='general_policy' else dialogue.action_kind(business_text)
        if query_scope=='general_policy':quality={'kind':'none'}
        if intent!='return_consult':state['handoff_offer']=None
        if intent=='chitchat':
            answer_started=time.perf_counter()
            reply='你好，我是 KK 商城智能客服。可以帮你查退款、看物流、了解退换货和活动规则。'
            if re.search(r'谢谢|辛苦|再见|拜拜',text):reply='不客气，很高兴帮到你。还有需要可以随时继续咨询，也可以点击“已解决”结束本次会话。'
            elif re.search(r'气死|心烦|我笑了|服了',text):reply='我理解你现在不太满意。方便说说是哪笔订单、遇到了什么问题吗？我会先帮你核实。'
            elif re.search(r'朋友|喜欢我|谈恋爱',text):reply='我可以做你的购物服务帮手。需要查询订单、物流或处理售后时，我都可以协助。'
            if SHORTCUT.fullmatch(text):meta=dict(source='evidence_template',llm_role='answer',reason='低信息回复短路')
            else:reply,meta=self.answer_llm.answer(text,intent,self.policy_evidence([46]),state['history'],reply)
            self.trace(state,'N4','低信息回复短路' if SHORTCUT.fullmatch(text) else '回答LLM生成闲聊回复',start=answer_started,**meta)
            return self.finish(uid,session,text,reply,intent,started,response_source=meta['source'],generation=meta)
        order=None;candidates=[]
        if intent in ['logistics','refund_progress','return_consult'] and query_scope!='general_policy':
            order_lookup_started=time.perf_counter()
            try:order,candidates,source=self.resolve_order(uid,slot_text,state,order_id)
            except LookupError:
                dialogue.invalidate(state,'requested_order_unavailable');state['slots']={};state['awaiting_order']=True
                task['order_id']=None;task['phase']='awaiting_order'
                self.trace(state,'N2','订单权限校验',passed=False,query_scope='user_id强制过滤',start=order_lookup_started)
                return self.finish(uid,session,text,'未找到你名下的这笔订单，请核对订单号。我只能查询当前登录客户自己的订单。',intent,started)
            self.trace(state,'N2-Order','查询并匹配本人订单',source=source,order_found=bool(order),start=order_lookup_started)
            if not order and source in ['suffix_candidates','product_candidates','candidate_ordinal_out_of_range']:
                state['slots']={}
                dialogue.invalidate(state,'explicit_order_unresolved')
            if not order:
                if fast_result is None:
                    fast_result,error=self.fast_llm.contextual_intent(slot_text,state['history'],self.fast_context(state,candidates))
                    self.trace(state,'N2-LLM','快速LLM补槽与追问决策',result=fast_result,reason=error,llm_role='fast',llm_call=copy.deepcopy(self.fast_llm.last_call))
                else:self.trace(state,'N2-LLM','复用本轮快速LLM槽位建议',result=fast_result,source='same_turn_fast_result',llm_role='fast')
                if fast_result:
                    if consultation.policy_intent(slot_text,task) and fast_result['intent']=='transfer_human':
                        fast_result=dict(fast_result,intent=consultation.policy_intent(slot_text,task),query_scope='general_policy')
                    guarded_intent=self.non_human_intent(fast_result['intent'],text,state,quality,'fast_n2_route')
                    if guarded_intent!=fast_result['intent']:
                        fast_result=dict(fast_result,intent=guarded_intent,rewritten_query=dialogue.task_query(task))
                    if fast_result['intent']=='transfer_human':
                        if not human_refused:return self.transfer(uid,session,text,'快速LLM根据上下文建议人工承接',started)
                        self.trace(state,'HandoffGuard','忽略与本轮拒绝冲突的快速模型建议',source='fast_n2_route',effective_intent=intent)
                        fast_result=dict(fast_result,intent=intent,rewritten_query=dialogue.task_query(task))
                    if fast_result['intent']!=intent and not selector:
                        previous_intent=intent;intent=fast_result['intent']
                        state['slots']={};state['awaiting_order']=False
                        task=dialogue.start_task(state,intent,slot_text,quality,reason='fast_context_corrected_intent')
                        self.trace(state,'Task','采纳快速模型上下文意图',old_intent=previous_intent,new_intent=intent)
                    dialogue.accept_rewrite(task,fast_result.get('rewritten_query'))
                    text_for_intent=dialogue.task_query(task)
                    business_text='；'.join(dict.fromkeys([task.get('original_query',''),text_for_intent]))
                    task['action']=dialogue.action_kind(business_text)
                    state['emotion']=fast_result.get('emotion',state['emotion'])
                    suggestions=fast_result['slots'];proposed=suggestions.get('order_id');product=suggestions.get('product_name')
                    # Model hints never override literal IDs, ownership, or silently guess an order.
                    if not candidates and proposed:
                        try:candidates=[self.store.order(uid,proposed)];source='fast_order_candidate_requires_confirmation'
                        except LookupError:self.trace(state,'N2','拒绝未验证的模型订单建议',passed=False,reason='订单不存在或不属于当前客户')
                    if not candidates and product:
                        candidate_lookup_started=time.perf_counter()
                        suggested,found,_=self.resolve_order(uid,product,dict(slots={}))
                        self.trace(state,'N2-Order','核对模型建议的商品候选',start=candidate_lookup_started,candidate_count=1 if suggested else len(found))
                        candidates=[suggested] if suggested else found
                        if candidates:state['slots']['product_name']=product;source='fast_product_candidates'
            query_scope=self.classify_scope(state,task,slot_text,intent,fast_result,order_id)
            if query_scope=='general_policy':order=None;candidates=[]
            if intent not in ['logistics','refund_progress','return_consult'] or query_scope=='general_policy':
                order=None;candidates=[]
            elif order:
                old_order=task.get('order_id')
                if old_order and old_order!=order['id']:
                    dialogue.invalidate(state,'order_changed');task['delivery_ticket_id']=None
                    if not campaigns.references(slot_text):task['campaign_id']=None;task['campaign_source']=None
                    if not correction and quality_context(text)['kind']=='none':
                        quality={'kind':'none'}
                        if selector:
                            task=dialogue.start_task(state,intent,dialogue.DEFAULT_QUERY.get(intent,text_for_intent),quality,order['id'],'new_order_selected')
                            text_for_intent=dialogue.task_query(task);business_text=text_for_intent
                        else:task['quality_context']=quality;task['quality_summary']=''
                if (state.get('handoff_offer') or {}).get('order_id') not in [None,order['id']]:state['handoff_offer']=None
                state['slots']=dict(order_id=order['id'],product_name=order['product_name']);state['awaiting_order']=False;state['followup_rounds']=0
                task['order_id']=order['id']
                state['candidate_order_ids']=[]
            else:
                state['awaiting_order']=True;state['followup_rounds']+=1
                state['candidate_order_ids']=[candidate['id'] for candidate in candidates]
                self.trace(state,'N2','追问锁定订单',source=source,followup_rounds=state['followup_rounds'],candidate_count=len(candidates))
                if state['followup_rounds']>2:return self.transfer(uid,session,text,'两轮追问后未锁定订单',started)
                reply=('找到多笔相关订单，请从下方选择需要处理的一笔。' if len(candidates)>1 else self.single_order_confirmation(intent,business_text)) if candidates else '请提供你要咨询的订单号，或从“我的订单”里选择一笔关联到当前会话。'
                return self.finish(uid,session,text,reply,intent,started,candidates=candidates)
            if order:
                self.trace(state,'N2','实体与订单槽位',slots=state['slots'],source=source,followup_rounds=state['followup_rounds'])
                self.trace(state,'OrderFacts','本人订单事实已就绪',scope='user_id='+uid,order_id=order['id'],status=order['status_label'])
        if intent=='chitchat':
            # N2 can legitimately correct a business classifier to chitchat.
            # Dispatch it here as well; no order or RAG evidence is required.
            answer_started=time.perf_counter()
            fallback='你好，我是 KK 商城智能客服。可以帮你查退款、看物流、了解退换货和活动规则。'
            reply,meta=self.answer_llm.answer(text_for_intent,intent,self.policy_evidence([46]),state['history'],fallback)
            self.trace(state,'N4','回答LLM生成闲聊回复',start=answer_started,**meta)
            return self.finish(uid,session,text,reply,intent,started,response_source=meta['source'],generation=meta)
        self.trace(state,'Task','当前任务上下文',task_id=(task or {}).get('id'),phase=(task or {}).get('phase'),original_query=(task or {}).get('original_query'),normalized_query=text_for_intent,quality_context=quality,query_scope=query_scope,requires_order=query_scope!='general_policy')
        activity_id=(task or {}).get('campaign_id');campaign=None;promo_order_context=None;promo_order_notice=None
        if intent=='promo_1111' and campaign_catalog:
            known_order=None
            if order_id or state['slots'].get('order_id'):
                try:known_order=self.store.order(uid,order_id or state['slots']['order_id'])
                except LookupError:pass
            if not activity_id:
                activity_id=campaigns.order_campaign(known_order,campaign_catalog)
                if activity_id:task['campaign_id']=activity_id;task['campaign_source']='verified_order_promotion'
                elif len(campaign_catalog)==1:
                    activity_id=next(iter(campaign_catalog));task['campaign_id']=activity_id;task['campaign_source']='unique_published_campaign'
                else:return self.campaign_clarification(uid,session,text,intent,started,campaign_catalog,'activity_required')
            campaign=campaign_catalog.get(activity_id)
            if not campaign:return self.campaign_clarification(uid,session,text,intent,started,campaign_catalog,'unsupported_or_ambiguous_year')
            recorded_campaign=campaigns.order_campaign(known_order,campaign_catalog)
            if known_order and recorded_campaign and recorded_campaign!=activity_id:
                recorded=campaign_catalog[recorded_campaign]
                promo_order_context=dict(order_id=known_order['id'],activity_id=recorded_campaign,activity_label=recorded['label'],
                    promotion_label=known_order['promotion_label'],source='已核实的订单优惠记录',
                    applicability='当前回答仅介绍所咨询活动的一般规则，不能据此认定已关联订单享受该活动优惠')
                promo_order_notice=f'你已关联的这笔订单，优惠记录属于{recorded["label"]}。以上是{campaign["label"]}的一般规则，不代表这笔订单享有该活动优惠；这笔订单的实际优惠以订单记录为准。'
                self.trace(state,'Campaign','区分活动通则与已关联订单权益',requested_activity=activity_id,order_activity=recorded_campaign,order_id=known_order['id'])
        elif intent=='return_consult' and order:
            actual_campaign=campaigns.order_campaign(order,campaign_catalog)
            if activity_id and actual_campaign and activity_id!=actual_campaign:
                dialogue.invalidate(state,'customer_campaign_differs_from_order');task['campaign_id']=actual_campaign;task['campaign_source']='verified_order_promotion'
                self.trace(state,'Campaign','订单活动与咨询活动不一致',requested_activity=activity_id,order_activity=actual_campaign,order_id=order['id'])
                return self.finish(uid,session,text,f'这笔订单的优惠记录是{campaign_catalog[actual_campaign]["label"]}。你想了解这笔订单的售后，还是另一场活动的一般规则？',intent,started,order=order,needs_clarification=True)
            if actual_campaign and (activity_id or re.search(r'活动|满减|退券|返券|优惠券|优惠分摊',business_text)):
                activity_id=actual_campaign;task['campaign_id']=actual_campaign;task['campaign_source']='verified_order_promotion'
        self.trace(state,'Campaign','本次规则检索范围',activity_id=activity_id or campaigns.GENERAL,allow_general=intent!='promo_1111',source=(task or {}).get('campaign_source'))
        rag=None;evidence=[];proposal=None;handoff_offer=None;requirements=None;business_started=time.perf_counter()
        if intent=='logistics' and query_scope!='general_policy':
            if not order['parcels']:
                fallback=f'订单 {order["id"]}（{order["product_name"]}）当前为「{order["status_label"]}」，还没有已揽收的包裹。承诺发货时间为 {order["promised_ship_at"][:16].replace("T"," ")}，发货后可继续查轨迹。'
            else:
                parts=[f'订单 {order["id"]} 的物流信息：']
                for parcel in order['parcels']:
                    last=parcel['events'][-1];parts.append(f'{parcel["kind_label"]} · {parcel["carrier"]} {parcel["tracking_number"]}\n{last["time"][:16].replace("T"," ")}，{last["detail"]}。')
                fallback='\n\n'.join(parts)
            if re.search(r'签收.*(?:没|未).{0,5}(?:收|拿)|没拿到|没收到',business_text):
                if not task.get('delivery_ticket_id') or task.get('delivery_ticket_order_id')!=order['id']:
                    ticket=self.store.ticket(uid,order['id'],'delivery_check',dict(reason='消费者反映已签收未收到',snapshot_status=order['status_label']))
                    task['delivery_ticket_id']=ticket['id']
                    task['delivery_ticket_order_id']=order['id']
                fallback+='\n\n已创建模拟物流核查单 '+task['delivery_ticket_id']+'，将核对签收和代收情况；目前尚无核查结果。'
        elif intent=='refund_progress' and query_scope!='general_policy':
            refund=order.get('refund')
            if not refund:fallback=f'订单 {order["id"]} 当前没有已建立的退款记录。如果你需要退换货，我可以继续帮你查看申请条件。'
            else:
                fallback=f'订单 {order["id"]} 的退款金额 ¥{money(refund["amount_cents"])}，退款状态「{refund["status"]}」，渠道为{refund["channel"]}。'
                if refund['posted_at']:fallback+=f'\n入账记录时间：{refund["posted_at"][:16].replace("T"," ")}。'
                else:fallback+='\n审核通过和款项入账是不同环节。'+refund['estimated_posting']+'，当前不能承诺固定到账日期。'
        else:
            query=re.sub(r'DD\d+','',text_for_intent)
            if len(query)>380:query=query[:190]+'…'+query[-190:]
            if campaign and not campaigns.references(query):query=campaign['label']+' '+query
            rag=self.retrieve_rules(query,intent,state,settings['rag_threshold'],activity_id or campaigns.GENERAL,intent!='promo_1111')
            self.trace(state,'N3a','知识库 BM25 检索' if rag.get('mode')=='demo' else '知识库混合检索',**{k:v for k,v in rag.items() if k!='candidates'})
            if not rag['passed']:
                if query_scope=='general_policy':return self.clarify_policy(uid,session,text,started,'通用规则检索证据不足')
                return self.transfer(uid,session,text,'知识库检索未通过门禁',started)
            evidence=[dict(id=campaigns.evidence_id(h,h.get('parent_chunk_id')),text=h['text'],metadata=h.get('metadata',{})) for h in rag['hits']]
            if intent=='promo_1111':
                if campaign:
                    fallback=campaigns.fallback(campaign,rag['hits'],CLOCK,query=business_text)
                    evidence.append(campaigns.period_evidence(campaign,CLOCK))
                    if promo_order_context:
                        evidence.append(dict(id='verified_order_activity_'+promo_order_context['order_id'],data=promo_order_context))
                        fallback+='\n\n'+promo_order_notice
                else:fallback='\n\n'.join(h['text'].split('\n\n',1)[-1].replace('法定七十日','平台七十日') for h in rag['hits'][:2])
            elif query_scope=='general_policy':
                selected=select_general_hits(business_text,rag['hits'])
                evidence=[dict(id=campaigns.evidence_id(h,h.get('parent_chunk_id')),text=h['text'],metadata=h.get('metadata',{})) for h in selected]
                fallback=general_reply(business_text,selected)
                topic=('refund_timing' if intent=='refund_progress' else 'logistics_rules' if intent=='logistics' else
                    'return_eligibility' if re.search(r'无理由|无条件|退货|退换|签收|收到货',business_text) else 'general_policy')
                requirements=dict(general_policy=True,policy_topic=topic)
            else:
                days=(CLOCK.date()-datetime.fromisoformat(order['signed_at']).date()).days if order['signed_at'] else None
                if re.search(r'运费|谁出|谁承担|报销',business_text):
                    fallback='个人原因无理由退货的寄回运费原则上由消费者承担；质量问题等应由经营者负责的退换修，由经营者承担必要运输费用。'
                    fallback+='\n本订单'+('附有退货运费保障，按权益条件办理，同一笔已赔付运费不重复报销。' if order['return_shipping_protection'] else '未附有退货运费保障；如商家有免费退换等有效承诺，仍按承诺核实。')
                    evidence=self.policy_evidence([18,19])
                    if quality['kind'] in ['reported','conditional'] or order['custom_made']:
                        reported=quality['kind']=='reported'
                        handoff_offer=self.quality_offer(session,order,reported,business_text)
                        fallback+='\n'+customer_quality_reply(order,reported,bool(handoff_offer))
                        evidence+=self.policy_evidence([14,16,17])
                        requirements=dict(quality_review=True,custom_return=bool(order['custom_made'] and not reported),offer_available=bool(handoff_offer),quality_reported=reported)
                elif order['custom_made']:
                    reported=quality['kind']=='reported'
                    handoff_offer=self.quality_offer(session,order,reported,business_text)
                    fallback=customer_quality_reply(order,reported,bool(handoff_offer))
                    evidence=self.policy_evidence([14,16,17]);requirements=dict(quality_review=True,custom_return=not reported,offer_available=bool(handoff_offer),quality_reported=reported)
                elif quality['kind'] in ['reported','conditional']:
                    reported=quality['kind']=='reported'
                    handoff_offer=self.quality_offer(session,order,reported,business_text)
                    fallback=customer_quality_reply(order,reported,bool(handoff_offer))
                    if order['signed_at'] and (CLOCK.date()-datetime.fromisoformat(order['signed_at']).date()).days>70:
                        fallback='超过平台七十日无理由退货期限，不影响你就质量问题申请人工核实。\n'+fallback
                    evidence=self.policy_evidence([16,17]);requirements=dict(quality_review=True,offer_available=bool(handoff_offer),quality_reported=reported)
                elif re.search(r'包装|拆封|完好|试用|调试',business_text):
                    fallback='为查验需要拆开包装或合理调试，不当然影响商品完好。商品品质、功能、配件和标识应保持完整；超过必要查验造成明显价值减损的，需要结合品类核实。'
                    evidence=self.policy_evidence([13])
                elif re.search(r'返券|退券|优惠券',business_text):
                    if activity_id and activity_id in campaign_catalog:
                        selected=[h for h in rag['hits'] if (h.get('metadata') or {}).get('activity_id')==activity_id]
                        fallback='取消或退货后的返券要按当前订单的券种、拆单和退货范围核实。'
                        if selected:fallback+='\n'+'\n'.join(h['text'].split('\n\n',1)[-1] for h in selected[:2])
                    else:
                        fallback='取消或退货后的返券要按券种、拆单和退货范围核实。请先核实订单参加的具体活动，再确认返券条件。'
                        evidence=self.policy_evidence([4])
                elif order.get('after_sale'):
                    fallback=f'该订单已有售后单 {order["after_sale"]["id"]}，当前「{order["after_sale"]["status"]}」。可以继续查询处理进展，避免重复提交。'
                elif order['status'] in ['pending_payment','cancelled']:
                    fallback=f'这笔订单当前「{order["status_label"]}」，尚未发生已付款的退货退款流程。可以继续选择其他订单核实。'
                elif order['status']=='awaiting_shipment':
                    fallback='这笔订单还未发货。可以先核对取消订单；取消需确认后才能写入模拟系统，已付款项仍需经过退款审核。'
                    evidence=self.policy_evidence([23])
                elif order['status'] in ['in_transit','out_for_delivery']:
                    fallback='这笔订单已发货但尚未签收。如需取消，应先核实是否能拦截或退回；没有确认结果前，不能告知已经拦截成功。也可以签收后按适用条件申请售后。'
                    evidence=self.policy_evidence([23,28])
                elif days is not None and days>70:
                    fallback=f'这笔订单已签收 {days} 天，超过本平台七十个自然日的无理由申请期限；质量问题仍可另行核实处理。';evidence=self.policy_evidence([12,16])
                else:
                    fallback='符合适用条件、商品完好的订单，可自签收次日起七十个自然日内提出无理由退货申请。寄回信息和运费以售后单及订单权益为准。'
                    evidence=self.policy_evidence([12,13,18])
                    if re.search(r'我要退|想退|申请退|帮我退|办理退',business_text) and order['status']=='signed':proposal=self.proposal(session,order,'return');fallback+='\n请核对下面的申请信息，确认后仅创建模拟退货工单。'
                if re.search(r'取消(?:这笔|这个)?订单',business_text):
                    try:proposal=self.proposal(session,order,'cancel');fallback='已找到该未发货订单。请核对取消信息，确认后才会更改模拟订单。'
                    except ValueError as error:fallback=str(error)
                if re.search(r'修改.{0,5}地址|改(?:收货)?地址',business_text):
                    try:proposal=self.proposal(session,order,'address');fallback='这笔订单尚未发货，可以申请修改收货地址。请在下方输入新地址并确认。'
                    except ValueError as error:fallback=str(error)
        if intent in ['logistics','refund_progress'] and order:
            self.trace(state,'N3b','核对订单业务事实',start=business_started,order_id=order['id'],intent=intent)
        if order:evidence.append(dict(id='order_'+order['id'],data=order))
        if requirements and requirements.get('quality_review'):
            evidence.append(dict(id='service_quality_review',text='当前订单可申请人工售后审核。由人工核实问题及凭证；审核通过且符合退款条件后，按流程办理退款。未点击并确认前，尚未提交本次人工审核申请。',
                                 available_action='转人工申请' if handoff_offer else '消费者暂不需要人工，可继续咨询'))
        if state['emotion']=='焦急':fallback='理解你着急的心情。'+fallback
        if state['pending_intents']:fallback+='\n\n另外还记着你要'+LABELS[state['pending_intents'][0]['intent']]+'；回复“继续”可接着处理。'
        # Proposed actions are stated deterministically; an LLM cannot claim execution.
        answer_started=time.perf_counter()
        if proposal:reply=fallback;meta=dict(source='evidence_template',reason='操作确认必须使用确定性描述',gate='尚未执行业务变更')
        elif requirements:reply,meta=self.answer_llm.answer(business_text,intent,evidence,state['history'],fallback,requirements=requirements)
        else:reply,meta=self.answer_llm.answer(business_text,intent,evidence,state['history'],fallback)
        if campaign and not campaigns.consistent(reply,campaign,CLOCK,promo_order_context):
            reply=fallback;meta=dict(meta,source='evidence_template',reason='活动名称、年份、时效、满减金额或订单适用范围与本次证据不一致，使用已核实规则模板',campaign_gate='rejected')
        if promo_order_notice and promo_order_notice not in reply:reply+='\n\n'+promo_order_notice
        self.trace(state,'N4','回复生成与事实门禁',start=answer_started,**meta,evidence_ids=[e['id'] for e in evidence])
        return self.finish(uid,session,text,reply,intent,started,order=order,rag=rag,proposal=proposal,
            response_source=meta['source'],cache_mode=rag['cache_mode'] if rag else None,generation=meta,handoff_offer=handoff_offer)
    def action(self,user,sid,action_id,confirmed,address=''):
        uid=user['id'];session=self.store.session(uid,sid);state=dialogue.ensure(session['state']);proposal=state.get('pending_action')
        if session['status']!='ongoing' or not proposal or proposal['id']!=action_id:raise ValueError('操作已失效或已处理，请重新确认')
        task=state.get('active_task') or {}
        if not proposal.get('task_id') or proposal['task_id']!=task.get('id') or proposal['order_id']!=state['slots'].get('order_id') or proposal['order_id']!=task.get('order_id') or task.get('phase')!='awaiting_confirmation':
            dialogue.invalidate(state,'stale_action_rejected');self.store.update_session(uid,session,False)
            raise ValueError('当前任务或订单已变更，旧操作已失效，请重新申请')
        order=self.store.order(uid,proposal['order_id']);kind=proposal['kind']
        if not confirmed:state['pending_action']=None;task['phase']='cancelled';self.store.update_session(uid,session);return dict(cancelled=True)
        # Revalidate after the user confirms; no client-supplied ownership or amount is trusted.
        self.proposal(session,order,kind)
        if kind=='return':
            ticket=self.store.ticket(uid,order['id'],'return',dict(reason='用户确认申请退货',status_note='仅退货申请，待审核，未退款'))
            order['after_sale']=dict(id=ticket['id'],status='退货申请待审核',reason='用户确认申请退货',created_at=stamp(CLOCK),return_received_at=None)
            reply='模拟退货申请已提交，工单 '+ticket['id']+'，状态为待审核。尚未退款，请等待售后确认寄回信息。'
        elif kind=='address':
            if not isinstance(address,str) or not 8<=len(address.strip())<=120:raise ValueError('请填写8至120字的完整模拟收货地址')
            order['address']=address.strip();reply='这笔未发货模拟订单的收货地址已更新为：'+order['address']+'。'
        else:
            order['status']='cancelled';order['status_label']='已取消';order['cancelled_at']=stamp(CLOCK)
            ticket=self.store.ticket(uid,order['id'],'cancellation',dict(reason='用户确认取消未发货订单',status_note='已取消，退款待审核'))
            if order['paid_at']:
                order['refund']=dict(id=ticket['id'],amount_cents=order['paid_cents'],channel=order['payment_method'],status='取消退款待审核',
                    requested_at=stamp(CLOCK),approved_at=None,completed_at=None,posted_at=None,estimated_posting='以审核与支付渠道记录为准')
            reply='这笔未发货模拟订单已取消。已付款项的退款仍待审核，尚未标记为到账。'
        self.store.save_order(uid,order);state['pending_action']=None;state['slots']=dict(order_id=order['id'],product_name=order['product_name'])
        task['phase']='completed';task['action_result']=dict(kind=kind,order_id=order['id'])
        self.store.update_session(uid,session);message=self.store.message(uid,sid,'assistant',reply,intent='return_consult',intent_name='退换货咨询',
            response_source='business_action',order=order,trace=[dict(node='Tool',title='模拟业务操作已执行',kind=kind,order_id=order['id'])],latency_ms=0)
        return dict(message=message,order=order,session=self.store.session(uid,sid))
    def tick(self,user,sid,advance=0):
        uid=user['id'];session=self.store.session(uid,sid)
        if session['status']!='ongoing':return dict(session=session,events=[])
        if advance:
            session['last_input']-=max(0,min(int(advance),600));self.store.update_session(uid,session,False)
        idle=time.time()-session['last_input'];stage=session['state'].get('timeout_stage',0);events=[]
        if idle>=600:
            self.store.end_session(uid,sid,'timed_out');events.append(dict(content='会话因600秒无输入已结束，摘要已保存。',stage=600))
        elif idle>=360 and stage<360:
            session['state']['timeout_stage']=360;self.store.update_session(uid,session,False);events.append(dict(content='会话将在5分钟后关闭',stage=360))
        elif idle>=120 and stage<120:
            session['state']['timeout_stage']=120;self.store.update_session(uid,session,False);events.append(dict(content='您还在吗？',stage=120))
        return dict(session=self.store.session(uid,sid),events=events,idle_seconds=int(idle))
