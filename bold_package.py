"""Import an official BOLD Public Data Package (Parquet). Keep only approved taxa and public columns.
Run from the repository root with a verified, licensed package stored outside the checkout.
No credentials, photos, names of collectors, localities or whole release files are published.
"""
import argparse
from collections import Counter
import datetime as dt
import gzip
import hashlib
import json
from pathlib import Path
import re
import tempfile
from bold_index import roster, select, ROSTER, OUT, FIELDS, safe


EXTRA = ('sovereign_inst', 'collection_code', 'museumid', 'bold_recordset_code_arr', 'sequence_run_site')
NOTES = ('short_note','notes','taxonomy_notes','collection_notes')
FLAGS = r'licen[sc]|copyright|permission|do not (publish|use|share)|by[- ](nc|nd|sa)\b|cc0|creative commons|all rights reserved|restricted|no redistribution|embargo'


def provenance(record):
    fields=[]
    for key in EXTRA:
        raw=(record.get(key) or '').strip()
        v=safe(raw,1500 if key=='bold_recordset_code_arr' else 200)
        if (raw and not v) or re.search(r'private|personal|restricted|withheld',v,re.I):
            return
        if key=='bold_recordset_code_arr':
            codes=re.split(r"[\s,;]+",v.strip("[]{}"))
            codes=[c.strip("'\"") for c in codes if c.strip("'\"")]
            if any(not re.fullmatch(r'[a-zA-Z0-9_.-]{1,65}',c) for c in codes):
                return
            v=','.join(sorted(set(codes)))
        if key in ('collection_code','museumid') and re.search(r'[@<>]|https?://',v,re.I):
            return
        fields.append(v)
    return fields


def compact(data):
    return json.dumps(data,separators=(',',':'),ensure_ascii=False).encode('utf-8')


def source_rows(source,names,temp):
    import duckdb
    con=duckdb.connect(config={'threads':2, 'memory_limit':'900MB','temp_directory':str(temp)})
    try:
        con.execute('CREATE TEMP TABLE targets (name VARCHAR PRIMARY KEY)')
        con.executemany('INSERT INTO targets VALUES (?)',[(n,) for n in sorted(names)])
        cols=FIELDS.split(',')+['nuc']+list(EXTRA)
        found={x[0].lower():x[0] for x in con.execute('DESCRIBE SELECT * FROM read_parquet(?)',[str(source)]).fetchall()}
        # Project a fixed set of columns and use bound parameters for all source paths and taxa.
        if any(re.search(r'licen[sc]|copyright|rights|ownership|credit|attribu|permit',k) for k in found):
            raise ValueError('Review rights columns before processing any records')
        if not set(cols+list(NOTES))<=set(found):
            raise ValueError('Missing fields: '+','.join(sorted(set(cols+list(NOTES))-set(found))))
        selected=','.join('CAST(s."'+k+'" AS VARCHAR)' for k in cols)
        # Flag restrictions in notes locally. Never export the text of the notes.
        notes=','.join('s."'+k+'"' for k in NOTES)
        selected+=", regexp_matches(lower(concat_ws(' ',"+notes+")), ?)"
        cols+=['restricted']
        rows=con.execute('SELECT '+selected+' FROM read_parquet(?) s SEMI JOIN targets t ON s.species=t.name',[FLAGS,str(source)])
        while batch:=rows.fetchmany(512):
            for row in batch:
                yield dict(zip(cols,row))
    finally:
        con.close()


def exclusion_reason(r, names, active, targets, extra):
    """Report only the first applicable reason for an already rejected candidate."""
    if r['phylum'] not in ('Rhodophyta','Chlorophyta','Prasinodermatophyta') and r['class']!='Phaeophyceae':
        return 'group'
    if not r.get('nuc'):
        return 'missing'
    if r.get('restricted'):
        return 'rights'
    if r['species'] not in names:
        sp=r['species']
        sub=r.get('subspecies') or ''
        candidates=[n for n in names if n.startswith(sp+' ') and sub in (n,sp+' '+n.split()[-1])]
        if len(candidates)!=1:
            return 'rank'
    if r.get('insdc_acs') and not re.fullmatch(r'[A-Za-z]{1,6}_?\d{4,15}(?:\.\d+)?',r['insdc_acs']):
        return 'accession'
    if r.get('inst') and not select(r,targets,names,active) and select({**r,'inst':''},targets,names,active):
        return 'institution'
    if not extra:
        return 'provenance'
    return 'other'


def export(records,names,active,release,output):
    accepted={}
    reasons=Counter()
    matched=set()
    targets={' '.join(s.split()[:2]) for s in names}
    for r in records:
        if r['species'] not in targets:
            raise ValueError('Query scope changed')
        matched.add(r['species'])
        row=select(r,targets,names,active)
        seq=r.get('nuc') or ''
        norm=seq.upper()
        extra=provenance(r)
        if (not row or not extra or r.get('restricted') or not re.fullmatch('[ACGTRYSWKMBDHVN-]+',norm)
                or sum(norm.count(base) for base in 'ACGT')!=row[3] or len(seq)>20000000):
            reasons[exclusion_reason(r,names,active,targets,extra)]+=1
            continue
        # BOLD counts unambiguous bases. Display ungapped length separately.
        basecount=row[3]
        row[3]=len(seq.replace('-',''))
        key=tuple(row[:2])
        if key in accepted:
            raise ValueError('Non-unique identifier. Check release before replacing.')
        accepted[key]=(row,seq,extra,basecount)
    if not accepted:
        raise ValueError('No sequences')
    path=output/'bold-data'
    path.mkdir(exist_ok=True)
    old=json.loads((output/OUT).read_bytes()) if (output/OUT).exists() else {}
    if old.get('release') and (release<old['release'] or len(accepted)<.90*old['recordCount']):
        raise ValueError('Review unexpected drop or rollback')
    parts=[];rows=[];chunk={};size=0
    def flush():
        if not chunk:return
        body=gzip.compress(compact(chunk),compresslevel=8,mtime=0)
        if len(body)>8000000 or json.loads(gzip.decompress(body))!=chunk:raise ValueError('Invalid shard')
        sha=hashlib.sha256(body).hexdigest()
        (path/(sha+'.json.gz')).write_bytes(body)
        parts.append(sha)
        chunk.clear()
    for key in sorted(accepted):
        row,seq,extra,basecount=accepted[key]
        if size+len(seq)>1500000:
            flush();size=0
        record='BOLD:'+row[0]+'.'+row[1]
        chunk[record]=seq
        size+=len(seq)
        rows.append(row+[len(parts),hashlib.sha256(seq.upper().encode()).hexdigest()[:32],len(seq),extra,basecount])
    flush()
    index=[]
    def save_index(chunk):
        body=gzip.compress(compact(chunk),compresslevel=8,mtime=0)
        if len(body)>390000:
            if len(chunk)<2: raise ValueError('Index entry too large')
            mid=len(chunk)//2
            save_index(chunk[:mid])
            save_index(chunk[mid:])
            return
        if json.loads(gzip.decompress(body))!=chunk:raise ValueError('Index compression error')
        sha=hashlib.sha256(body).hexdigest()
        (path/(sha+'.json.gz')).write_bytes(body)
        index.append(sha)
    save_index(rows)
    now=dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
    rejected=sum(reasons.values())
    payload=dict(version=2,roster=ROSTER,checked=now,release=release,license='CC BY-SA 4.0',
                 covered=names,matched=sorted(matched),indexParts=index,recordCount=len(rows),total=len(rows)+rejected,held=rejected,parts=parts,heldReasons=dict(sorted(reasons.items())))
    data=compact(payload)+b'\n'
    published=len(data)+sum((path/(s+'.json.gz')).stat().st_size for s in parts+index)
    if len(index)>128 or len(data)>40000000 or published>80000000:raise ValueError('Review storage budget')
    from bold_release import validate
    validate(output,payload)
    pending=output/OUT.with_suffix('.pending')
    pending.write_bytes(data)
    pending.replace(output/OUT)
    if old.get('release'):
        for obsolete in set(old['parts']+old['indexParts'])-set(parts+index):
            if re.fullmatch('[0-9a-f]{64}',obsolete):
                (path/(obsolete+'.json.gz')).unlink(missing_ok=True)
    print('Accepted',len(rows),'records in',len({r[2] for r in rows}),'taxa. Held',rejected,
          'Published bytes',published,'shards',len(parts))
    return payload


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('source',type=Path,help='Local official Parquet file outside this repository')
    parser.add_argument('--release',required=True,type=dt.date.fromisoformat)
    parser.add_argument('--license-confirmed',action='store_true',help='Source is licensed CC BY-SA 4.0')
    parser.add_argument('--site',type=Path,help='Optional local site directory (reads data.js offline for NAS/server runs)')
    args=parser.parse_args()
    if not args.license_confirmed or args.source.resolve().is_relative_to(Path.cwd().resolve()):
        raise ValueError('Check package license and move input outside checkout.')
    day=args.release.strftime('%d-%b-%Y')
    if day.lower() not in args.source.name.lower() or args.release>dt.datetime.now(dt.timezone.utc).date():
        raise ValueError('Source date mismatch')
    names,active=roster(args.site)
    targets={' '.join(n.split()[:2]) for n in names}
    with tempfile.TemporaryDirectory() as tmp:
        export(source_rows(args.source,targets,tmp),names,active,args.release.isoformat(),Path.cwd())


if __name__=='__main__':main()
