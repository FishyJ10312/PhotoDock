"""Prepend the current handoff, retaining all existing bytes exactly."""
from pathlib import Path
import hashlib, json, os
Q = Path(__file__).resolve().parent; W = Q.parents[1]
report = []
for target, prefix in [(W / 'README.md', Q / 'README-prefix.md'),
                       (W / 'qa/morning-handoff.md', Q / 'handoff-prefix.md')]:
    old = target.read_bytes(); addition = prefix.read_bytes()
    assert not old.startswith(addition), 'Do not duplicate this iteration'
    temporary = target.with_name(target.name + '.qa0613-write')
    assert not temporary.exists()
    temporary.write_bytes(addition + old)
    assert target.read_bytes() == old, 'Concurrent edit: retain both instead of replacing'
    os.replace(temporary, target)
    current = target.read_bytes(); assert current[len(addition):] == old
    report.append({'path': str(target.relative_to(W)), 'prior_bytes': len(old),
                   'prior_sha256': hashlib.sha256(old).hexdigest(),
                   'current_bytes': len(current), 'old_body_retained_byte_for_byte': True})
path = Q / 'documentation-preservation.json'; assert not path.exists()
path.write_text(json.dumps(report, indent=2) + '\n')
print(json.dumps(report, indent=2))
