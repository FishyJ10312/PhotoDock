"""Exact anonymous ZIP-member ranges, bounded bytes, CRC and SHA verified."""
from pathlib import Path
import json,struct,urllib.request,zlib,hashlib,time,datetime
Q=Path(__file__).resolve().parent;out=Q/'public-data/spring-first-pair';out.mkdir(parents=True,exist_ok=False)
members=[{'archive':'https://darus.uni-stuttgart.de/api/access/datafile/199097','archive_bytes':13361546687,'offset':0,'entry':'spring/train/0001/frame_left/frame_left_0001.png','output':'frames/0001.png'},
 {'archive':'https://darus.uni-stuttgart.de/api/access/datafile/199097','archive_bytes':13361546687,'offset':3627461,'entry':'spring/train/0001/frame_left/frame_left_0002.png','output':'frames/0002.png'},
 {'archive':'https://darus.uni-stuttgart.de/api/access/datafile/199011','archive_bytes':47214992751,'offset':0,'entry':'spring/train/0001/flow_FW_left/flow_FW_left_0001.flo5','output':'evaluation-only/forward.flo5'}]
(out/'selection-before-members.json').write_text(json.dumps({'utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'members':members,'selection':'first scene0001, first consecutive left pair0001->0002, before pixels or GT decode or scores','license':'CC BY4.0 owner DARUS3376 metadata','rendered_not_real_photo':True,'maximum_total_network_bytes':32*1024**2},indent=2)+'\n')
network=0;requests=[];start=time.monotonic()
def get(url,begin,size,total):
    global network
    assert size<=16*1024**2 and network+size<=32*1024**2 and time.monotonic()-start<240
    end=begin+size-1;req=urllib.request.Request(url,headers={'Range':f'bytes={begin}-{end}','Accept-Encoding':'identity','User-Agent':'PhotoDock-local-research/0.4'})
    with urllib.request.urlopen(req,timeout=45) as r:
        if r.status!=206 or r.headers.get('Content-Range')!=f'bytes {begin}-{end}/{total}':raise RuntimeError('Exact Range not honoured; full archive not read')
        data=r.read(size+1)
    assert len(data)==size;network+=len(data);requests.append({'canonical_url':url,'range':[begin,end],'bytes':len(data)});return data
rows=[]
for m in members:
    head=get(m['archive'],m['offset'],30,m['archive_bytes']);sig,version,flags,method,mt,md,crc,compressed,uncompressed,nlen,extra=struct.unpack('<IHHHHHIIIHH',head)
    assert sig==0x04034b50 and not flags&8 and method in [0,8] and compressed<=16*1024**2 and uncompressed<=16*1024**2
    metadata=get(m['archive'],m['offset']+30,nlen+extra,m['archive_bytes']);name=metadata[:nlen].decode();assert name==m['entry']
    packed=get(m['archive'],m['offset']+30+nlen+extra,compressed,m['archive_bytes']);raw=zlib.decompress(packed,-15) if method==8 else packed
    assert len(raw)==uncompressed and zlib.crc32(raw)&0xffffffff==crc
    dest=out/m['output'];dest.parent.mkdir(exist_ok=True);dest.write_bytes(raw);dest.chmod(0o444)
    rows.append({**m,'path':str(dest.relative_to(Q)),'compressed_bytes':compressed,'bytes':len(raw),'CRC32':f'{crc:08x}','SHA256':hashlib.sha256(raw).hexdigest(),'pixels_or_flow_values_not_decoded':True});print(name,len(raw),flush=True)
(out/'download-manifest.json').write_text(json.dumps({'records':rows,'network_bytes':network,'requests':requests,'seconds':time.monotonic()-start,'whole_archives_downloaded':False,'all_members_CRC_SHA_verified':True,'private_media_or_credentials_sent':False},indent=2)+'\n')
print('Bounded sample complete:',network,'network bytes',flush=True)
