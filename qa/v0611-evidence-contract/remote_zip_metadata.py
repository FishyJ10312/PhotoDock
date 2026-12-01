"""Read selected official ZIP entries without fetching a multi-GB archive."""
import io,json,sys,urllib.request,zipfile,hashlib
from pathlib import Path

class BoundedRemoteZip(io.RawIOBase):
    def __init__(self,url,budget=128*1024*1024):
        self.url=url;self.budget=budget;self.transferred=0;self.requests=[];self.position=0
        req=urllib.request.Request(url,headers={'Range':'bytes=0-0','Accept-Encoding':'identity'})
        with urllib.request.urlopen(req,timeout=25) as r:
            if r.status!=206:raise ValueError('Server ignored Range; full archive was not read')
            header=r.headers.get('Content-Range','');self.size=int(header.rsplit('/',1)[1]);data=r.read(2)
            if len(data)!=1:raise ValueError('Unexpected range response')
            self.transferred+=1
    def seekable(self):return True
    def readable(self):return True
    def tell(self):return self.position
    def seek(self,offset,whence=0):
        pos=offset if whence==0 else self.position+offset if whence==1 else self.size+offset
        if not 0<=pos<=self.size:raise ValueError('Out-of-archive seek')
        self.position=pos;return pos
    def read(self,size=-1):
        if size<0:size=self.size-self.position
        size=min(size,self.size-self.position)
        if size==0:return b''
        if size>16*1024*1024 or self.transferred+size>self.budget:raise ValueError('Bounded archive transfer limit reached')
        start=self.position;end=start+size-1
        request=urllib.request.Request(self.url,headers={'Range':f'bytes={start}-{end}','Accept-Encoding':'identity'})
        with urllib.request.urlopen(request,timeout=25) as r:
            if r.status!=206 or r.headers.get('Content-Range')!=f'bytes {start}-{end}/{self.size}':raise ValueError('Range not honoured exactly; no full download')
            data=r.read(size+1)
        if len(data)!=size:raise ValueError('Truncated range response')
        self.position+=size;self.transferred+=size;self.requests.append([start,end]);return data

def main():
    q=Path(__file__).resolve().parent;dest=q/'davis-metadata';dest.mkdir(exist_ok=False)
    url='https://data.vision.ee.ethz.ch/csergi/share/davis/DAVIS-2017-trainval-Full-Resolution.zip'
    remote=BoundedRemoteZip(url)
    with zipfile.ZipFile(remote) as z:
        names=z.namelist();(dest/'entry-index.json').write_text(json.dumps(names,indent=2)+'\n');metadata=[]
        for name in names:
            if Path(name).name.lower() in ['readme.md','sources.md','license','license.txt','license.md']:
                data=z.read(name);target=dest/(str(len(metadata))+'-'+Path(name).name);target.write_bytes(data);metadata.append({'archive_entry':name,'local_file':target.name,'sha256':hashlib.sha256(data).hexdigest()})
        report={'official_page':'https://davischallenge.org/davis2017/code.html','archive_url':url,'archive_size_bytes':remote.size,'transferred_bytes':remote.transferred,'metadata':metadata,'stroller_entries':sum('/stroller/' in v for v in names),'bike_entries':sum('/bike-packing/' in v for v in names),'images_not_downloaded':True,'dataset_not_accepted_for_distribution_or_training':True}
    (dest/'result.json').write_text(json.dumps(report,indent=2)+'\n');print(json.dumps(report,indent=2))

if __name__=='__main__':main()
