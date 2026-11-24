"""Mandatory identity chain: original public inputs and every prior experiment."""
from pathlib import Path
import hashlib, importlib.util, json
Q=Path(__file__).resolve().parent;W=Q.parents[1];PARENT=Q.parent/'v0616-visible-background-surfaces'


def sha(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


def verify():
    records=json.loads((PARENT/'frozen-files.json').read_text())['files']
    for name,record in records.items():
        path=W/name
        if name in ['README.md','qa/morning-handoff.md']:
            data=path.read_bytes()[-record['bytes']:];digest=hashlib.sha256(data).hexdigest()
            assert len(data)==record['bytes']
        else:digest=sha(path)
        assert digest==record['sha256'],'prior QA0616 changed: '+name
    spec=importlib.util.spec_from_file_location('qa0616_parent_identity',PARENT/'verify_parent.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return {'parent_QA0616_frozen_entries':len(records),'inherited_original_input_identity':module.verify()}
