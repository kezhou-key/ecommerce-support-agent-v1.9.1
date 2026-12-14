"""Markdown-based round training with one shared, versioned encoding policy."""
import json
import os
import sys
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
import numpy as np
import torch
import transformers
from datasets import Dataset
from sklearn.metrics import accuracy_score,f1_score,classification_report
from transformers import BertTokenizer,BertForSequenceClassification,Trainer,TrainingArguments,EarlyStoppingCallback,DataCollatorWithPadding,set_seed
from data_utils import LABELS,assert_disjoint,load_records,sha256
from text_encoding import DEFAULT_POLICY,encode_text,validate_policy
from training_runtime import OrderedEvaluationTrainer

BASE=Path(__file__).resolve().parent
PROJECT=BASE.parent
DATA=json.loads((BASE/'data_manifest.json').read_text(encoding='utf-8'))
ROUND=int(os.environ.get('INTENT_TRAINING_ROUND',DATA.get('training_round',3)))
MODEL_DIR=Path(os.environ.get('INTENT_MODEL_DIR',BASE/'model'))
CHECKPOINT_DIR=Path(os.environ.get('INTENT_CHECKPOINT_DIR',BASE/'checkpoints'/f'round{ROUND:02}'))
PARENT=Path(BASE/'model_versions'/'2026-11-17_第02轮训练')
MODEL_NAME=os.environ.get('INTENT_BASE_MODEL',str(PARENT))
EPOCHS=int(os.environ.get('INTENT_EPOCHS','6'))
LR=float(os.environ.get('INTENT_LEARNING_RATE','1e-5'))
BATCH=16
POLICY=validate_policy(DATA.get('input_policy',DEFAULT_POLICY))
START=datetime.now(timezone.utc).isoformat()
torch.set_num_threads(min(8,os.cpu_count() or 1))
set_seed(42)

train_path,dev_path=PROJECT/'intent_train.md',PROJECT/'intent_dev.md'
train_rows,dev_rows=load_records(train_path),load_records(dev_path)
assert_disjoint(dict(train=train_rows,dev=dev_rows))
train_sha,dev_sha=sha256(train_path),sha256(dev_path)
if train_sha!=DATA['sha256']['intent_train.md'] or dev_sha!=DATA['sha256']['intent_dev.md']:
    raise ValueError('训练/开发数据与清单不一致')
if set(r['label'] for r in train_rows)!=set(LABELS):
    raise ValueError('训练集必须覆盖6类')
label2id={label:i for i,label in enumerate(LABELS)}
id2label={i:label for label,i in label2id.items()}
tokenizer=BertTokenizer.from_pretrained(MODEL_NAME,local_files_only=True)
encoding_stats={}

def dataset(rows,name):
    encoded=[]
    infos=[]
    for row in rows:
        features,info=encode_text(tokenizer,row['text'],POLICY)
        encoded.append(dict(**features,labels=label2id[row['label']],length=len(features['input_ids'])))
        infos.append(info)
    encoding_stats[name]=dict(n=len(rows),overflow=sum(r['truncated'] for r in infos),
        max_original_tokens=max(r['token_count'] for r in infos),
        max_used_tokens=max(r['used_token_count'] for r in infos),
        mean_used_tokens=sum(r['used_token_count'] for r in infos)/len(infos))
    return Dataset.from_list(encoded)

train_dataset,dev_dataset=dataset(train_rows,'train'),dataset(dev_rows,'dev')
model=BertForSequenceClassification.from_pretrained(MODEL_NAME,num_labels=6,id2label=id2label,label2id=label2id,use_safetensors=True,local_files_only=True)
if POLICY['max_length']>model.config.max_position_embeddings:
    raise ValueError('输入策略超过模型位置编码容量')
print(json.dumps(dict(training_round=ROUND,parent_model=MODEL_NAME,train=len(train_rows),dev=len(dev_rows),
    policy=POLICY,encoding=encoding_stats,epochs=EPOCHS,learning_rate=LR,batch=BATCH,
    dynamic_padding=True,group_by_length=True),ensure_ascii=False,indent=2),flush=True)

def compute_metrics(eval_pred):
    logits,labels=eval_pred
    expected=np.array([label2id[r['label']] for r in dev_rows])
    if not np.array_equal(labels,expected):
        raise ValueError('开发验证顺序改变，不能按原行号统计子集')
    pred=np.argmax(logits,axis=-1)
    values=dict(accuracy=accuracy_score(labels,pred),macro_f1=f1_score(labels,pred,labels=list(range(6)),average='macro',zero_division=0))
    for name,indices in [
        ('legacy_dev',[i for i,r in enumerate(dev_rows) if r['id'].startswith('DEV-')]),
        ('new_long_dev',[i for i,r in enumerate(dev_rows) if r['id'].startswith('DEV3-L-')]),
        ('new_boundary_dev',[i for i,r in enumerate(dev_rows) if r['id'].startswith('DEV3-B-')]),
    ]:
        if indices:
            values[name+'_accuracy']=accuracy_score(labels[indices],pred[indices])
    return values

args=TrainingArguments(output_dir=str(CHECKPOINT_DIR),eval_strategy='epoch',save_strategy='epoch',
    save_total_limit=2,save_only_model=True,logging_strategy='steps',logging_steps=10,
    disable_tqdm=True,dataloader_pin_memory=False,logging_first_step=True,num_train_epochs=EPOCHS,
    per_device_train_batch_size=BATCH,per_device_eval_batch_size=BATCH,
    learning_rate=LR,warmup_steps=30,weight_decay=.01,load_best_model_at_end=True,
    metric_for_best_model='macro_f1',greater_is_better=True,seed=42,data_seed=42,
    group_by_length=True,length_column_name='length',report_to='none',use_cpu=True)
collator=DataCollatorWithPadding(tokenizer,padding=True,pad_to_multiple_of=8,return_tensors='pt')
trainer=OrderedEvaluationTrainer(model=model,args=args,data_collator=collator,processing_class=tokenizer,
    train_dataset=train_dataset,eval_dataset=dev_dataset,compute_metrics=compute_metrics,
    callbacks=[EarlyStoppingCallback(early_stopping_patience=2)])
trainer.train()
evaluation=trainer.predict(dev_dataset)
final_metrics=compute_metrics((evaluation.predictions,evaluation.label_ids))
print('BEST_DEV',json.dumps(final_metrics,ensure_ascii=False),flush=True)
print(classification_report(evaluation.label_ids,np.argmax(evaluation.predictions,axis=-1),labels=list(range(6)),target_names=list(LABELS),zero_division=0),flush=True)
if sha256(train_path)!=train_sha or sha256(dev_path)!=dev_sha:
    raise ValueError('运行中样本文件发生变化，停止导出')
MODEL_DIR.mkdir(parents=True,exist_ok=True)
model.save_pretrained(MODEL_DIR)
tokenizer.save_pretrained(MODEL_DIR)
(MODEL_DIR/'label_map.json').write_text(json.dumps(dict(id2label=id2label,label2id=label2id),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
(MODEL_DIR/'input_policy.json').write_text(json.dumps(POLICY,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
parent_info=Path(MODEL_NAME)/'training_manifest.json'
parent_manifest=json.loads(parent_info.read_text(encoding='utf-8')) if parent_info.exists() else {}
manifest=dict(data_version=DATA['version'],training_round=ROUND,train_sha256=train_sha,dev_sha256=dev_sha,
    train_count=len(train_rows),dev_count=len(dev_rows),selection_metric='macro_f1',
    test_used_to_design_training_data=True,test_role='known_test_regression',independent_acceptance=False,
    test_used_for_checkpoint_selection=False,test_used_directly_for_gradient_training=False,
    seed=42,max_length=POLICY['max_length'],input_policy=POLICY,
    base_model=MODEL_NAME,foundation_model=parent_manifest.get('foundation_model',parent_manifest.get('base_model',MODEL_NAME)),
    parent_training_round=parent_manifest.get('training_round'),
    parent_model_sha256=sha256(Path(MODEL_NAME)/'model.safetensors') if (Path(MODEL_NAME)/'model.safetensors').exists() else None,
    python=sys.executable,torch_version=torch.__version__,transformers_version=transformers.__version__,
    started_at_utc=START,finished_at_utc=datetime.now(timezone.utc).isoformat(),
    epochs_requested=EPOCHS,epochs_completed=trainer.state.epoch,global_step=trainer.state.global_step,
    best_dev_metric=trainer.state.best_metric,best_checkpoint=trainer.state.best_model_checkpoint,
    dev_accuracy=final_metrics['accuracy'],dev_subgroup_metrics=final_metrics,
    hyperparameters=dict(learning_rate=LR,batch_size=BATCH,warmup_steps=30,weight_decay=.01,early_stopping_patience=2,
                         dynamic_padding=True,group_by_length=True),encoding_stats=encoding_stats,
    train_script_sha256=sha256(Path(__file__)),encoding_script_sha256=sha256(BASE/'text_encoding.py'))
(MODEL_DIR/'training_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print('TRAINING_COMPLETED',str(MODEL_DIR),flush=True)
