"""Read-only, credential-free production fingerprints for this isolated iteration."""
from pathlib import Path
import hashlib,json,sqlite3,sys,urllib.request
Q=Path(__file__).resolve().parent;W=Q.parents[1];root=W/'data'
def sha(path):
 h=hashlib.sha256()
 with Path(path).open('rb') as f:
  for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
 return h.hexdigest()
def fingerprint(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()
with urllib.request.urlopen('http://127.0.0.1:8765/api/desktop/status',timeout=8) as response:live=json.load(response)
db=sqlite3.connect('file:'+str(root/'library.sqlite3')+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
tables=[r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' AND name!='events' ORDER BY name")]
business={t:fingerprint([list(r) for r in db.execute('SELECT * FROM "'+t+'" ORDER BY rowid')]) for t in tables}
originals=[];readable=0;missing=0
for a in db.execute('SELECT id,path,bytes,sha FROM assets ORDER BY rowid'):
 row=dict(a)
 try:row.update(actual_sha=sha(a['path']),actual_bytes=Path(a['path']).stat().st_size);assert row['actual_sha']==a['sha'] and row['actual_bytes']==a['bytes'];readable+=1
 except OSError:row.update(actual_sha=None,actual_bytes=None);missing+=1
 originals.append(row)
db.close();manifest=json.loads((W/'qa/v0606-instance-surface/runtime-before.json').read_text());runtime={k:sha(W/k) for k in manifest}
result={'settings_raw_sha':sha(root/'settings.json'),'business_tables':business,'originals_paths_sizes_SHA_fingerprint':fingerprint(originals),'readable_originals':readable,'historically_missing':missing,'asset_count':len(originals),'runtime_fingerprint':fingerprint(runtime),'runtime_matches_verified_B7':runtime==manifest,'pid':live['pid'],'instance':live['instance_id'],'idle':not live['status']['busy'],'receiver_paused':not live['status']['receiver_running']}
if sys.argv[1]=='after':
 before=json.loads((Q/'preservation-before.json').read_text());result['same_as_before']=all(result[k]==v for k,v in before.items());result['changed_fields']=[k for k,v in before.items() if result[k]!=v]
path=Q/('preservation-'+sys.argv[1]+'-diagnostic.json');assert not path.exists();path.write_text(json.dumps(result,indent=2)+'\n')
print(json.dumps({k:v for k,v in result.items() if k not in ('business_tables','settings_raw_sha','runtime_fingerprint','originals_paths_sizes_SHA_fingerprint')}))
