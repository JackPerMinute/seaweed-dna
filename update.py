import datetime as dt,json,os,re,time,sys
from pathlib import Path
from urllib.request import urlopen
from urllib.parse import urlencode
from xml.etree import ElementTree as ET

controls='PQ855626 PQ855625 PQ855624 PQ855623 PQ855622 PV053169'.split()
def request(endpoint,**params):
    time.sleep(.41)
    url='https://eutils.ncbi.nlm.nih.gov/entrez/eutils/'+endpoint+'.fcgi?'+urlencode(dict(db='nuccore',tool='marine_algae_pilot',**params))
    with urlopen(url,timeout=35) as f:return f.read().decode()

def search(name):
    term=f'"{name}"[Organism:noexp] AND rbcL[Gene Name] AND 500:3000[SLEN]'
    result=json.loads(request('esearch',term=term,retmax=3,retmode='json',idtype='acc'))['esearchresult']
    if not result['idlist'] or result.get('errorlist'):raise ValueError(name)
    return [a.split('.')[0] for a in result['idlist']]

def fasta(s):
    out={}
    for rec in s.strip().split('>lcl|')[1:]:
        header,*lines=rec.splitlines()
        key=header.split('_cds_')[0]
        seq=''.join(lines).upper()
        if not re.fullmatch('[ACGTRYSWKMBDHVN]+',seq):raise ValueError(key)
        out.setdefault(key,[]).append(('>lcl|'+header,seq))
    return out

def fetch(ids):
    arg=dict(id=','.join(ids))
    xml=ET.fromstring(request('efetch',rettype='gb',retmode='xml',**arg))
    cds=fasta(request('efetch',rettype='fasta_cds_na',retmode='text',**arg))
    out={}
    for x in xml.findall('GBSeq'):
        acc=x.findtext('GBSeq_accession-version')
        base=acc.split('.')[0]
        candidates=[]
        for h,s in cds.get(acc,[]):
            fields=dict(re.findall(r'\[(\w+)=([^\]]+)\]',h))
            gene=fields.get('gene','')
            if gene.lower()=='rbcl' or (not gene and 'ribulose' in fields.get('protein','').lower() and 'large subunit' in h.lower()):
                candidates.append((h,s,gene))
        if len(candidates)!=1:raise ValueError((acc,len(candidates)))
        h,s,gene=candidates[0]
        name=x.findtext('GBSeq_organism')
        tax=x.findtext('GBSeq_taxonomy')
        if not name or not tax or not '.' in acc:raise ValueError('metadata')
        out[base]=dict(acc=acc,name=name,tax=tax,gene=gene,header=h,seq=s,updated=x.findtext('GBSeq_update-date'))
    if set(ids)!=set(out):raise ValueError('incomplete response')
    return out

pilot={'Pachymeniopsis lanceolata':'홍조류','Ulva australis':'녹조류','Undaria pinnatifida':'갈조류'}
path=Path('site/data.js')
prefix='window.marine='
def collect(old):
    targets={k:v['query'] for k,v in old.items()}
    targets.update(dict.fromkeys(controls,''))
    for n in pilot:
        for k in search(n):
            if k not in controls:targets[k]=n
    data=fetch(list(targets))
    for k,r in data.items():
        q=targets[k]
        r.update(query=q,group=pilot.get(q,''),state=('검증용' if not q else '일치' if q==r['name'] else '검토 필요'))
    return data

def now():return dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).strftime('%Y-%m-%d %H:%M:%S')
def refresh(loader=collect):
    db=json.loads(path.read_text()[len(prefix):]) if path.exists() else dict(records={},success=None)
    old=db['records']
    db.update(attempt=now(),origin='GitHub Actions' if os.getenv('GITHUB_ACTIONS')=='true' else '로컬',counts=None)
    try:
        data=loader(old)
        if not data or not old.keys()<=data.keys():raise ValueError('partial')
        counts=[len(data),len(data.keys()-old.keys()),sum(data[k]!=old[k] for k in old)]
        if old!=data and old:path.with_name('previous.js').write_bytes(path.read_bytes())
        db.update(records=data,counts=counts,status='성공',success=now())
    except Exception as e:
        db.update(status='실패')
        print(type(e).__name__,str(e)[:120])
    tmp=path.with_suffix('.tmp')
    tmp.write_text(prefix+json.dumps(db,ensure_ascii=False,sort_keys=True))
    tmp.replace(path)
    print(db['status'],db['counts'])
    return db['status']=='성공'
if __name__=='__main__':sys.exit(0 if refresh() else 1)
