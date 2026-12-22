"""Run isolated local services for the lifetime of a lab command."""
import os
import subprocess
import sys
import time
import urllib.request
from contextlib import contextmanager
from pathlib import Path


def wait_ready(url, child=None):
    for _ in range(180):
        if child and child.poll() is not None:
            raise RuntimeError(f"{child.args} failed, check .local logs")
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except OSError:
            time.sleep(.25)
    raise RuntimeError(f"unavailable: {url}")


@contextmanager
def cluster():
    Path(".local").mkdir(exist_ok=True)
    children = []

    def launch(module, name, port, path="health"):
        with open(f".local/{name}.log","w") as output:
            child = subprocess.Popen([sys.executable,"-m","src."+module],
                env=dict(os.environ, LAB_NATIVE="1", NODE=name), stdout=output,
                stderr=subprocess.STDOUT)
        children.append(child)
        return f"http://127.0.0.1:{port}/{path}", child

    try:
        wait_ready(*launch("storage_node.mock","objects",9000,"ready"))
        nodes = [launch("storage_node.server",f"node-{i}",9100+i) for i in range(1,6)]
        for pair in nodes:
            wait_ready(*pair)
        wait_ready(*launch("chaos_proxy.proxy","proxy",8081,"schedule"))
        wait_ready(*launch("coordinator.router","router",8080))
        yield
    finally:
        for child in reversed(children):
            child.terminate()
            child.wait()


if __name__ == "__main__":
    with cluster():
        for module in sys.argv[1:]:
            subprocess.run([sys.executable,"-m",module],check=True)
