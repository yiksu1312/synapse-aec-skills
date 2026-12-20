"""Check the tracked tree, license notices and every packaged resource."""
import email
import json
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import sys
import zipfile

root = Path(__file__).resolve().parents[1]
manifest = root / "release-manifest.json"

def require(condition, message):
    if not condition:
        raise ValueError(message)

def catalog():
    if (root/".git").exists():
        names = subprocess.check_output(["git","ls-files","-z"],cwd=root).decode().split("\0")
    else:
        require("--write" not in sys.argv, "Regenerate in a Git checkout")
        names = json.loads(manifest.read_bytes())["files"]
    result = {}
    for name in sorted(filter(None,names)):
        if name == manifest.name:
            continue
        p = root / name
        require(not p.is_symlink() and p.resolve().is_relative_to(root),name)
        require(not re.search(r'(^|/)(private|originals|tmp|sample-output|node_modules|\.env|\.venv|__pycache__)(/|$)|\.(whl|zip|key|pem|db|sqlite|jsonl|exe|dll|pyc)$',name,re.I),name)
        if p.suffix in ('.pdf','.png'):
            require(name.startswith("examples/"), name)
        data=p.read_bytes()
        if p.suffix not in ('.png','.npz','.pdf','.gif'):
            require(not re.search(r'github_pat_[a-zA-Z0-9_]{30,}|gh[pousr]_[0-9a-zA-Z]{30,}|AKIA[A-Z0-9]{16}|-----BEGIN (?:RSA |EC )?PRIVATE KEY-----|[a-zA-Z]:[\\/]+Users[\\/]|/workspace/[s]cratch/|/[h]ome/[^/]+/|/mnt/[d]ata/',data.decode("utf8")),name)
        result[name]=sha256(data).hexdigest()
    require(result["LICENSE"]=="cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30","Apache license")
    return dict(version="0.10.2a4",channel="public-alpha",license="Apache-2.0",
                independent_human_review=False,files=result)

def wheel_check(path, catalog):
    wanted={}
    for n,h in catalog['files'].items():
        if n.startswith('src/synapse_aec/'):
            wanted[n[4:]]=h
        if n.startswith(('skills/','schemas/','examples/')):
            wanted['share/synapse-aec/'+n]=h
    with zipfile.ZipFile(path) as z:
        require(z.testzip() is None and len(z.namelist())==len(set(z.namelist())),"Damaged or duplicate entries")
        metadata=next(n for n in z.namelist() if n.endswith('.dist-info/METADATA'))
        msg=email.message_from_bytes(z.read(metadata))
        require(msg['Version']==catalog['version'] and msg['License-Expression']=='Apache-2.0',"Version or license")
        for name in ('NOTICE','LICENSE','THIRD_PARTY.md'):
            require(z.read(metadata.removesuffix("METADATA")+"licenses/"+name)==(root/name).read_bytes(),name)
        actual={}
        for name in z.namelist():
            if '.dist-info/' in name:
                continue
            k=name.split('.data/data/')[-1]
            require(k not in actual, k)
            actual[k]=sha256(z.read(name)).hexdigest()
        require(actual==wanted, f"Unexpected payload {set(actual)^set(wanted)}")
        print("Wheel payload verified",len(actual))

if __name__=="__main__":
    c=catalog()
    if sys.argv[1:]==['--write']:
        manifest.write_text(json.dumps(c,indent=2)+'\n',encoding='utf8',newline='\n')
    require(c==json.loads(manifest.read_bytes()),"Manifest mismatch")
    print("Source files verified",len(c["files"]))
    if sys.argv[1:]==['--wheel']:
        wheel, = (root/'dist').glob('*.whl')
        wheel_check(wheel,c)
