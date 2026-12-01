"""Only read immutable public references and preserved previous study evidence."""
from pathlib import Path
import hashlib,importlib.util,json
Q=Path(__file__).resolve().parent;W=Q.parents[1];PARENT=Q.parent/'v0617-finite-background-bridges'


def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def verify():
    rows=json.loads((PARENT/'frozen-files.json').read_text())['files']
    for name,row in rows.items():
        path=W/name
        digest=hashlib.sha256(path.read_bytes()[-row['bytes']:]).hexdigest() if name in ['README.md','qa/morning-handoff.md'] else sha(path)
        assert digest==row['sha256'],'prior QA0617 modified: '+name
    spec=importlib.util.spec_from_file_location('qa0617_inherited_identity',PARENT/'verify_inputs.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return {'parent_QA0617_frozen_entries':len(rows),'inherited_original_inputs':module.verify()}
