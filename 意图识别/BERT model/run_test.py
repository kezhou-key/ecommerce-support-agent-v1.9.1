"""First-class test entry: preflight + BERT evaluation + dated numbered report.

python run_test.py
python run_test.py --model-dir "实际模型目录"
python run_test.py --threshold-config threshold_config.json
"""
import argparse
import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from data_utils import sha256
from reporting import now_local, reserve_report
from validate_data import validate

BASE_DIR=Path(__file__).resolve().parent

def preflight(model_dir):
    model_dir=Path(model_dir)
    files=sorted(str(p.relative_to(model_dir)) for p in model_dir.rglob('*') if p.is_file()) if model_dir.is_dir() else []
    weights=[p for p in model_dir.glob('*.safetensors')]+[p for p in model_dir.glob('pytorch_model*.bin')]
    requirements={'模型目录存在':model_dir.is_dir(),
                  '模型权重':bool(weights),'模型配置config.json':(model_dir/'config.json').is_file(),
                  '标签映射label_map.json':(model_dir/'label_map.json').is_file(),
                  '分词词表或tokenizer.json':(model_dir/'vocab.txt').is_file() or (model_dir/'tokenizer.json').is_file(),
                  '当前Python可发现torch':importlib.util.find_spec('torch') is not None,
                  '当前Python可发现transformers':importlib.util.find_spec('transformers') is not None}
    return dict(requirements=requirements,passed=all(requirements.values()),model_dir=str(model_dir),
                model_file_count=len(files),model_files=files,python=sys.executable,python_version=sys.version)

def write_failure(path,attempt,evidence,error,status='前置检查未通过，BERT推理未启动'):
    checks=evidence.get('preflight',{}).get('requirements',{})
    data=evidence.get('data_validation')
    text=['# BERT意图模型测试报告','',f'> 日期：{now_local().strftime("%Y-%m-%d")}｜当日第{attempt:02d}次测试尝试｜结束时间：{now_local().isoformat(timespec="seconds")}',
          '',f'**测试状态：{status}。**', '', '## 本次范围','',
          '- 目标：指定BERT模型的首次测试；未回退为关键词规则，也未自动训练替代模型。',
          '- 数据：V2六类分类测试450条（常规300、边界100、鲁棒50）；另有50条系统场景，需接入系统预测后单独评估。',
          '- 本报告记录一次测试尝试。前置检查失败不代表已获得模型分类质量结果。',
          '', '## 检查结果','', '| 检查项 | 结果 |','|---|---|']
    text += [f'| {name} | {"通过" if ok else "未通过"} |' for name,ok in checks.items()]
    text += [f'| 数据结构、分组隔离、哈希及镜像一致性 | {"通过" if data else "未通过或未执行"} |',
             '',f'模型目录：`{evidence.get("preflight",{}).get("model_dir","未检查")}`',
             f'模型目录文件数：{evidence.get("preflight",{}).get("model_file_count","未检查")}。',
             f'当前Python：`{sys.executable}`','',f'错误记录：{error}',
             '', '## 质量指标','', '| 指标 | 本次结果 |','|---|---|']
    text += [f'| {metric} | 未测，不填0 |' for metric in ['Accuracy / Macro-F1','各意图Precision / Recall / F1','Top-2 / Top-3','人工漏转率 / 误转率','置信度校准 / 自动覆盖率','50条系统场景']]
    text += ['', '## 恢复测试所需条件','',
             '1. 将微调完成的BERT权重、config.json、label_map.json和分词文件放入模型目录，或使用`--model-dir`指定实际目录。',
             '2. 在准备执行测试的Python环境安装torch与transformers；若需重新训练，再安装requirements.txt中的完整训练依赖。',
             '3. 确认模型使用V2标签口径。若原模型按V1标签训练，应先保留其版本，再用统一口径的数据重新训练或明确报告版本差异。',
             '4. 执行`python run_test.py`，新报告自动递增编号；若要使用阈值门禁，先在dev选择并锁定阈值。',
             '', '## 可追溯信息','',f'分类测试集SHA256：`{evidence.get("test_sha256","未读取")}`',
             f'开始时间：{evidence.get("started_at","未记录")}。',
             '同名JSON保存环境检查、数据检查与执行证据；历史报告不会被新测试覆盖。','']
    path.write_text('\n'.join(text),encoding='utf-8')

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model-dir',type=Path,default=BASE_DIR/'model')
    parser.add_argument('--report-dir',type=Path,default=BASE_DIR.parent/'测试报告')
    parser.add_argument('--threshold-config',type=Path)
    parser.add_argument('--system-predictions',type=Path)
    args=parser.parse_args()
    report,attempt=reserve_report(args.report_dir)
    evidence=dict(started_at=now_local().isoformat(timespec='seconds'),attempt=attempt,
                  status='running',model_dir=str(args.model_dir),report=str(report))
    exit_code=2
    try:
        evidence['preflight']=preflight(args.model_dir)
        evidence['data_validation']=validate(BASE_DIR)
        evidence['test_sha256']=sha256(BASE_DIR.parent/'intent_test.md')
        if not evidence['preflight']['passed']:
            missing=[key for key,ok in evidence['preflight']['requirements'].items() if not ok]
            evidence.update(status='blocked_preflight',error='；'.join(missing))
            write_failure(report,attempt,evidence,evidence['error'])
        else:
            command=[sys.executable,str(BASE_DIR/'evaluate.py'),'--model-dir',str(args.model_dir),'--output',str(report)]
            if args.threshold_config:
                command += ['--threshold-config',str(args.threshold_config)]
            if args.system_predictions:
                command += ['--system-predictions',str(args.system_predictions)]
            result=subprocess.run(command,capture_output=True,encoding='utf-8',errors='replace')
            evidence.update(command=command,returncode=result.returncode,stdout=result.stdout,stderr=result.stderr)
            exit_code=result.returncode
            if result.returncode:
                evidence.update(status='failed_execution',error=result.stderr[-6000:] or result.stdout[-6000:])
                write_failure(report,attempt,evidence,evidence['error'],status='执行失败，未完成全部推理')
            else:
                evidence['status']='evaluated'
                body=report.read_text(encoding='utf-8')
                report.write_text(f'> 测试日期：{now_local().strftime("%Y-%m-%d")}｜当日第{attempt:02d}次测试\n\n'+body,encoding='utf-8')
    except Exception as error:
        evidence.update(status='failed_validation_or_preflight',error=f'{type(error).__name__}: {error}')
        write_failure(report,attempt,evidence,evidence['error'],status='数据或前置检查失败，未完成模型测试')
    evidence['finished_at']=now_local().isoformat(timespec='seconds')
    report.with_suffix('.run.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(f'status={evidence["status"]}; report={report}')
    return exit_code

if __name__=='__main__':
    raise SystemExit(main())
