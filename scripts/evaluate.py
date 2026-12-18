#!/usr/bin/env python3
"""Run the bundled regression suite through the live API; save measured results."""

import argparse
import json
from pathlib import Path
import statistics
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default='http://127.0.0.1:8000')
    parser.add_argument('--mode', choices=['demo', 'model'], default='demo')
    parser.add_argument('--repetitions', type=int, default=1)
    parser.add_argument('--output', type=Path, default=Path('artifacts/evaluation.json'))
    args = parser.parse_args()
    if not 1 <= args.repetitions <= 20:
        parser.error('--repetitions must be between 1 and 20')

    def api(path, body=None):
        data = json.dumps(body).encode() if body is not None else None
        req = Request(args.base_url.rstrip('/') + path, data=data,
                      headers={'Content-Type': 'application/json'})
        with urlopen(req, timeout=15) as response:
            return json.load(response)

    results = []
    started = time.monotonic()
    try:
        scenarios = api('/api/scenarios')
        for repetition in range(args.repetitions):
            for scenario in scenarios:
                run = api('/api/investigations', {'scenario': scenario['id'], 'mode': args.mode})
                deadline = time.monotonic() + 240
                while run['status'] in ('queued', 'running'):
                    if time.monotonic() > deadline:
                        api(f"/api/investigations/{run['id']}/cancel", {})
                        raise TimeoutError(f"Run {run['id']} exceeded evaluation timeout")
                    time.sleep(0.3)
                    run = api(f"/api/investigations/{run['id']}")
                # Success must include an actual patch and before/after test artifacts.
                passed = (run['status'] == 'succeeded' and bool(run.get('patch'))
                          and bool(run.get('tests_before')) and bool(run.get('tests_after')))
                results.append({
                    'id': run['id'], 'scenario': scenario['id'], 'repetition': repetition + 1,
                    'mode': args.mode, 'status': run['status'], 'verified': passed,
                    'metrics': run.get('metrics', {}), 'diagnosis': run.get('diagnosis', ''),
                })
                print(f"{'PASS' if passed else 'FAIL'} {scenario['id']} ({run['id']})", flush=True)
    except (HTTPError, URLError, TimeoutError) as exc:
        parser.exit(1, f'Evaluation stopped: {exc}\n')

    durations = [r['metrics'].get('duration_seconds', 0) or 0 for r in results]
    report = {
        'mode': args.mode,
        'note': ('Known deterministic fixtures; this measures plumbing, not AI repair accuracy.'
                 if args.mode == 'demo' else 'Small fixture suite; not a general coding benchmark.'),
        'total': len(results), 'verified': sum(r['verified'] for r in results),
        'mean_duration_seconds': round(statistics.mean(durations), 3) if durations else 0,
        'evaluation_wall_seconds': round(time.monotonic() - started, 3), 'results': results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n')
    print(f"\n{report['verified']}/{report['total']} verified. Report: {args.output}")
    raise SystemExit(0 if all(r['verified'] for r in results) else 1)


if __name__ == '__main__':
    main()
