"""Exercise the source and a freshly installed wheel in separate environments."""
from pathlib import Path
from tempfile import TemporaryDirectory
import os, subprocess, sys, venv

root = Path(__file__).resolve().parents[1]

def environment(folder):
    venv.EnvBuilder(with_pip=True).create(folder)
    binpath=folder / ("Scripts" if os.name=="nt" else "bin")
    env=dict(os.environ, VIRTUAL_ENV=str(folder), PATH=str(binpath)+os.pathsep+os.environ["PATH"],
             PYTHONUTF8="1", OMP_NUM_THREADS="1", OPENBLAS_NUM_THREADS="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
    env.pop("PYTHONPATH", None)
    def run(*args,cwd=root):
        subprocess.run([str(binpath/("python.exe" if os.name=="nt" else "python")),*args],
                       cwd=cwd,check=True,env=env)
    return run

if __name__=="__main__":
    with TemporaryDirectory() as work:
        work=Path(work)
        src=environment(work/'src')
        src('scripts/verify_release.py')
        src('-m','pip','install','-c','constraints.txt','-e','.[dev,viewer,locate]')
        src('-m','pip','check')
        src('-W','error','-m','unittest','discover','-v')
        src('-m','pip','wheel','--no-deps','-w','dist','.')
        src('scripts/verify_release.py','--wheel')
        wheel, = (root/'dist').glob('*.whl')
        clean=environment(work/'pkg')
        clean('-m','pip','install','-c',str(root/'constraints.txt'),str(wheel)+'[viewer,locate]',cwd=work)
        clean('-m','pip','check',cwd=work)
        clean('-I','-m','synapse_aec','--version',cwd=work)
        clean('-I',str(root/'scripts/check_skills.py'),cwd=work)
        print("CI OK")
