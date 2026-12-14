"""V2 six-class evaluation. System cases require separate system predictions.

python evaluate.py --baseline --split dev
python evaluate.py --baseline
python evaluate.py --threshold-config threshold_config.json
python evaluate.py --system-predictions system_predictions.jsonl
"""
import argparse
import json
import math
import statistics
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from data_utils import LABELS, load_records, sha256
from reporting import reserve_report

BASE_DIR = Path(__file__).resolve().parent

def ratio(a, b):
    return a / b if b else None

def wilson(k, n):
    if not n:
        return None
    p, z = k/n, 1.959963984540054
    denominator = 1 + z*z/n
    center = (p + z*z/(2*n))/denominator
    half = z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/denominator
    return [max(0.,center-half), min(1.,center+half)]

def compute_metrics(y_true, y_pred, y_conf, top3_preds=None, probabilities=None, threshold=None):
    n = len(y_true)
    if not n or len(y_pred) != n or len(y_conf) != n:
        raise ValueError('truth, predictions and confidence must have equal non-zero lengths')
    if any(x not in LABELS for x in y_true+y_pred):
        raise ValueError('unknown six-class label')
    if any(not isinstance(x,(int,float)) or not math.isfinite(x) or not 0 <= x <= 1 for x in y_conf):
        raise ValueError('confidence must be finite in [0,1]')
    if threshold is not None and (not math.isfinite(threshold) or not 0 <= threshold <= 1):
        raise ValueError('threshold must be finite in [0,1]')
    if top3_preds is not None and len(top3_preds) != n:
        raise ValueError('candidate-list count mismatch')
    correct_flags = [t==p for t,p in zip(y_true,y_pred)]
    cm = {t:{p:0 for p in LABELS} for t in LABELS}
    for t,p in zip(y_true,y_pred):
        cm[t][p] += 1
    per_class = {}
    for label in LABELS:
        tp = cm[label][label]
        fn = sum(cm[label].values())-tp
        fp = sum(cm[t][label] for t in LABELS)-tp
        precision, recall = ratio(tp,tp+fp), ratio(tp,tp+fn)
        per_class[label] = dict(precision=precision, recall=recall, f1=ratio(2*tp,2*tp+fp+fn) or 0.,
                                support=tp+fn, correct=tp, fp=fp, fn=fn, recall_ci95=wilson(tp,tp+fn))
    pairs = [(t,p,cm[t][p],cm[t][p]/sum(cm[t].values())) for t in LABELS for p in LABELS if t!=p and cm[t][p]]
    pairs.sort(key=lambda x:-x[2])
    topk = {}
    for k in (2,3):
        # Missing candidates are unavailable, not zero accuracy. Reject malformed ranking.
        available = top3_preds is not None and all(isinstance(x,list) and len(x)>=k for x in top3_preds)
        if available and any(any(label not in LABELS for label in row) or len(row)!=len(set(row)) for row in top3_preds):
            raise ValueError('invalid candidate ranking')
        topk[k] = sum(t in row[:k] for t,row in zip(y_true,top3_preds))/n if available else None
    def threshold_stat(value):
        indices = [i for i,c in enumerate(y_conf) if c>=value]
        k = sum(correct_flags[i] for i in indices)
        return dict(threshold=value, accepted_count=len(indices), accept_rate=len(indices)/n,
                    accuracy_above=ratio(k,len(indices)), accuracy_ci95=wilson(k,len(indices)),
                    rejected_count=n-len(indices), reject_rate=1-len(indices)/n)
    conf_correct = [c for c,ok in zip(y_conf,correct_flags) if ok]
    conf_wrong = [c for c,ok in zip(y_conf,correct_flags) if not ok]
    calibration = None
    if probabilities is not None:
        if len(probabilities)!=n:
            raise ValueError('probability row count mismatch')
        for i,row in enumerate(probabilities):
            if not isinstance(row,dict) or set(row)!=set(LABELS) or any(not isinstance(v,(int,float)) or not math.isfinite(v) or not 0<=v<=1 for v in row.values()) or abs(sum(row.values())-1)>1e-5:
                raise ValueError('complete six-class probability distribution required')
            if abs(row[y_pred[i]]-max(row.values()))>1e-6 or abs(row[y_pred[i]]-y_conf[i])>1e-6:
                raise ValueError('probabilities inconsistent with prediction/confidence')
        brier = sum(sum((row[l]-(l==t))**2 for l in LABELS) for row,t in zip(probabilities,y_true))/n
        bins, ece = [], 0.
        for b in range(10):
            indices = [i for i,c in enumerate(y_conf) if min(int(c*10),9)==b]
            if indices:
                acc = sum(correct_flags[i] for i in indices)/len(indices)
                conf = sum(y_conf[i] for i in indices)/len(indices)
                ece += len(indices)/n*abs(acc-conf)
                bins.append(dict(lower=b/10,upper=(b+1)/10,n=len(indices),accuracy=acc,confidence=conf))
        calibration = dict(ece_10=ece,brier_multiclass=brier,bins=bins)
    human = per_class['transfer_human']
    correct = sum(correct_flags)
    return dict(accuracy=correct/n,accuracy_ci95=wilson(correct,n),
                macro_f1=sum(x['f1'] for x in per_class.values())/len(LABELS),
                weighted_f1=sum(x['f1']*x['support'] for x in per_class.values())/n,
                top2_accuracy=topk[2],top3_accuracy=topk[3],per_class=per_class,confusion_matrix=cm,confusion_pairs=pairs[:10],
                total_samples=n,correct_samples=correct,wrong_samples=n-correct,
                human_miss_rate=ratio(human['fn'],human['support']),
                human_false_transfer_rate=ratio(human['fp'],n-human['support']),
                confidence=dict(avg_correct=statistics.mean(conf_correct) if conf_correct else None,
                                avg_wrong=statistics.mean(conf_wrong) if conf_wrong else None,
                                threshold_analysis=[threshold_stat(v) for v in (.5,.6,.7,.8,.9)],
                                locked_threshold=threshold_stat(threshold) if threshold is not None else None),
                calibration=calibration)

def compute_system_metrics(gold, predictions):
    if len(predictions)!=len(gold):
        raise ValueError('system predictions must cover every system case exactly once')
    by_id = {}
    for row in predictions:
        if row.get('id') in by_id or not isinstance(row.get('id'),str) or row.get('action') not in ('route','clarify','fallback'):
            raise ValueError('invalid/duplicate system prediction')
        if row['action']=='route' and row.get('intent') not in LABELS:
            raise ValueError('route prediction requires a valid intent')
        if row['action']!='route' and row.get('intent') is not None:
            raise ValueError('non-route prediction must not set intent')
        by_id[row['id']]=row
    if set(by_id)!=set(r['id'] for r in gold):
        raise ValueError('system prediction IDs do not match gold IDs')
    groups, action_hits, total_hits, failures = {}, 0, 0, []
    for row in gold:
        pred = by_id[row['id']]
        action_ok = pred['action']==row['expected_action']
        ok = action_ok and (row['expected_action']!='route' or pred['intent']==row['expected_label'])
        action_hits+=action_ok
        total_hits+=ok
        group = groups.setdefault(row['scenario'],dict(n=0,correct=0,false_accepts=0))
        group['n']+=1
        group['correct']+=ok
        group['false_accepts']+=row['expected_action']!='route' and pred['action']=='route'
        if not ok:
            failures.append(dict(case=row,prediction=pred))
    for value in groups.values():
        value['accuracy']=value['correct']/value['n']
        value['false_accept_rate']=value['false_accepts']/value['n']
    return dict(n=len(gold),action_accuracy=action_hits/len(gold),end_to_end_accuracy=total_hits/len(gold),groups=groups,failures=failures)

def pct(value):
    return '不适用' if value is None else f'{value:.2%}'

def interval(value):
    return '不适用' if value is None else f'{value[0]:.2%}–{value[1]:.2%}'

def generate_report(m,model_name,metadata=None,slices=None,system=None):
    metadata = metadata or {}
    lines=['# 意图分类质量评估 V2','',f'> 模型：{model_name}｜数据集：{metadata.get("split","未指定")}｜样本：{m["total_samples"]}条',
           '', '**验收状态：未判定上线。** 当前是构造测试集；业务门槛、真实日志验收及系统测试需分别完成。',
           f'数据SHA256：`{metadata.get("test_sha256","未提供")}`',
           f'评估时间UTC：{metadata.get("evaluated_at_utc","未提供")}；阈值来源：{metadata.get("threshold_source","未锁定")}',
           '', '## 分类结果','', '| 指标 | 数值 |','|---|---|']
    for name,key in [('Accuracy','accuracy'),('Macro-F1（固定6类）','macro_f1'),('Weighted-F1（当前测试集权重）','weighted_f1'),('Top-2候选覆盖','top2_accuracy'),('Top-3候选覆盖','top3_accuracy'),('人工漏转率','human_miss_rate'),('非人工请求误转率','human_false_transfer_rate')]:
        lines.append(f'| {name} | {pct(m[key])} |')
    lines += [f'| Accuracy 95% Wilson区间 | {interval(m["accuracy_ci95"])} |',
              f'| 人工召回率95% Wilson区间 | {interval(m["per_class"]["transfer_human"]["recall_ci95"])} |',
              '', '| 意图 | P | R | F1 | Support | TP | FP误报 | FN漏报 |','|---|---|---|---|---|---|---|---|']
    for label,v in m['per_class'].items():
        lines.append(f'| `{label}` | {pct(v["precision"])} | {pct(v["recall"])} | {pct(v["f1"])} | {v["support"]} | {v["correct"]} | {v["fp"]} | {v["fn"]} |')
    lines += ['', '## 分组与混淆','', '| 分组 | 样本数 | 准确率 |','|---|---|---|']
    for key,value in (slices or {}).items():
        lines.append(f'| {key} | {value["n"]} | {pct(value["accuracy"])} |')
    lines += ['', '| 真实意图 | 误判意图 | 次数 | 占该真实类比例 |','|---|---|---|---|']
    lines += [f'| {t} | {p} | {count} | {pct(rate)} |' for t,p,count,rate in m['confusion_pairs']]
    lines += ['', '混淆矩阵：行=真实，列=预测。','', '| 真实/预测 | '+' | '.join(LABELS)+' |','|---|'+'---|'*len(LABELS)]
    lines += ['| '+t+' | '+' | '.join(str(m['confusion_matrix'][t][p]) for p in LABELS)+' |' for t in LABELS]
    lines += ['', '## 置信度与覆盖率','', '阈值必须在dev选择并冻结。test扫描仅用于诊断，不能据此重新选阈值。均值置信度差不判定门禁可靠性。',
              '', '| 阈值 | 通过数 | 覆盖率 | 通过后准确率 | 95%区间 | 拒绝数 |','|---|---|---|---|---|---|']
    for s in m['confidence']['threshold_analysis']:
        lines.append(f'| {s["threshold"]} | {s["accepted_count"]} | {pct(s["accept_rate"])} | {pct(s["accuracy_above"])} | {interval(s["accuracy_ci95"])} | {s["rejected_count"]} |')
    locked=m['confidence']['locked_threshold']
    if locked:
        lines += ['', f'指定阈值 {locked["threshold"]}：覆盖率 {pct(locked["accept_rate"])}，通过后准确率 {pct(locked["accuracy_above"])}，95%区间 {interval(locked["accuracy_ci95"])}。']
    else:
        lines += ['', '尚未锁定阈值，不输出自动处理门禁结论。']
    if m['calibration']:
        c=m['calibration']
        lines += ['',f'10桶ECE：{c["ece_10"]:.4f}；多类Brier分数：{c["brier_multiclass"]:.4f}（定义为每条样本6类平方误差之和再平均）。']
    else:
        lines += ['', '概率校准指标不适用：规则Baseline分值并非校准概率，或缺少完整概率输出。']
    lines += ['', '## 系统场景','']
    if system is None:
        lines += ['**50条系统场景待测试。** 当前只评估单句六分类器，未验证追问、范围外识别、多诉求和上下文路由。']
    else:
        lines += [f'动作正确率：{pct(system["action_accuracy"])}；动作及意图均正确：{pct(system["end_to_end_accuracy"])}。','',
                  '| 场景 | 样本数 | 端到端正确率 | 错误放行数 | 错误放行率 |','|---|---|---|---|---|']
        for key,v in system['groups'].items():
            lines.append(f'| {key} | {v["n"]} | {pct(v["accuracy"])} | {v["false_accepts"]} | {pct(v["false_accept_rate"]) if key!="context" else "不适用"} |')
    lines += ['', '## 结果使用限制','', '- 指标仅代表当前样本分布，不能直接推断线上流量表现。',
              '- 构造样本及头尾变体存在相关性，Wilson区间只是按独立二项假设计算的参考。',
              '- 当前未预设业务门槛；不得仅凭Accuracy或置信度均值宣布上线。',
              '- 逐条预测、错例、分组结果和评估元数据保存为同名JSON/JSONL文件。','']
    return '\n'.join(lines)

class BaselinePredictor:
    """Preserved V1 keyword baseline; deliberately not tuned on V2 test cases."""
    def __init__(self):
        import re
        rules = [
            (['转人工','人工客服','找.*人工','真人','投诉电话','客服电话','客服热线','不要机器人','找.*领导','叫你们','我要投诉'],'transfer_human'),
            (['退款.*(进度|到哪|没到|还没|时间|时候|到账)','退.*钱.*(到|没|还没)','退了没','钱.*退','退(款|费)','退款.*(被|审核|处理|状态|记录|渠道|金额|不到)'],'refund_progress'),
            (['退.*货','退货','退掉','不想要','不要了','能退','可以退','退吗','换.*货','换货','换.*颜色','换.*尺码','换.*型号','取消订单','拒收','发错','漏发','少发','仅退款','退差价','退货.*(流程|条件|政策|地址|运费|入口|凭证)'],'return_consult'),
            (['快递','物流','发货','到哪','运输','配送','运单','揽收','还没.*到','几天.*到','什么时候.*(到|发|送)','派送','签收','太慢','加快','包裹','转运','自提','送货'],'logistics'),
            (['双11','双十一','满.*减','满减','优惠券','折扣','促销','秒杀','预售','红包','活动.*(规则|力度|优惠)','价保','价格保护','囤货'],'promo_1111')]
        self.rules=[([re.compile(x) for x in patterns],intent) for patterns,intent in rules]
    def predict(self,text):
        for patterns,intent in self.rules:
            if any(p.search(text) for p in patterns):
                return dict(intent=intent,confidence=.9)
        return dict(intent='chitchat',confidence=.5)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',action='store_true')
    parser.add_argument('--split',choices=['dev','test'],default='test')
    parser.add_argument('--output',type=Path)
    parser.add_argument('--threshold-config',type=Path)
    parser.add_argument('--system-predictions',type=Path)
    parser.add_argument('--model-dir',type=Path,default=BASE_DIR/'model')
    args=parser.parse_args()
    path=BASE_DIR.parent/f'intent_{args.split}.md'
    rows=load_records(path)
    threshold,threshold_source=None,'未锁定'
    if args.threshold_config:
        config=json.loads(args.threshold_config.read_text(encoding='utf-8'))
        if config.get('selected_on')!='dev' or config.get('status')!='locked':
            parser.error('threshold config must be locked and selected_on=dev')
        dev_hash=sha256(BASE_DIR.parent/'intent_dev.md')
        if config.get('dev_sha256')!=dev_hash:
            parser.error('threshold config dev SHA256 mismatch')
        if not args.baseline:
            weights=list(args.model_dir.glob('*.safetensors'))+list(args.model_dir.glob('pytorch_model*.bin'))
            fingerprint={p.name:sha256(p) for p in sorted(weights)}
            if not fingerprint or config.get('model_fingerprint')!=fingerprint:
                parser.error('threshold config model fingerprint mismatch')
        elif config.get('model_id')!='baseline-v1':
            parser.error('threshold config model_id must match baseline-v1')
        threshold=config.get('threshold')
        if not isinstance(threshold,(int,float)) or not math.isfinite(threshold) or not 0<=threshold<=1:
            parser.error('threshold must be finite in [0,1]')
        threshold_source=str(args.threshold_config)
    if args.baseline:
        predictor=BaselinePredictor()
        model_name='V1关键词规则Baseline（人工固定分值，不代表BERT）'
        model_meta=dict(model_id='baseline-v1',predictor_sha256=sha256(Path(__file__)))
    else:
        from predict import IntentClassifier
        predictor=IntentClassifier(args.model_dir)
        model_name='微调BERT；'+str(args.model_dir)
        files=['config.json','label_map.json','vocab.txt','tokenizer_config.json','input_policy.json','training_manifest.json']
        files += [p.name for p in args.model_dir.glob('*.safetensors')]+[p.name for p in args.model_dir.glob('pytorch_model*.bin')]
        model_meta=dict(model_dir=str(args.model_dir),files={name:sha256(args.model_dir/name) for name in files if (args.model_dir/name).exists()})
        model_meta['input_policy']=predictor.policy
        model_meta['code_fingerprint']={name:sha256(BASE_DIR/name) for name in ('predict.py','text_encoding.py')}
    predictions=[]
    for row in rows:
        start=time.perf_counter()
        result=predictor.predict(row['text'])
        predictions.append(dict(**row,prediction=result,latency_ms=(time.perf_counter()-start)*1000))
    truth=[r['label'] for r in rows]
    pred=[r['prediction']['intent'] for r in predictions]
    conf=[r['prediction']['confidence'] for r in predictions]
    candidates=[]
    for r in predictions:
        candidates.append([x['intent'] if isinstance(x,dict) else x for x in r['prediction'].get('top3',[])])
    probabilities=[r['prediction'].get('probabilities') for r in predictions]
    m=compute_metrics(truth,pred,conf,candidates,probabilities if all(x is not None for x in probabilities) else None,threshold)
    slices={}
    for field in ('suite','scenario'):
        for value in sorted({r.get(field,'unspecified') for r in rows}):
            indices=[i for i,r in enumerate(rows) if r.get(field,'unspecified')==value]
            slices[field+':'+value]=dict(n=len(indices),accuracy=sum(truth[i]==pred[i] for i in indices)/len(indices))
    system=None
    if args.system_predictions:
        gold=load_records(BASE_DIR.parent/'intent_test.md',system=True)
        system_predictions=[json.loads(x) for x in args.system_predictions.read_text(encoding='utf-8-sig').splitlines() if x.strip()]
        system=compute_system_metrics(gold,system_predictions)
    metadata=dict(split=args.split,test_source=str(path),test_sha256=sha256(path),
                  evaluated_at_utc=datetime.now(timezone.utc).isoformat(),threshold_source=threshold_source,model=model_meta,
                  system_prediction_sha256=sha256(args.system_predictions) if args.system_predictions else None)
    out=args.output or reserve_report(BASE_DIR.parent/'测试报告')[0]
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(generate_report(m,model_name,metadata,slices,system),encoding='utf-8')
    out.with_suffix('.json').write_text(json.dumps(dict(metadata=metadata,metrics=m,slices=slices,system=system),ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf-8')
    for suffix,records in [('.predictions.jsonl',predictions),('.errors.jsonl',[r for r in predictions if r['label']!=r['prediction']['intent']])]:
        out.with_suffix(suffix).write_text(''.join(json.dumps(r,ensure_ascii=False,allow_nan=False)+'\n' for r in records),encoding='utf-8')
    print(f'Accuracy={m["accuracy"]:.2%}; Macro-F1={m["macro_f1"]:.2%}; report={out}')

if __name__=='__main__':
    main()
