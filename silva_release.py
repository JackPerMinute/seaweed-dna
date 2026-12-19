"""Build only the matched, public seaweed subset of SILVA Parc. Python 3.11+."""
import argparse
import base64
import collections
import gzip
import hashlib
import json
import re
import tempfile
import time
import urllib.request
import urllib.error
from pathlib import Path

from bold_index import ROSTER

HOME = "https://www.arb-silva.de"
LIVE = "https://jackperminute.github.io/seaweed-dna/"
INDEX = Path("silva-index.json")
BLOCKS = Path("silva-data")
UNITS = ("SSU","LSU")
GROUPS = {"Rhodophyceae":"홍조류", "Rhodophyta":"홍조류", "Chlorophyta":"녹조류", "Prasinodermatophyta":"녹조류", "Phaeophyceae":"갈조류"}
ID = re.compile(r"([A-Z][A-Z0-9_]*[0-9])\.([1-9][0-9]*)\.([1-9][0-9]*)")
VERSION = re.compile(r"\d{2,3}(?:\.\d+)?")
BASE = {"SSU":"144","LSU":"138.2"}
MD5 = {"SSU":"a71efd11d859eabc7918ed54e4019644","LSU":"e80d57c730886c7960ae07aed31a112a"}


def check(ok, msg):
    if not ok:
        raise ValueError(msg)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def payload(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",",":"),sort_keys=True).encode()


class SilvaBlockStore:
    """Manage content-addressed blocks shared by the SSU and LSU manifests."""

    def __init__(self, directory: Path) -> None:
        self.directory = directory

    def path(self, digest: str) -> Path:
        return self.directory / (digest + ".json.gz")

    def prune(self, previous: set[str], retained: set[str]) -> None:
        for digest in sorted(previous - retained):
            self.path(digest).unlink(missing_ok=True)


def read_url(url, limit=4_000_000):
    last_err = None
    for attempt in range(3):
        if attempt:
            time.sleep(2 ** attempt)
        try:
            with urllib.request.urlopen(url,timeout=70) as f:
                data = f.read(limit+1)
                check(len(data)<=limit and f.status==200,"Unexpected response")
                return data
        except urllib.error.HTTPError as exc:
            if exc.code == 404 or exc.code < 500 and exc.code != 429:
                raise
            last_err = exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            last_err = exc
    raise last_err


def discover():
    page = re.sub("<[^>]+>"," ",read_url(HOME+"/arb-files").decode())
    match = re.search(r"SILVA\s+Release\s+([.0-9]+)\s+SSU\s*/\s*([.0-9]+)\s+LSU",page)
    check(match, "SILVA release information unavailable")
    versions = dict(zip(UNITS,match.groups()))
    check(all(VERSION.fullmatch(v) for v in versions.values()),"Unknown release")
    return versions


def filename(unit, version):
    return f"SILVA_{version}_{unit}Parc_tax_silva_trunc.fasta.gz"


def get_source(folder, unit, version, local):
    name = filename(unit,version)
    path = folder/name
    if local:
        check(version==BASE[unit], "Unpinned version")
        expected = MD5[unit]
    else:
        for section in ("current","release_"+version):
            url = HOME+"/fileadmin/silva_databases/"+section+"/Exports/"+name
            try:
                expected = read_url(url+".md5",1024).decode().split()[0]
                break
            except urllib.error.HTTPError as exc:
                if exc.code != 404:
                    raise
        else:
            raise ValueError("Release file unavailable")
        check(re.fullmatch("[0-9a-f]{32}",expected),"Unexpected checksum format")
        with urllib.request.urlopen(url,timeout=120) as src, path.open("xb") as dst:
            check(src.status==200, "Release not available")
            while chunk := src.read(1024*1024):
                dst.write(chunk)
                check(dst.tell()<6_500_000_000, "Check source size")
    with path.open("rb") as fp:
        check(hashlib.file_digest(fp,"md5").hexdigest()==expected, "SILVA source checksum")
    return path,expected


def context(site):
    def read(name):
        return (site/name).read_bytes() if site else read_url(LIVE+name,12_000_000)
    db = json.loads(read("data.js")[14:])
    check(db["roster"]==2026, "Review the new annual list")
    meta = db["names"]
    active = {v["query"]:v["group"] for v in meta.values()}
    names = sorted(json.loads(Path("bold-index.json").read_bytes())["covered"])
    check(len(names)==950 and sha(json.dumps(names,separators=(",",":")).encode())==ROSTER
          and active.keys()<=set(names), "Annual roster mismatch")
    same = collections.defaultdict(set)
    for v in meta.values():
        for name in [v["query"],v["name"],v["base"],v.get("former"),*v["aliases"]]:
            if name and re.fullmatch("[A-Z][a-z]+ [a-z-]+(?: (?:var|subsp|f)[.] [a-z-]+)?",name):
                same[name].add(v["query"])
    labels = {key:next(iter(vals)) for key,vals in same.items() if len(vals)==1}
    labels.update({s:s for s in names})
    genera = collections.defaultdict(set)
    for name,g in active.items():
        genera[name.split()[0]].add(g)
    acc = {}
    for i,n in enumerate(db["shards"]):
        rows = json.loads(gzip.decompress(base64.b64decode(read(f"i{i}.js")[9:-2])))
        check(len(rows)==n,"Incomplete NCBI index")
        for r in rows:
            if r[2]:
                acc[r[0].split(".")[0].encode()] = meta[str(r[1])]["query"]
    check(len(acc)==db["counts"]["local"]+db["counts"]["linked"],"NCBI index contains duplicate IDs")
    check(json.loads(read("data.js")[14:])==db,"Index changed")
    return active,labels,genera,acc


def fasta(path):
    # Only hold an incomplete record and the current block in memory.
    with gzip.open(path,"rb") as f:
        check(f.read(1)==b">","Not FASTA")
        rest = b""
        while chunk := f.read(2**21):
            parts = (rest+chunk).split(b"\n>")
            rest = parts.pop()
            check(len(rest)<2**21,"Unexpected FASTA length")
            yield from parts
        if rest:
            yield rest


def extract(path, unit, version, checksum, ctx):
    active,labels,genera,acc = ctx
    heads = {name.split()[0].encode() for name in labels}
    results = {}
    held = collections.Counter()
    seen = 0
    for item in fasta(path):
        seen += 1
        head = item[:item.find(b"\n")]
        raw = head.rsplit(b";",1)[-1].strip()
        # No genus-only, substring, or nearest-neighbour assignments.
        if raw.partition(b" ")[0] not in heads:
            continue
        src = raw.decode("utf-8",errors="replace")
        name = labels.get(src)
        if not name:
            continue
        key,_,taxonomy = head.decode("utf-8",errors="replace").partition(" ")
        match = ID.fullmatch(key)
        if not match:
            held["identifier"]+=1
            continue
        ref = acc.get(match[1].encode())
        if ref and ref!=name or src!=name and ref!=name:
            held["mapping"]+=1
            continue
        lineage = set(taxonomy.split(";")[:-1])
        organ = "chloroplast" if "Chloroplast" in lineage else "mitochondria" if "Mitochondria" in lineage else ""
        groups = {GROUPS[x] for x in lineage if x in GROUPS}
        group = active.get(name)
        if organ:
            if ref!=name or not group:
                held["organelle"]+=1
                continue
        else:
            if "Eukaryota" not in lineage or len(groups)!=1:
                held["lineage"]+=1
                continue
            found = next(iter(groups))
            if group and group!=found or not group and genera[name.split()[0]]!={found}:
                held["conflict"]+=1
                continue
            group = found
        seq = b"".join(item.partition(b"\n")[2].split())
        if not re.fullmatch(b"[ACGURYSWKMBDHVN]{1,50000}",seq) or len(seq)>abs(int(match[3])-int(match[2]))+1:
            held["sequence"]+=1
            continue
        check(key not in results, "Ambiguous SILVA interval")
        results[key] = [key,name,group,src,organ,sha(seq),sha(seq.replace(b"U",b"T")),seq.decode()]
    rows = sorted(results.values(),key=lambda row:(row[1],row[0]))
    check(len(rows)>0 and seen>500000,"Empty or incomplete release")
    obj = dict(unit=unit,release=version,sourceMD5=checksum,scanned=seen,held=dict(held),
               count=len(rows),species=len({x[1] for x in rows}))
    print("SILVA",json.dumps(obj),flush=True)
    return obj,rows


def verify(index):
    names = set(json.loads(Path("bold-index.json").read_bytes())["covered"])
    check(sha(json.dumps(sorted(names),separators=(",",":")).encode())==ROSTER,"Invalid roster")
    check(index["format"]==1 and index["roster"]==ROSTER and index["license"]=="CC BY 4.0","Invalid manifest")
    all_rows = {}
    blocks = SilvaBlockStore(BLOCKS)
    for unit in UNITS:
        info = index[unit]
        check(info["unit"]==unit and VERSION.fullmatch(info["release"]) and
              re.fullmatch("[a-f0-9]{32}",info["sourceMD5"]),"Invalid release")
        check(isinstance(info["scanned"],int) and info["scanned"]>500000 and
              all(k in {"lineage","mapping","conflict","organelle","identifier","sequence"} and type(n)==int and n>=0
                  for k,n in info["held"].items()),"Invalid selection counts")
        if info["release"]==BASE[unit]:
            check(info["sourceMD5"]==MD5[unit] and info["scanned"]=={"SSU":15439037,"LSU":1312521}[unit],"Unexpected base input")
        key = info["sha256"]
        check(re.fullmatch("[a-f0-9]{64}",key),"Invalid digest")
        zipped = blocks.path(key).read_bytes()
        check(sha(zipped)==key,"Invalid SILVA block")
        rows = json.loads(gzip.decompress(zipped))
        ids = set()
        for tag,name,group,src,organ,rna,dna,seq in rows:
            check(ID.fullmatch(tag) and tag not in ids and name in names and group in GROUPS.values(),"Invalid identity")
            _,left,right=tag.split(".")
            check(len(seq)<=min(50000,abs(int(right)-int(left))+1) and len(src)<=160,"Invalid interval")
            check(organ in ("","chloroplast","mitochondria") and re.fullmatch("[A-Za-z. -]+",src),"Invalid source")
            check(re.fullmatch("[ACGURYSWKMBDHVN]+",seq) and sha(seq.encode())==rna and sha(seq.replace("U","T").encode())==dna,"Invalid RNA")
            ids.add(tag)
        check(len(ids)==info["count"]>0 and len({x[1] for x in rows})==info["species"],"Invalid summary")
        all_rows[unit]=rows
    return all_rows


def build(args):
    old = json.loads(INDEX.read_bytes()) if INDEX.exists() else None
    prior = verify(old) if old else None
    if args.action=="verify":
        check(old, "No release")
        print({u:old[u]["count"] for u in UNITS})
        return
    versions = BASE if args.action=="local" else discover()
    print("Official versions",versions,flush=True)
    if old and all(versions[u]==old[u]["release"] for u in UNITS):
        print("Stored files verified. No newer release.")
        return
    if args.action=="refresh":
        check(old,"Install a verified first release")
        license_page=read_url(HOME+"/silva-license-information").decode()
        check("creativecommons.org/licenses/by/4.0" in license_page and "CC-BY 4.0" in license_page,"Review SILVA licence")
    ctx=context(args.site)
    index=dict(format=1,roster=ROSTER,license="CC BY 4.0")
    BLOCKS.mkdir(exist_ok=True)
    blocks = SilvaBlockStore(BLOCKS)
    with tempfile.TemporaryDirectory() as temp:
        for unit in UNITS:
            version=versions[unit]
            if old and old[unit]["release"]==version:
                index[unit]=old[unit]
                continue
            if old:
                check(tuple(map(int,version.split(".")))>tuple(map(int,old[unit]["release"].split("."))),"Older release")
            path,md=get_source(args.source or Path(temp),unit,version,args.action=="local")
            info,rows=extract(path,unit,version,md,ctx)
            if old:
                before={x[0]:(x[1:5],x[5]) for x in prior[unit]}
                after={x[0]:(x[1:5],x[5]) for x in rows}
                shared=before.keys()&after.keys()
                check(info["scanned"]>=old[unit]["scanned"]*.95,"Incomplete collection requires review")
                check(all(before[k][0]==after[k][0] for k in shared),"Taxonomy change needs review")
                check(len(before.keys()-shared)+sum(before[k]!=after[k] for k in shared)<=len(before)*.02
                      and len(after.keys()-shared)<=len(before)*.15,"Large release change needs review")
            zipped=gzip.compress(payload(rows),compresslevel=9,mtime=0)
            info["sha256"]=sha(zipped)
            blocks.path(info["sha256"]).write_bytes(zipped)
            index[unit]=info
    verify(index)
    pending = INDEX.with_suffix(".pending")
    pending.write_bytes(payload(index)+b"\n")
    pending.replace(INDEX)
    if old:
        blocks.prune({old[u]["sha256"] for u in UNITS},
                     {index[u]["sha256"] for u in UNITS})


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("action",choices=["verify","local","refresh"])
    parser.add_argument("--source",type=Path)
    parser.add_argument("--site",type=Path)
    build(parser.parse_args())
