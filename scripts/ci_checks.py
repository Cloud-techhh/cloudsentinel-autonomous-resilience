"""Offline release evidence checks. Never publish, mutate or refresh fixtures."""
import hashlib
import argparse
from tests import synthetic_legacy as fixture
import json
from pathlib import Path

from scripts.compare_detection import score
from scripts.evaluate_warnings import evaluate
from control_plane.audit.epoch import legacy, decode, verify_chain

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return json.loads((ROOT / path).read_bytes())


def require(ok, message):
    if not ok:
        raise ValueError(message)


def checks(private=False):
    for line in (ROOT / 'reports/hardening/original.sha256').read_text().splitlines():
        expected, path = line.split()
        require(hashlib.sha256((ROOT/path).read_bytes()).hexdigest() == expected, 'benchmark changed')
    for filename, run in [('held-out',score),('hardened',evaluate)]:
        reference=read(f'reports/hardening/{filename}.json')
        actual=run()
        require([(i['kind'],i['actualLeadSeconds']) for i in actual['cases']] ==
                [(i['kind'],i['actualLeadSeconds']) for i in reference['cases']], 'scenario drift')
        for metric in ['tp','tn']:
            require(actual[metric]>=reference[metric], f'{filename} regression in {metric}')
        for metric in ['fp','fn','abstained']:
            require(actual[metric]<=reference[metric], f'{filename} regression in {metric}')
        print(filename, {k:actual[k] for k in ['tp','tn','fp','fn','abstained']})
    result=read('observability/local-recovery-result.json')
    require(result['result']=='passed' and result['final_ready_replicas']==2 and
            0<=result['actual_rto']<=result['target_rto']<=60 and
            result['failed_requests']==0 and result['attempted_requests']>0, 'local recovery regression')
    require(read('terraform/drill-prep/window.json')['started']==0, 'DR window must be inactive')
    fixture.validate(fixture.RAW.read_bytes())
    if private:
        raw = (ROOT/'reports/audit-v2/legacy-results.json').read_bytes()
        require(raw == (ROOT/'reports/healing/deployed/live/results.json').read_bytes(), 'custody mismatch')
        legacy(raw)
    trust=read('reports/audit-v2/fixture-trust.json')
    verify_chain(read('reports/audit-v2/fixture-records.json'),trust['keys'],
                 trust['checkpoint'],decode(trust['authority']))
    print('Recovery, inactive DR and offline audit gates passed')


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument("--private-custody", action="store_true", help="Require original protected archives")
    checks(private=parser.parse_args().private_custody)
