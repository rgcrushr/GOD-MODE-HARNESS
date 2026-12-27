"""Start Cloud Cat's private, foreground Tailscale Serve session on Windows.

Only the mobile loopback listener is served. This script never invokes
Funnel, redirects Ollama's API, resets routes, or changes tailnet policy.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

TARGET = "http://127.0.0.1:8765"
CANDIDATE_PORTS = (443, 8443, 10000)


def find_tailscale() -> str:
    if os.name == "nt":
        for key in ("ProgramFiles", "ProgramFiles(x86)", "ProgramW6432"):
            folder = os.environ.get(key)
            if folder:
                exe = Path(folder) / "Tailscale" / "tailscale.exe"
                if exe.is_file():
                    return str(exe)
    exe = shutil.which("tailscale.exe") or shutil.which("tailscale")
    if exe:
        return exe
    raise RuntimeError("Tailscale was not found. Install the Windows app at https://tailscale.com/download and sign in.")


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def verify_mobile_listener() -> None:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    try:
        with opener.open(TARGET + "/", timeout=3) as reply:
            page = reply.read(65536)
            if (reply.status != 200 or reply.geturl() != TARGET + "/" or
                    "text/html" not in reply.headers.get("Content-Type", "") or
                    b"Cloud Cat" not in page or b'id="pair"' not in page or
                    b"/app.js" not in page or reply.headers.get("X-Frame-Options") != "DENY"):
                raise RuntimeError("Port 8765 did not return the Cloud Cat mobile page. Nothing has been exposed.")
    except (OSError, urllib.error.URLError) as exc:
        raise RuntimeError("Cloud Cat's mobile listener is unavailable. Open Cloud Cat, enable Mobile Access in Settings, then Save & Done. Leave the desktop app running.") from exc


def check_connection(cli: str) -> None:
    result = subprocess.run([cli, "status", "--json"], capture_output=True, text=True, timeout=15)
    if result.returncode != 0:
        raise RuntimeError("Tailscale is not ready. Open its Windows tray app, sign in and connect.")
    try:
        status = json.loads(result.stdout)
    except ValueError as exc:
        raise RuntimeError("Could not read Tailscale's connection status. Update Tailscale and try again.") from exc
    if not isinstance(status, dict) or status.get("BackendState") != "Running":
        raise RuntimeError("Tailscale is not connected. Open its Windows tray app, sign in and connect.")


def get_serve_config(cli: str) -> dict:
    result = subprocess.run([cli, "serve", "status", "--json"], capture_output=True, text=True, timeout=15)
    if result.returncode != 0:
        raise RuntimeError("Could not inspect existing Serve routes. Update/connect Tailscale. No routes were changed.")
    raw = result.stdout.strip()
    if raw.lower().rstrip(".") == "no serve config":
        return {}
    try:
        value = json.loads(raw or "{}") or {}
    except ValueError as exc:
        raise RuntimeError("Unrecognized Serve status. No routes were changed.") from exc
    if not isinstance(value, dict):
        raise RuntimeError("Unrecognized Serve status. No routes were changed.")
    return value


def occupied_ports(config) -> set[int]:
    """Inspect both persistent routes and foreground-session route maps."""
    ports: set[int] = set()
    def collect(node):
        if isinstance(node, dict):
            tcp = node.get("TCP")
            if isinstance(tcp, dict):
                for port in tcp:
                    if str(port).isdigit():
                        ports.add(int(port))
            for key in ("Web", "AllowFunnel"):
                handlers = node.get(key)
                if isinstance(handlers, dict):
                    for host in handlers:
                        _, sep, port = str(host).rpartition(":")
                        if sep and port.isdigit():
                            ports.add(int(port))
            for value in node.values():
                if isinstance(value, (dict, list)):
                    collect(value)
        elif isinstance(node, list):
            for value in node:
                collect(value)
    collect(config)
    return ports


def choose_port(config, requested: int | None = None) -> int:
    used = occupied_ports(config)
    choices = (requested,) if requested is not None else CANDIDATE_PORTS
    for port in choices:
        if port not in used:
            return port
    raise RuntimeError("The requested HTTPS port(s) already have Tailscale routes. No routes were changed. Check 'tailscale serve status', or choose a different port with --https-port.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--https-port", type=int, help="Optional specific private HTTPS port; default is first unused of 443, 8443, 10000.")
    args = parser.parse_args()
    if args.https_port is not None and not 1 <= args.https_port <= 65535:
        parser.error("Port must be between 1 and 65535.")

    process = None
    try:
        print("Cloud Cat - Private Mobile Server", flush=True)
        print("Your desktop app must be open with Mobile Access enabled.", flush=True)
        verify_mobile_listener()
        cli = find_tailscale()
        check_connection(cli)
        config = get_serve_config(cli)
        port = choose_port(config, args.https_port)
        print(f"Cloud Cat is ready at {TARGET}. Starting private HTTPS on port {port}...", flush=True)
        print("Open the HTTPS link Tailscale prints below on your phone.", flush=True)
        print("First time only: if Tailscale asks you to enable Serve/HTTPS, open its link, enable HTTPS certificates (NOT Funnel), then rerun this launcher if needed.", flush=True)
        print("Keep this window open while using the phone. Press Ctrl+C to stop private serving.\n", flush=True)
        # Foreground Serve belongs to this process. No --bg, no reset,
        # no public router port forwarding and never proxy Ollama :11434.
        process = subprocess.Popen([cli, "serve", f"--https={port}", "--set-path=/", TARGET])
        exit_code = process.wait()
        if exit_code:
            print("\nServe stopped. If this is your first setup, follow the HTTPS prompt above and run Start Mobile Server.bat again.", flush=True)
        return exit_code
    except KeyboardInterrupt:
        print("\nMobile Serve stopped. Tailscale itself stays connected.", flush=True)
        return 0
    except (RuntimeError, OSError, subprocess.SubprocessError) as exc:
        print(f"\nCould not start mobile access: {exc}", flush=True)
        return 1
    finally:
        if process is not None and process.poll() is None:
            # Both programs receive Ctrl+C in the same Windows console. Let
            # Tailscale remove its own foreground session; do not delete routes.
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()


if __name__ == "__main__":
    sys.exit(main())
