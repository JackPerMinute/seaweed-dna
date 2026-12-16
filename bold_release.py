"""Verify the local BOLD subset, independently of the public portal and NCBI."""
import datetime as dt
import gzip
import hashlib
import json
import os
from pathlib import Path
import re


def verify(root):
    manifest = root / 'bold-index.json'
    if not manifest.exists():
        if (root / 'bold-data').exists():
            raise ValueError('Missing manifest')
        return None
    return validate(root,json.loads(manifest.read_bytes()))


def read_block(root,sha):
    if not re.fullmatch('[0-9a-f]{64}',sha):
        raise ValueError('Invalid part identifier')
    body=(root/'bold-data'/(sha+'.json.gz')).read_bytes()
    if hashlib.sha256(body).hexdigest()!=sha:
        raise ValueError('Checksum mismatch')
    return json.loads(gzip.decompress(body))


def index_rows(root,index):
    return [row for key in index['indexParts'] for row in read_block(root,key)]


def validate(root,index):
    if index.get('version') != 2 or index.get('license') != 'CC BY-SA 4.0':
        raise ValueError('Review BOLD source and license')
    date = dt.date.fromisoformat(index['release'])
    if date > dt.datetime.now(dt.timezone.utc).date() + dt.timedelta(days=1):
        raise ValueError('Invalid release date')
    if 'heldReasons' in index:
        reasons = index['heldReasons']
        keys = {'group','missing','rights','rank','accession','institution','provenance','other'}
        if (not isinstance(reasons,dict) or not reasons.keys() <= keys
                or any(type(n) is not int or n < 0 for n in reasons.values())
                or sum(reasons.values()) != index['held']):
            raise ValueError('Inconsistent exclusion counts')
    names = set(index['covered'])
    parts = index['parts']
    rows = index_rows(root,index)
    if index['recordCount']!=len(rows) or len(index['covered'])!=950:
        raise ValueError('Index size mismatch')
    if (len(names) != 950 or not rows or not parts or len(set(parts)) != len(parts)
            or index['total'] != index['held'] + len(rows) or index['held'] < 0
            or hashlib.sha256(json.dumps(sorted(names),separators=(',',':')).encode()).hexdigest()
            != '7cdebeca38de224d0f665751837dd22325a4e37b00bdb4c989248c89e761c6e5'):
        raise ValueError('Unexpected checklist, record count or shard count')
    buckets = [{} for _ in parts]
    seen = set()
    for row in rows:
        pid, marker, name, bp, group, sample, inst, ref, date_added, part, digest, length, extra, basecount = row
        if (len(extra)!=5 or not all(isinstance(v,str) and not re.search(r'[\x00-\x1f<>@]|https?://',v,re.I) for v in [sample,inst,ref,date_added,*extra])
                or not re.fullmatch(r'[A-Za-z0-9_-]{3,50}',pid)
                or not re.fullmatch(r'[A-Za-z0-9_./()+-]{1,48}',marker)):
            raise ValueError('Check provenance fields')
        key = 'BOLD:' + pid + '.' + marker
        if (key in seen or name not in names or group not in ('홍조류','녹조류','갈조류')
                or not 0 <= part < len(parts) or not 0 < bp <= length <= 20000000):
            raise ValueError('Unverified or duplicate entry')
        seen.add(key)
        buckets[part][key] = (bp, digest, length, basecount)
    for shard, entries in zip(parts, buckets):
        if not entries or not re.fullmatch('[0-9a-f]{64}', shard):
            raise ValueError('Invalid part')
        block = read_block(root, shard)
        if set(block) != set(entries):
            raise ValueError('Identifier mismatch')
        for key, seq in block.items():
            bp, digest, length, basecount = entries[key]
            if (not re.fullmatch('[ACGTRYSWKMBDHVN-]+', seq.upper()) or len(seq) != length
                    or bp != len(seq.replace('-', ''))
                    or sum(seq.upper().count(base) for base in 'ACGT') != basecount or basecount<=0
                    or hashlib.sha256(seq.upper().encode()).hexdigest()[:32] != digest):
                raise ValueError('Sequence length or digest mismatch')
    print('Verified', len(rows), 'records from', date)
    return date


if __name__ == '__main__':
    stored = verify(Path.cwd())
    if stored is None:
        message = 'First BOLD package pending. No sequence storage verified.'
    else:
        message = f'Local BOLD package verified, release {stored}.'
        if dt.datetime.now(dt.timezone.utc).date() >= stored + dt.timedelta(days=7):
            message += ' Weekly review due.'
    print(message)
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as summary:
            print(message, file=summary)
            print('\n[Check the official edition](https://bench.boldsystems.org/index.php/datapackages/Latest). '
                  'This check does not query or import any external data.', file=summary)
