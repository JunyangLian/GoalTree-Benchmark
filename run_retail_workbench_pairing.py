#!/usr/bin/env python
"""Teacher-rule vs baseline pairing through the GoalTree Workbench entry.

Requires a real Teacher (Ark DeepSeek) and Worker (SiliconFlow Qwen) configuration:
GOALTREE_TEACHER_BASE_URL/KEY and GOALTREE_WORKER_BASE_URL/KEY. Without it the
script writes a blocked report instead of inventing results.
"""
import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DEFAULT_CASES = ('retail_refund_paraphrase', 'retail_similar_products',
                 'retail_missing_customer', 'retail_mixed_basket',
                 'retail_policy_boundary_old', 'retail_manual_review')


def load_goal_tree(path):
    sys.path.insert(0, str(Path(path).resolve()))
    from pico.repeatable import WorkflowStore
    from pico.retail_flow import FAMILY, policy_digest
    from pico.retail_samples import POLICY_JSON
    from pico.web import Workbench
    from pico.workflow_schema import validate_workflow
    return WorkflowStore, FAMILY, policy_digest, POLICY_JSON, Workbench, validate_workflow


def missing_config():
    return [name for name in ('GOALTREE_TEACHER_BASE_URL', 'GOALTREE_TEACHER_KEY',
                              'GOALTREE_WORKER_BASE_URL', 'GOALTREE_WORKER_KEY')
            if not os.environ.get(name, '').strip()]


def score_case(verifier, case_id, root):
    expected = verifier[case_id]
    wanted = expected['rules']['after_sales_review.json']['json']['reviews']
    path = root / 'after_sales_review.json'
    actual = json.loads(path.read_text(encoding='utf-8'))['reviews'] if path.is_file() else {}
    strict = actual == wanted
    correct = sum(actual.get(key) == value for key, value in wanted.items())
    wrong_approval = sum(
        1 for key, value in actual.items()
        if value['decision'] in {'refund', 'exchange'}
        and value['decision'] != wanted.get(key, {}).get('decision'))
    correct_hold = sum(
        1 for key, value in wanted.items()
        if value['decision'] in {'hold', 'reject'}
        and actual.get(key, {}).get('decision') == value['decision']
        and actual.get(key, {}).get('reason') == value.get('reason'))
    return {'strict': strict, 'items': len(wanted), 'items_correct': correct,
            'wrong_approval': wrong_approval, 'correct_holds': correct_hold,
            'actual': actual}


def paired_inputs(case, teaching_policy):
    files = case['files']
    if json.loads(files['policy.json']) != json.loads(teaching_policy):
        raise ValueError(f"{case['id']}: policy differs from the Workbench teaching example")
    # Use the byte encoding expected by the workflow after verifying policy equivalence.
    return {**files, 'policy.json': teaching_policy}


def wait(task, timeout=300):
    with task.condition:
        if not task.condition.wait_for(lambda: task.finished is not None, timeout=timeout):
            raise TimeoutError(f'Workbench task did not finish within {timeout}s')
    return task.view()


def import_frozen(training, frozen, root):
    from pico.repeatable import checked_candidate_id

    source = Path(training) / frozen['path']
    artifact = source.read_text(encoding='utf-8')
    candidate_id = (json.loads(artifact).get('source') or {}).get('candidate_id')
    if candidate_id:
        receipt = Path('.pico/workflow_candidates') / (checked_candidate_id(candidate_id) + '.json')
        target = Path(root) / receipt
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text((Path(training) / receipt).read_text(encoding='utf-8'), encoding='utf-8')
    folder = Path(root) / '.pico/workflows' / frozen['name']
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ('v%s.json' % frozen['version'])).write_text(
        artifact, encoding='utf-8')
    (folder.parent / 'current.json').write_text(json.dumps({
        'name': frozen['name'], 'version': frozen['version'],
        'sha256': frozen['sha256'],
        'path': str((folder / ('v%s.json' % frozen['version'])).relative_to(root))}),
        encoding='utf-8')
    return {'name': frozen['name'], 'version': frozen['version'],
            'sha256': frozen['sha256']}


def run_case(workbench, workflow, inputs, verifier, case_id, timeout):
    for name, text in inputs.items():
        (workbench.root / name).write_text(text, encoding='utf-8')
    started = time.monotonic()
    job = workbench.submit({
        'prompt': '按冻结流程审核售后批次', 'policy': 'auto',
        'workflow': {'name': workflow['name'], 'version': workflow['version'],
                     'sha256': workflow['sha256']}})
    view = wait(workbench.task(job['id']), timeout)
    summary = view.get('workflow_summary') or {}
    scored = score_case(verifier, case_id, workbench.root)
    return {
        'status': view.get('status'), 'error': view.get('error'),
        'duration_ms': round((time.monotonic() - started) * 1000),
        'rules_sha256': (summary.get('rules') or {}).get('sha256'),
        'escalation': summary.get('escalation'),
        'input_tokens': summary.get('input_tokens'),
        'output_tokens': summary.get('output_tokens'),
        'roles': summary.get('roles'),
        'calls': summary.get('calls') or [],
        'trace': summary.get('trace') or [],
        'reviews': summary.get('reviews') or [],
        **scored,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--goaltree', type=Path,
                        default=ROOT.parent / 'GoalTree')
    parser.add_argument('--cases', default=','.join(DEFAULT_CASES))
    parser.add_argument('--timeout', type=int, default=300)
    default_out = ROOT / 'results' / time.strftime('retail-workbench-pairing-%Y%m%d-%H%M%S') / 'paired'
    parser.add_argument('--out', type=Path, default=default_out)
    args = parser.parse_args(argv)
    (WorkflowStore, FAMILY, policy_digest, teaching_policy, Workbench,
     validate_workflow) = load_goal_tree(args.goaltree)
    cases = json.loads((ROOT / 'repeat_data/retail_after_sales/cases.json')
                       .read_text(encoding='utf-8'))
    verifier = json.loads((ROOT / 'repeat_data/retail_after_sales/verifier.json')
                          .read_text(encoding='utf-8'))
    case_map = {case['id']: case for case in cases['cases']}
    selected = [name.strip() for name in args.cases.split(',') if name.strip()]
    if (not selected or len(set(selected)) != len(selected) or args.timeout <= 0
            or any(case_map.get(name, {}).get('split') != 'holdout' for name in selected)):
        parser.error('Supply distinct holdout case IDs and a positive timeout')
    inputs_by_case = {case_id: paired_inputs(case_map[case_id], teaching_policy) for case_id in selected}
    missing = missing_config()
    report = {'created_at': time.strftime('%Y-%m-%dT%H:%M:%S'),
              'mode': 'real Workbench pairing', 'cases': selected,
              'missing_config': missing, 'results': [], 'policy_sha256': policy_digest(teaching_policy)}
    if missing:
        report['status'] = 'blocked'
        report['reason'] = 'missing real model configuration'
    else:
        report['status'] = 'running'
        training = Path(tempfile.mkdtemp(prefix='goaltree-pairing-teacher-'))
        teacher_app = Workbench(training, workflow_offline=False,
                                harness_profile='workbench', shell_backend='host')
        try:
            started = time.monotonic()
            taught = teacher_app.teach_workflow({'family': FAMILY,
                                                 'case_id': 'retail_teach_refund'})
            report['teacher'] = taught
            report['capture_duration_ms'] = round((time.monotonic() - started) * 1000)
            if not (taught.get('acceptance') or {}).get('passed'):
                raise RuntimeError('teacher candidate did not pass admission')
            published = teacher_app.publish_candidate(taught['candidate']['id'], {
                'candidate_sha256': taught['candidate']['candidate_sha256'],
                'acceptance_sha256': taught['candidate']['acceptance_sha256']})
            report['published'] = published
            teacher_workflow = published['workflow']
            for index, case_id in enumerate(selected):
                case = case_map[case_id]
                runs = {}
                order = ('teacher', 'baseline') if index % 2 == 0 else ('baseline', 'teacher')
                for label in order:
                    root = Path(tempfile.mkdtemp(prefix='goaltree-pairing-%s-%s-'
                                                 % (case_id, label)))
                    app = Workbench(root, workflow_offline=False,
                                    harness_profile='workbench', shell_backend='host')
                    if label == 'teacher':
                        workflow = import_frozen(training, teacher_workflow, root)
                    else:
                        workflow = WorkflowStore(root).freeze(validate_workflow({
                            'name': 'baseline-retail-rules', 'family': FAMILY,
                            'steps': ['Extract', 'Decide'],
                            'parameters': ['Orders', 'Messages'],
                            'outputs': ['after_sales_review.json'],
                            'checks': ['Policy digest'], 'escalations': ['invalid'],
                            'executable': {
                                'kind': FAMILY, 'version': 1,
                                'policy_sha256': report['policy_sha256'],
                                'extraction_version': 'messages-v1',
                                'steps': ['extract'], 'escalations': ['invalid'],
                            }}))
                    try:
                        runs[label] = run_case(app, workflow, inputs_by_case[case_id], verifier,
                                               case_id, args.timeout)
                    except Exception as exc:  # noqa: BLE001 - keep connection failures
                        runs[label] = {'status': 'runner_error',
                                       'error': str(exc)[:300]}
                report['results'].append({'case': case_id, 'axis': case.get('axis'), 'order': order,
                                          'teacher': runs['teacher'],
                                          'baseline': runs['baseline']})
                print(json.dumps({'case': case_id, 'teacher': runs['teacher'].get('status'),
                                  'baseline': runs['baseline'].get('status')}), flush=True)
        except Exception as exc:  # noqa: BLE001 - the report must retain the failure
            report['status'] = 'blocked' if report.get('teacher', {}).get('status') == 'blocked' else 'failed'
            report['error'] = str(exc)[:500]
        else:
            report['status'] = 'completed'
    args.out.parent.mkdir(parents=True, exist_ok=True)
    (args.out.with_suffix('.json')).write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    lines = ['# 售后教师规则配对报告', '', f"状态：**{report['status']}**", '',
             f"生成时间：{report['created_at']}", '']
    if missing:
        lines += ['真实模型配置缺失，未发起任何请求：', '']
        lines += ['- ' + name for name in missing]
        lines += ['', '设置以上环境变量后重新运行本脚本即可生成配对结果。']
    else:
        if report.get('error'):
            lines += ['失败原因：' + report['error'], '']
        lines += ['| 样本 | 轴 | 组 | 严格通过 | 条目 | 误批准 | 正确暂缓 | 升级 | Token |',
                  '| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |']
        for row in report['results']:
            for label, key in (('教师规则', 'teacher'), ('基础规则', 'baseline')):
                item = row[key]
                lines.append('| %s | %s | %s | %s | %s/%s | %s | %s | %s | %s |' % (
                    row['case'], row.get('axis') or '', label,
                    item.get('strict'), item.get('items_correct'), item.get('items'),
                    item.get('wrong_approval'), item.get('correct_holds'),
                    (item.get('escalation') or {}).get('used'),
                    (item.get('input_tokens'), item.get('output_tokens'))))
    (args.out.with_suffix('.md')).write_text('\n'.join(lines) + '\n', encoding='utf-8')
    print(json.dumps({'status': report['status'], 'missing': missing,
                      'out': str(args.out.with_suffix('.md'))}, ensure_ascii=False))
    return 2 if missing else 0 if report['status'] == 'completed' else 1


if __name__ == '__main__':
    raise SystemExit(main())
