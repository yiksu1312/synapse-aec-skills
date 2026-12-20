"""Score only prespecified linked occurrences. No PDF or prediction is a label."""
from synapse_aec.pdf.feedback import candidates
from synapse_aec.pdf.links import overlap
from synapse_aec.registry import sheet_key


def assign(edges, taken):
    """Maximum-cardinality one-to-one matching. Already-credited IDs are reserved."""
    owner = {}
    def visit(i, seen):
        for key in edges[i]:
            if key in seen or key in taken:
                continue
            seen.add(key)
            if key not in owner or visit(owner[key], seen):
                owner[key] = i
                return True
        return False
    for i in sorted(edges):
        visit(i, set())
    return {i:key for key,i in owner.items()}


def score(doc, labels, links):
    refs, pending = candidates(doc)
    regions = {(row["page"],row["object"]):row for row in links}
    if len(regions)!=len(links):
        raise ValueError("Repeated link object on one page")
    ids = [(int(l["page"]),int(l["object"])) for l in labels]
    if len(set(ids))!=len(ids) or set(ids)!=set(regions):
        raise ValueError("Missing or repeated sample location")
    edges = [{},{}]
    for i, key in enumerate(ids):
        region, label = regions[key], labels[i]
        if label["style"]=="excluded":
            continue
        if not region["box"]:
            raise ValueError("Missing PDF rectangle")
        for rid,r in refs.items():
            if (r.location.page_number==key[0] and
                    r.target_detail+"/"+sheet_key(r.target_sheet)==label["label"] and
                    overlap(region["box"],r.location.view_bbox)>=.5):
                edges[int(rid in pending)].setdefault(i,[]).append(rid)
    auto = assign(edges[0],set())
    queue = assign({i:v for i,v in edges[1].items() if i not in auto},set(auto.values()))
    for i, label in enumerate(labels):
        suggestion = regions[ids[i]].get("hint",{}).get("pair")
        yield dict(label, suggestion=suggestion, outcome=("excluded" if label["style"]=="excluded" else
                                   "automatic" if i in auto else "pending" if i in queue else "missed"),
                   evidence=auto.get(i,queue.get(i)))
