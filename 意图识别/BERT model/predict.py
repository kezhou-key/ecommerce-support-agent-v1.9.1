"""Version-aware BERT prediction using the same encoding as training."""
import json
import sys
from pathlib import Path
from data_utils import LABELS
from text_encoding import encode_text,load_policy

BASE_DIR=Path(__file__).resolve().parent

class IntentClassifier:
    def __init__(self,model_dir=None):
        model_dir=Path(model_dir) if model_dir is not None else BASE_DIR/'model'
        weights=list(model_dir.glob('*.safetensors'))+list(model_dir.glob('pytorch_model*.bin'))
        if not weights or not (model_dir/'label_map.json').is_file():
            raise FileNotFoundError(f'未找到完整模型：{model_dir}')
        import torch
        from transformers import BertTokenizer,BertForSequenceClassification
        self.torch=torch
        torch.set_num_threads(min(8,torch.get_num_threads()))
        self.tokenizer=BertTokenizer.from_pretrained(model_dir,local_files_only=True)
        self.model=BertForSequenceClassification.from_pretrained(model_dir,local_files_only=True)
        self.model.eval()
        self.policy=load_policy(model_dir)
        if self.policy['max_length']>self.model.config.max_position_embeddings:
            raise ValueError('输入策略长度超过模型位置编码容量')
        mapping=json.loads((model_dir/'label_map.json').read_text(encoding='utf-8'))
        self.id2label={int(k):v for k,v in mapping['id2label'].items()}
        self.label2id=mapping['label2id']
        if set(self.id2label.values())!=set(LABELS) or set(self.id2label)!=set(range(6)) or self.model.config.num_labels!=6:
            raise ValueError('模型标签映射与六类体系不一致')
        if self.label2id!={v:k for k,v in self.id2label.items()}:
            raise ValueError('标签正反映射不一致')

    def predict(self,text):
        features,info=encode_text(self.tokenizer,text,self.policy)
        enc=self.tokenizer.pad([features],return_tensors='pt')
        with self.torch.inference_mode():
            probs=self.model(**enc).logits.softmax(dim=-1)[0].cpu().tolist()
        indices=sorted(range(6),key=lambda i:-probs[i])
        return dict(text=text,intent=self.id2label[indices[0]],confidence=probs[indices[0]],
                    top3=[dict(intent=self.id2label[i],score=probs[i]) for i in indices[:3]],
                    probabilities={self.id2label[i]:p for i,p in enumerate(probs)},
                    input_policy=self.policy,**info)

    def predict_batch(self,texts):
        return [self.predict(text) for text in texts]

if __name__=='__main__':
    classifier=IntentClassifier()
    if len(sys.argv)>1:
        print(json.dumps(classifier.predict(' '.join(sys.argv[1:])),ensure_ascii=False,indent=2))
    else:
        while True:
            try:
                text=input('输入（quit退出）：').strip()
            except (EOFError,KeyboardInterrupt):
                break
            if text.lower()=='quit':
                break
            if text:
                print(json.dumps(classifier.predict(text),ensure_ascii=False))
