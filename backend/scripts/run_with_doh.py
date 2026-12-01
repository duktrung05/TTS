"""Run a Python script/module with process-local DNS over verified HTTPS.

Useful when Windows' configured DNS is unavailable. No system DNS, hosts file,
TLS verification or network permissions are changed. Use only when needed:
  python backend/scripts/run_with_doh.py --module pip install pyarrow
  python backend/scripts/run_with_doh.py --script backend/scripts/download_fleurs_vi.py
"""

from __future__ import annotations

import argparse
import ipaddress
import json
from pathlib import Path
import runpy
import socket
import sys
import threading
import time
import urllib.parse
import urllib.request


def install_doh() -> None:
    original = socket.getaddrinfo
    cache: dict[str, tuple[float, list[str]]] = {}
    lock = threading.Lock()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def resolve(host, port, family=0, type=0, proto=0, flags=0):
        name = host.decode("ascii") if isinstance(host, bytes) else host
        if not name:
            return original(host, port, family, type, proto, flags)
        try:
            ipaddress.ip_address(name)
        except ValueError:
            pass
        else:
            return original(host, port, family, type, proto, flags)
        if name.lower() == "cloudflare-dns.com":
            return original("1.1.1.1", port, socket.AF_INET, type, proto, flags)
        with lock:
            item = cache.get(name)
        if item is None or item[0] <= time.monotonic():
            query = urllib.parse.urlencode({"name": name, "type": "A"})
            request = urllib.request.Request(
                "https://cloudflare-dns.com/dns-query?" + query,
                headers={"Accept": "application/dns-json"},
            )
            with opener.open(request, timeout=30) as response:
                payload = json.load(response)
            answers = [a for a in payload.get("Answer", []) if a.get("type") == 1]
            if payload.get("Status") != 0 or not answers:
                raise socket.gaierror(socket.EAI_NONAME, f"DoH could not resolve {name}")
            addresses = [str(ipaddress.IPv4Address(a["data"])) for a in answers]
            lifetime = max(1, min(300, min(a.get("TTL", 60) for a in answers)))
            item = (time.monotonic() + lifetime, addresses)
            with lock:
                cache[name] = item
            print(f"[DoH] {name}: {len(addresses)} IPv4 address(es)", file=sys.stderr, flush=True)
        results = []
        for address in item[1]:
            results.extend(original(address, port, socket.AF_INET, type, proto, flags))
        return results

    socket.getaddrinfo = resolve


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--module")
    choice.add_argument("--script", type=Path)
    args, remaining = parser.parse_known_args()
    install_doh()
    if args.module:
        sys.argv = [args.module, *remaining]
        runpy.run_module(args.module, run_name="__main__", alter_sys=True)
    else:
        script = args.script.resolve()
        sys.path.insert(0, str(script.parent))
        sys.argv = [str(script), *remaining]
        runpy.run_path(str(script), run_name="__main__")


if __name__ == "__main__":
    main()
