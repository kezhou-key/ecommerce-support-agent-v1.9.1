"""Keep training length buckets while guaranteeing ordered local evaluation."""
from torch.utils.data import SequentialSampler
from transformers import Trainer

class OrderedEvaluationTrainer(Trainer):
    def _get_eval_sampler(self,eval_dataset):
        if self.args.world_size!=1:
            raise ValueError('当前按样本顺序统计子集的训练入口仅支持单进程评估')
        return SequentialSampler(eval_dataset)
