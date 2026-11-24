"""Read bounded official archive metadata; no held-out images before code freeze."""
from pathlib import Path
import sys,json,zipfile,collections
Q=Path(__file__).resolve().parent;sys.path.insert(0,str(Q.parent/'v0611-evidence-contract'))
from remote_zip_metadata import BoundedRemoteZip
class BlockRemoteZip(BoundedRemoteZip):
    def __init__(self,url,budget=64*1024**2):
        self.cache=collections.OrderedDict();super().__init__(url,budget)
    def read(self,size=-1):
        if size<0:size=self.size-self.position
        if size>16*1024**2:raise ValueError('oversized archive entry')
        size=min(size,self.size-self.position);position=self.position;parts=[];remaining=size
        while remaining:
            start=(position//1048576)*1048576;key=start
            if key not in self.cache:
                self.seek(start);data=super().read(min(1048576,self.size-start));self.cache[key]=data
                while len(self.cache)>8:self.cache.popitem(last=False)
            data=self.cache.pop(key);self.cache[key]=data
            offset=position-start;take=min(remaining,len(data)-offset);parts.append(data[offset:offset+take]);position+=take;remaining-=take
        self.position=position;return b''.join(parts)
def main():
    dest=Q/'public-metadata';dest.mkdir(exist_ok=False)
    url='https://changedetection.net/static/dataset/shadow/bungalows.zip';remote=BlockRemoteZip(url)
    with zipfile.ZipFile(remote) as archive:
        names=archive.namelist();(dest/'entry-index.json').write_text(json.dumps(names,indent=2)+'\n');metadata={}
        for name in names:
            if Path(name).name.lower() in ('temporalroi.txt','readme','readme.txt','license','license.txt'):
                data=archive.read(name);(dest/Path(name).name).write_bytes(data);metadata[name]=data.decode(errors='replace')
    result={'official_page':'https://changedetection.net/dataset2014/','url':url,'archive_bytes':remote.size,
        'metadata_bytes_transferred':remote.transferred,'metadata':metadata,'heldout_images_not_read':True}
    (dest/'metadata.json').write_text(json.dumps(result,indent=2)+'\n');print(json.dumps(result),flush=True)
if __name__=='__main__':main()
