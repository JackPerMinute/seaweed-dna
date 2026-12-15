"""Overlay the 2026 MBRIS marine plant checklist on the pinned, immutable 2025 release.
Source: https://www.mbris.kr/species/stats/species-files, PDF pages 15-68.
SHA-256: 90e216391ddd5e1207aa451f612d2f023d53f012429a5d552e9316e8bfa02f99
Only the public index and the ordinary accession journal are used here.
"""
import json
from xml.etree import ElementTree as ET
import sync as s

# Names and IDs independently checked against the PDF and NCBI Taxonomy.
# The old labels remain searchable. NCBI source names and FASTA headers are unchanged.
RENAMED = {
    '1277934': ('Lithothamnion corallioides', 'Boreolithothamnion corallioides'), # WoRMS 145165 -> 1871796
    '185802': ('Tinocladia crassa', 'Eudesme crassa'),
    '76161': ('Pyropia katadae', 'Neopyropia katadae'),
    '526884': ('Pyropia kinositae', 'Neopyropia kinositae'),
    '1403162': ('Pyropia koreana', 'Neopyropia koreana'),
    '2083442': ('Pyropia moriensis', 'Neopyropia moriensis'),
    '2083443': ('Pyropia retorta', 'Neopyropia retorta'),
    '2302370': ('Pyropia submarina', 'Neopyropia submarina'),
    '2788': ('Pyropia yezoensis', 'Neopyropia yezoensis'),
    '118372': ('Grateloupia imbricata', 'Prionitis imbricata'),
}
JOINED = {
    '1005974': 'Antithamnion hubbsii',
    '3405468': 'Boreolithothamnion acuminatum',
    '3405469': 'Boreolithothamnion homoglobosum',
    '3405466': 'Boreolithothamnion japonicum',
    '3405470': 'Boreolithothamnion jejuensis',
    '3400250': 'Chondrophycus coreanus',
    '2008410': 'Laurencia decussata',
    '290688': 'Laurencia pacifica',
    '3418173': 'Pachymeniopsis shinchonai',
    '204425': 'Phyllodictyon robustum',
    '3229234': 'Roseolithon sabulosum',
    '1399955': 'Kintokiocolax aggregatoceranthus',
    '196908': 'Yoneshiguea affinis',
}
ALIASES = {
    '1399955': ['Kintokiocolax aggregato-ceranthus', 'Kintokiocolax aggregato-cerantha'],
    '196908': ['Yoneshiguea affine', 'Ceramium affine'],
}
ACTIVE_HASH = '6c2dd8a5ece3d123f20e093583b49a26a1407266fdf85b809bce34458459acd1'
ALL_HASH = '7cdebeca38de224d0f665751837dd22325a4e37b00bdb4c989248c89e761c6e5'


def label(taxon):
    parent = taxon['parent']
    if parent in RENAMED:
        old, new = RENAMED[parent]
        assert taxon['query'] in (old, new)
        taxon['query'] = new
        taxon['aliases'] = sorted(set(taxon['aliases'] + [old]) - {new})
        taxon['former'] = old
    if parent in ALIASES:
        taxon['former'] = ALIASES[parent][0]
        taxon['aliases'] = ALIASES[parent][:]


def seed(meta):
    xml = ET.fromstring(s.api('efetch', 'taxonomy', id=','.join(JOINED), retmode='xml'))
    taxa = {x.findtext('TaxId'): x for x in xml.findall('Taxon')}
    assert taxa.keys() == JOINED.keys()
    ids = set()
    for tid, name in JOINED.items():
        x = taxa[tid]
        lineage = x.findtext('Lineage')
        clade, group = ('Chlorophyta', '녹조류') if tid == '204425' else ('Rhodophyta', '홍조류')
        assert x.findtext('ScientificName') == name and x.findtext('Rank') == 'species'
        assert clade in lineage.split('; ') and tid not in meta['names']
        taxon = dict(query=name, base=name, name=name, parent=tid, group=group, tax=lineage, aliases=[])
        label(taxon)
        meta['names'][tid] = taxon
        term = 'txid' + tid + '[Organism:exp]'
        res = s.search(term, retmax=10000, idtype='acc')
        assert 'txid'+tid+'[' in res['querytranslation'] and not res.get('errorlist')
        hits = set(res['idlist'])
        assert 0 < len(hits) == int(res['count']) and not (ids & hits)
        ids.update(hits)
    patch = s.changed(ids, meta)
    assert {v['taxon']['parent'] for v in patch.values()} == JOINED.keys()
    return patch


def retire(folder, meta):
    # Pedroche 2024 (doi:10.11646/phytotaxa.666.4.4) does not reidentify
    # voucher MEXSW3. Keep AF534413.1 in the historical release, outside current results.
    assert meta['names']['212750']['query'] == 'Hildenbrandia dawsonii'
    shard = folder / 'i1.js'
    rows = s.decode(shard)
    match = [r for r in rows if str(r[1]) == '212750']
    assert len(match) == 1 and match[0][:5] == ['AF534413.1', 212750, 1413, 0, 1]
    r = match[0]
    assert r[6] and len(rows) == meta['shards'][1]
    rows.remove(r)
    s.atomic(shard, s.encode(rows))
    meta['shards'][1] -= 1
    del meta['names']['212750']
    meta['kinds'][meta['types'][r[3]]] -= 1
    for key, n in dict(records=1, local=1, bp=r[2], bytes=r[6], annotationsChecked=1, review=r[9]).items():
        meta['counts'][key] -= n


def prepare(folder, checkpoint, state):
    # Always reconstruct the baseline. Only the first successful run needs a full
    # name-scoped NCBI query; all later runs replay the existing journal.
    meta = s.loadmeta(folder)
    assert meta['counts']['verified'] == 746 and state.get('roster') in (None, 2026)
    first = 'roster' not in state
    retire(folder, meta)
    assert all(meta['names'][tid]['query'] == old for tid, (old, _) in RENAMED.items())
    for taxon in meta['names'].values():
        label(taxon)
    journal = state['updates']
    if first:
        extra = seed(meta)
        assert not journal.keys() & extra.keys()
        journal.update(extra)
        state['stamp'] = s.now()
    for item in journal.values():
        taxon = item['taxon']
        label(taxon)
        assert taxon['parent'] != '212750'
        meta['names'][item['doc'][0]] = taxon
    assert all(meta['names'][tid]['query'] == name for tid, name in JOINED.items())
    # Replays see names in accession order. Keep the same output on the initial run.
    meta['names'] = dict(sorted(meta['names'].items()))
    active = {v['query']:v['group'] for v in meta['names'].values()}
    assert len(active) == 758 and s.fingerprint(active) == ACTIVE_HASH
    meta.update(roster=2026, nameOnly=157, reviewTaxa=19, noLinks=16)
    meta['counts'].update(verified=len(active), taxa=len(active), unknown=950-len(active))
    meta['counts']['sourceCount'] = 536101 - 1 + sum(v['taxon']['parent'] in JOINED for v in journal.values())
    s.atomic(folder/'data.js', b'window.marine='+json.dumps(meta, ensure_ascii=False, separators=(',',':')).encode())
    s.put(checkpoint, state)
    return first
