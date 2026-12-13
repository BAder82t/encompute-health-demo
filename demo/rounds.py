"""Running the release's own `encompute` command-line processes.

One coordinator (`encompute aggregate serve`) and one process per hospital
(`encompute aggregate join`), on this machine, talking HTTP on 127.0.0.1
only, the way the release's examples 08, 09 and 12 run them. In a
deployment each hospital's process runs on that hospital's own machine with
its own key.
"""

import http.client
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent

# Every process here talks to 127.0.0.1 only. Proxy settings are removed so
# no request can be routed through a proxy on another host.
ENV = {k: v for k, v in os.environ.items() if "proxy" not in k.lower()}
ENV["NO_PROXY"] = ENV["no_proxy"] = "*"


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def answering(port: int) -> bool:
    """Whether a local server answers on 127.0.0.1:port (direct, no proxy)."""
    try:
        c = http.client.HTTPConnection("127.0.0.1", port, timeout=1)
        c.request("GET", "/v1/round")
        c.getresponse().read()
        c.close()
        return True
    except OSError:
        return False


def wait_until(port: int, proc: subprocess.Popen) -> bool:
    """Waits until the server answers; False if the process exits first."""
    for _ in range(300):
        if answering(port):
            return True
        if proc.poll() is not None:
            return False
        time.sleep(0.05)
    raise SystemExit(f"nothing answered on 127.0.0.1:{port}")


class Consortium:
    """A working directory holding the parties' keys, parties.json, the
    compiled programs, each hospital's round state and the coordinator's
    privacy ledgers."""

    def __init__(self, cli: str, work: Path, sites: str):
        self.cli, self.work, self.sites = str(Path(cli).resolve()), work.resolve(), sites
        self.work.mkdir(parents=True, exist_ok=True)

    def run(self, *args: str, ok: bool = True) -> str:
        p = subprocess.run([self.cli, *args], cwd=self.work, env=ENV, capture_output=True, text=True)
        if ok and p.returncode != 0:
            raise SystemExit(f"encompute {' '.join(args)} failed:\n{p.stdout}{p.stderr}")
        return p.stdout + p.stderr

    def compile(self, eir: str, name: str) -> str:
        (self.work / f"{name}.eir").write_text(eir if eir.endswith("\n") else eir + "\n")
        self.run("compile", f"{name}.eir", "-o", f"{name}.encompute")
        return f"{name}.encompute"

    def identities(self) -> list:
        """Each hospital creates its signing key; the public keys form
        parties.json, which every party obtains out of band."""
        ids = [json.loads(self.run("aggregate", "identity", "--party", f"hospital-{x}", "--key", f"{x}.key"))
               for x in self.sites]
        (self.work / "parties.json").write_text(json.dumps(ids))
        return ids

    def contribute(self, x: str, values: list) -> None:
        """Hospital x's vector, read only by its own `aggregate join` process."""
        (self.work / f"values-{x}.json").write_text(json.dumps(values))

    def round(self, artifact: str, seq: int, ledger: str = None, record: Path = None,
              stage_timeout: int = 20) -> dict:
        """One round: a coordinator and one process per hospital. Returns
        whether an aggregate was released, the coordinator's log and each
        hospital's log. A coordinator that refuses to open the round (for
        example, over budget) exits before it answers. With `record`, the
        hospitals reach the coordinator through wire.py, which logs every
        request they send."""
        port = free_port()
        out, receipt = f"aggregate-{seq}.json", f"receipt-{seq}.json"
        clog = self.work / f"coordinator-{seq}.log"
        serve = [self.cli, "aggregate", "serve", artifact, "--parties", "parties.json",
                 "--key", "coordinator.key", "--listen", f"127.0.0.1:{port}", "--sequence", str(seq),
                 "--stage-timeout", str(stage_timeout), "--out", out, "--receipt", receipt]
        if ledger:
            serve += ["--ledger", ledger]
        procs = []
        try:
            with open(clog, "w") as f:
                coord = subprocess.Popen(serve, cwd=self.work, env=ENV, stdout=f, stderr=subprocess.STDOUT)
            procs.append(coord)
            if not wait_until(port, coord):
                return {"released": False, "log": clog.read_text(), "joins": {}}
            target = port
            if record is not None:
                target = free_port()
                with open(self.work / "relay.err", "w") as f:
                    relay = subprocess.Popen(
                        [sys.executable, "-I", str(HERE / "wire.py"), str(target), str(port),
                         str(Path(record).resolve())],
                        cwd=self.work, env=ENV, stdout=f, stderr=subprocess.STDOUT)
                procs.append(relay)
                wait_until(target, relay)
            joins = {}
            for x in self.sites:
                log = self.work / f"join-{x}-{seq}.log"
                with open(log, "w") as f:
                    p = subprocess.Popen(
                        [self.cli, "aggregate", "join", artifact, "--parties", "parties.json",
                         "--coordinator", f"http://127.0.0.1:{target}", "--party", f"hospital-{x}",
                         "--key", f"{x}.key", "--values", f"values-{x}.json", "--state", f"{x}.state",
                         "--timeout", "60"],
                        cwd=self.work, env=ENV, stdout=f, stderr=subprocess.STDOUT)
                procs.append(p)
                joins[x] = (p, log)
            for p, _ in joins.values():
                p.wait(timeout=120)
            if all(p.returncode != 0 for p, _ in joins.values()):
                coord.kill()  # every hospital refused: nothing to wait for
            coord.wait(timeout=120)
            released = coord.returncode == 0 and (self.work / out).exists()
            return {"released": released, "log": clog.read_text(), "out": out, "receipt": receipt,
                    "joins": {x: log.read_text() for x, (_, log) in joins.items()}}
        finally:
            for p in procs:
                if p.poll() is None:
                    p.kill()
                    p.wait()


def numbers(v):
    """Every number in a JSON value."""
    if isinstance(v, dict):
        for x in v.values():
            yield from numbers(x)
    elif isinstance(v, list):
        for x in v:
            yield from numbers(x)
    elif isinstance(v, (int, float)) and not isinstance(v, bool):
        yield v


def sender(path: str, body: dict) -> str:
    """The party named in a recorded request (each is signed by that party)."""
    for b in (body.get("advertise", {}).get("signed"), body.get("statement"), body):
        if isinstance(b, dict) and isinstance(b.get("body"), dict) and b["body"].get("party"):
            return b["body"]["party"]
    raise SystemExit(f"no party named in a request to {path}")


def wire_messages(path: Path) -> list:
    """The requests the relay recorded: (path, party, parsed body)."""
    out = []
    for line in path.read_text().splitlines():
        r = json.loads(line)
        body = json.loads(r["body"])
        out.append((r["path"], sender(r["path"], body), body))
    return out
