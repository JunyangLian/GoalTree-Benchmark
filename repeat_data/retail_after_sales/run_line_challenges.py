"""Run the duplicate-order-line challenge set against the verified retail flow."""

import argparse
import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import repeat_benchmark as benchmark  # noqa: E402

FAMILY = 'retail_after_sales'
ARTIFACT = 'after_sales_review.json'
FIXTURE = Path(__file__).with_name('line_resolution_challenges.json')


def inputs_and_expected(fixture, scenario, policy_files):
    source = {line['line_no']: line for line in [*fixture['real_lines'], fixture['synthetic_companion_line']]}
    order_id = fixture['order_id']
    version = fixture['policy_version']
    order = {'order_id': order_id, 'order_time': fixture['order_time'], 'customer': 'C-CHALLENGE',
             'lines': [source[line_no] for line_no in scenario['rows']]}
    message = {'message_id': 'M1', 'order_id': order_id, 'customer': 'C-CHALLENGE',
               'received_time': fixture['received_time'], 'text': scenario['message']}
    if 'order_line_no' in scenario:
        message['order_line_no'] = scenario['order_line_no']
    files = {**policy_files, 'orders.json': json.dumps({'orders': [order]}),
             'messages.json': json.dumps({'messages': [message]}), 'cancellations.json': '{"cancellations": []}'}
    reviews = {}
    for sku, outcome in scenario['expected'].items():
        fields = dict(outcome)
        sources = [f'orders.json:{order_id}:{line_no}' for line_no in fields.pop('evidence_lines')]
        reviews[f'M1#{sku}'] = {'order_id': order_id, 'sku': sku, **fields, 'policy_version': version,
                               'evidence': sorted(['messages.json:M1', *sources, f'policy.json:{version}'])}
    return files, {'status': 'completed', 'rules': {ARTIFACT: {'json': {'reviews': reviews}}}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--frozen-from', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--timeout', type=int, default=240)
    parser.add_argument('--adapter', nargs=argparse.REMAINDER, required=True)
    args = parser.parse_args()
    if args.timeout <= 0 or not args.adapter:
        parser.error('Supply a positive timeout and adapter command')

    selection = benchmark.load_families()[FAMILY]
    family, cases, _ = selection
    workflow = benchmark.load_frozen(args.frozen_from, [selection])[FAMILY]
    policy_files = {key: value for key, value in cases[family['demonstration']]['files'].items()
                    if key in ('policy.json', 'policy.txt')}
    fixture = benchmark.load(FIXTURE)
    args.out.mkdir(parents=True, exist_ok=False)
    rows = []
    with (args.out / 'runs.jsonl').open('x', encoding='utf-8') as stream:
        for scenario in fixture['cases']:
            files, expected = inputs_and_expected(fixture, scenario, policy_files)
            case = {'id': scenario['id'], 'kind': 'order_line_resolution', 'files': files}
            row, _ = benchmark.trial(family, case, expected, stage='execute', mode='reuse',
                                     workflow=workflow, command=args.adapter, timeout=args.timeout)
            print(f"{'PASS' if row['passed'] else 'FAIL'} {case['id']}", flush=True)
            stream.write(json.dumps(row, ensure_ascii=False) + '\n')
            stream.flush()
            rows.append(row)
    passed = sum(row['passed'] for row in rows)
    benchmark.save_json(args.out / 'summary.json', {
        'family': FAMILY, 'fixture_sha256': benchmark.sha(FIXTURE.read_bytes()),
        'workflow_sha256': benchmark.sha(benchmark.encode(workflow)), 'planned': len(rows), 'passed': passed,
        'mean_task_score': round(sum(row['grade']['score'] for row in rows) / len(rows), 2),
    })
    return 0 if passed == len(rows) else 1


if __name__ == '__main__':
    sys.exit(main())
