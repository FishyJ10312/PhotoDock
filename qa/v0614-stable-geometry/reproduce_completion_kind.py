"""A source-only completion must not authorize stale full-scene payloads."""
from pathlib import Path
import argparse, json, subprocess, sys
Q = Path(__file__).resolve().parent
parser = argparse.ArgumentParser(); parser.add_argument('--output', required=True)
args = parser.parse_args(); dest = Q / args.output; assert not dest.exists()
good = Q / 'verified-transport/b'; fixture = Q / 'completion-kind-fixture'
record = json.loads((good / 'result.json').read_text()); record.update(only_source=21, payload_files={})
if not fixture.exists():
    fixture.mkdir()
    for name in ['pixels.npy', 'eligible.npy', 'required.npy']:
        (fixture / name).symlink_to(good / name)
    (fixture / 'result.json').write_text(json.dumps(record, indent=2) + '\n')
else:
    assert json.loads((fixture / 'result.json').read_text()) == record
run = subprocess.run([sys.executable, str(Q / 'evaluate_actual_sampling.py'), '--transport', str(fixture), '--output', str(dest)], capture_output=True, text=True)
print(run.stdout, end=''); print(run.stderr, end=''); print('child_exit', run.returncode, flush=True)
assert run.returncode == 1 and 'incomplete or wrong-kind transport completion' in run.stderr, 'Source-only completion incorrectly reaches whole-scene colour/joint processing'
