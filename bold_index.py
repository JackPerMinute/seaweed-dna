"""Validate the live annual roster and the allowed public fields of a BOLD snapshot."""
import hashlib
import json
import re
import subprocess
import time
import urllib.parse
from pathlib import Path

ROSTER = '7cdebeca38de224d0f665751837dd22325a4e37b00bdb4c989248c89e761c6e5'
FIELDS = 'processid,sampleid,record_id,inst,species,phylum,class,subspecies,nuc_basecount,insdc_acs,marker_code,sequence_upload_date'
OUT = Path('bold-index.json')


def request(url, **params):
    url += ('?' + urllib.parse.urlencode(params)) if params else ''
    for delay in (0, 8):
        time.sleep(delay)
        r = subprocess.run(['curl','-sS','--max-time','50','--max-filesize','16777216',
                            '-w','%{http_code}',url], capture_output=True)
        code = r.stdout[-3:]
        if not r.returncode and code == b'200':
            return r.stdout[:-3]
        if code in (b'400',b'401',b'403',b'429'):
            break
    raise RuntimeError('Source response unavailable: ' + str(code))


def roster(site=None):
    raw = (site / 'data.js').read_bytes() if site else request('https://jackperminute.github.io/seaweed-dna/data.js')
    db = json.loads(raw[14:])
    html_path = (site / 'index.html') if site and (site / 'index.html').exists() else Path('site/index.html')
    html = html_path.read_text(encoding='utf-8')
    status = json.loads(re.search('id="publicStatuses">(.*?)</script>', html)[1])
    active = {v['query']: v['group'] for v in db['names'].values()}
    names = sorted(set(active) | {s for s,_ in status})
    if db['roster'] != 2026 or len(names) != 950 or hashlib.sha256(
            json.dumps(names,separators=(',',':')).encode()).hexdigest() != ROSTER:
        raise ValueError('Checklist mismatch')
    return names, active


def safe(s,limit):
    text = ' '.join((s or '').split())
    if len(text)>limit or re.search(r'[\x00-\x1f<>@]|https?://|[\u202a-\u202e\u2066-\u2069]', text):
        return ''
    return text


def select(r, matched, names, active):
    sp = r['species']
    if sp not in matched:
        return
    sub = r.get('subspecies') or ''
    if sub and sub != sp:
        target = [n for n in names if n.startswith(sp+' ') and n.split()[-1] == sub.split()[-1]]
        if len(target)==1 and sub in (target[0],sp+' '+target[0].split()[-1]):
            sp = target[0]
        elif sp not in names:
            return
    if sp not in names:
        return
    group = ('갈조류' if r['class']=='Phaeophyceae' else
             {'Rhodophyta':'홍조류','Chlorophyta':'녹조류','Prasinodermatophyta':'녹조류'}.get(r['phylum']))
    if not group or active.get(sp, group)!=group:
        return
    pid,marker = r['processid'],r['marker_code']
    amount = str(r['nuc_basecount'] or '')
    bp = int(amount.split('.')[0]) if re.fullmatch(r'\d{1,9}(?:\.0+)?',amount) else 0
    if not (0<bp<=20000000 and re.fullmatch(r'[A-Za-z0-9_-]{3,50}',pid or '')
            and re.fullmatch(r'[A-Za-z0-9_./()+-]{1,48}',marker or '') and r['record_id']==pid+'.'+marker):
        return
    sample = safe(r.get('sampleid'),100)
    inst = safe(r.get('inst'),180)
    # Do not publish personal collections or collector names.
    if not re.search(r'culture collection of algae and protozoa|marine biological association of the uk|univ|instit|herbari|museum|center|centre|garden|labora|academy|government|genbank|department|research|council|college|ministry|national|agency|organisation|foundation|conservancy|station|fisheries|aquarium|biodiversity',inst,re.I) or re.search('private|personal',inst,re.I):
        inst = ''
    ref = r.get('insdc_acs') or ''
    if not re.fullmatch(r'[A-Za-z]{1,6}_?\d{4,15}(?:\.\d+)?',ref):
        ref = '!' if ref else ''
    date = r.get('sequence_upload_date') or ''
    if not re.fullmatch(r'\d{4}-\d\d-\d\d',date):
        date=''
    if (r.get('inst') and not inst) or (r.get('sampleid') and not sample) or ref == '!':
        return
    return [pid,marker,sp,bp,group,sample,inst,ref,date]
