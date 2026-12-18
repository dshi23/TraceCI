#!/usr/bin/env python3
"""Evaluate a running local TraceCI instance. Use the dashboard for OAuth sessions."""
import argparse
import json
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    parser.add_argument('--mode', choices=['demo','model'], default='demo')
    parser.add_argument('--confirm-cost', action='store_true', help='Approve billable provider requests')
    parser.add_argument('--repetitions', type=int, default=1)
    parser.add_argument('--output', type=Path)
    args = parser.parse_args()
    if not 1 <= args.repetitions <= 20:
        parser.error('Choose 1 to 20 repetitions.')
    if args.mode == 'model' and not args.confirm_cost:
        parser.error('Model evaluation requires --confirm-cost.')

    def api(suffix='', payload=None):
        data = json.dumps(payload).encode() if payload else None
        req = Request(args.base_url.rstrip('/') + '/api/evaluations' + suffix,
                      data=data, headers={'Content-Type':'application/json'})
        with urlopen(req, timeout=15) as response:
            return json.load(response)

    batches = []
    output = args.output or Path('artifacts') / (args.mode + '-evaluation.json')
    try:
        for _ in range(args.repetitions):
            batch = api(payload={'mode':args.mode,'confirm_cost':args.confirm_cost})
            print('Started batch', batch['id'], flush=True)
            deadline = time.monotonic() + 900
            while not batch['complete']:
                if time.monotonic() > deadline:
                    raise TimeoutError('Polling timed out. Check the dashboard for active jobs.')
                time.sleep(.5)
                batch = api('/' + batch['id'])
            batches.append(batch)
            print(f"{batch['model']}: {batch['verified']}/{batch['total']} verified, "
                  f"{batch['visible_only']} failed held-out verification", flush=True)
            report = {'mode':args.mode, 'total':sum(b['total'] for b in batches),
                      'verified':sum(b['verified'] for b in batches), 'batches':batches}
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(report, indent=2) + '\n')
    except HTTPError as exc:
        parser.exit(1, f'HTTP {exc.code}: {exc.read(256).decode(errors="replace")}\n')
    except (URLError, TimeoutError) as exc:
        parser.exit(1, f'Evaluation stopped: {exc}\n')
    print('Report:', output)
    raise SystemExit(0 if report['verified'] == report['total'] else 1)


if __name__ == '__main__':
    main()
