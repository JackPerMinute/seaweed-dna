"""Read-only verification and comparison of public BOLD subsets."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from bold_release import index_rows, verify


def summary(root):
    day=verify(root)
    if not day:raise ValueError('Package absent')
    data=json.loads((root/'bold-index.json').read_bytes())
    rows=index_rows(root,data)
    groups=Counter(r[4] for r in rows)
    sizes=sum((root/'bold-data'/(sha+'.json.gz')).stat().st_size for sha in data['parts']+data['indexParts'])
    print(json.dumps(dict(release=day.isoformat(),names=len(data['covered']),species=len({r[2] for r in rows}),
        processids=len({r[0] for r in rows}),markers=len({r[1] for r in rows}),sequences=len(rows),
        bp=sum(r[3] for r in rows),groups=groups,held=data['held'],stored_bytes=sizes+(root/'bold-index.json').stat().st_size,
        catalog_sha256=hashlib.sha256((root/'bold-index.json').read_bytes()).hexdigest()),ensure_ascii=False))
    return day,{(r[0],r[1]):r for r in rows}


def review(new,old):
    next_day,after=summary(new)
    if old is None:return
    prev_day,before=summary(old)
    same=before.keys()&after.keys()
    add=len(after.keys()-same)
    missing=len(before.keys()-same)
    seq=sum(before[k][10]!=after[k][10] for k in same)
    taxonomy=sum(before[k][2]!=after[k][2] or before[k][4]!=after[k][4] for k in same)
    details=sum(before[k][5:9]!=after[k][5:9] or before[k][12]!=after[k][12] for k in same)
    print(json.dumps(dict(added=add,not_in_snapshot=missing,sequence_changed=seq,
        taxon_changed=taxonomy,provenance_changed=details,unchanged_sequence=len(same)-seq)))
    if next_day<=prev_day or taxonomy or missing>len(before)*.02 or seq>len(before)*.02 or add>len(before)*.15:
        raise ValueError('Check issue date, reassignments, losses or unusually large changes before promotion.')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--old',type=Path)
    parser.add_argument('--new',type=Path,default=Path.cwd())
    args=parser.parse_args()
    review(args.new,args.old)
