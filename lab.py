"""Portable CLI. Run from the project root."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import zipfile
import tempfile
from native import cluster, wait_ready

IMAGE = "cgr.dev/chainguard/minio:latest"
COMPOSE = ["docker","compose","-f","docker-compose.yml"]
MODULES = dict(ingest=["src.workload.trace_ingestor"],
               benchmark=["src.analysis.regime_modeling"],
               chaos=["src.analysis.chaos_scenarios"],
               infer=["src.analysis.inverse_inference","src.analysis.evaluate"],
               test=["pytest","-q"])


def up():
    subprocess.run([*COMPOSE,"build","router"],check=True)
    state = Path(".local/store")
    state.parent.mkdir(exist_ok=True)
    if not state.exists():
        pulled = subprocess.run(["docker","pull",IMAGE]).returncode == 0
        state.write_text("minio" if pulled else "mock")
    backend = state.read_text().strip()
    print("Local object store:",backend)
    override = ["-f","compose.mock.yml"] if backend=="mock" else []
    subprocess.run([*COMPOSE,*override,"up","-d","--pull","never"],check=True)
    wait_ready("http://127.0.0.1:8081/schedule")
    wait_ready("http://127.0.0.1:8080/health")


def package():
    name = "Name_Surname_Distributed_Storage.zip"
    files = [f for f in Path(".").iterdir() if f.is_file() and
             f.suffix not in (".log",".zip") and f.name != ".env"]
    for root in ("config","src","tests","artifacts"):
        files.extend(f for f in Path(root).rglob("*") if f.is_file() and
                     "__pycache__" not in f.parts and f.suffix!=".pyc")
    with zipfile.ZipFile(name,"w",zipfile.ZIP_DEFLATED) as archive:
        for file in sorted(files):
            archive.write(file)
    with zipfile.ZipFile(name) as archive:
        if archive.testzip():
            raise RuntimeError("archive CRC check failed")
    print(name, len(files), "files")


def execute(target):
    if target == "test":
        Path(".local").mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(dir=".local") as temp:
            subprocess.run([sys.executable,"-m","pytest","-q","-p","no:cacheprovider",
                            "--tb=short","--basetemp",str(Path(temp)/"cases")],check=True)
    else:
        for module in MODULES[target]:
            subprocess.run([sys.executable,"-m",module],check=True)


def main():
    os.chdir(Path(__file__).resolve().parent)
    parser = argparse.ArgumentParser()
    parser.add_argument("target", choices=[*MODULES,"all","up","down","package"])
    parser.add_argument("--native", action="store_true")
    args = parser.parse_args()
    target = args.target
    if target=="package":
        return package()
    if target=="down":
        return subprocess.run([*COMPOSE,"down"],check=True)
    if target=="up":
        return up()
    if target=="all":
        execute("test")
    jobs = ["ingest","benchmark","chaos","infer"] if target=="all" else [target]
    if target in ("infer","test"):
        execute(target)
    elif args.native or (target=="all" and not shutil.which("docker")):
        with cluster():
            for job in jobs:
                execute(job)
    else:
        if target=="all":
            up()
        for job in jobs:
            execute(job)
    if target=="all":
        subprocess.run([sys.executable,"-m","src.analysis.validate"],check=True)
        package()


if __name__=="__main__":
    main()

