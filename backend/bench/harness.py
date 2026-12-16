"""Replay one version of Pourtocol's backend/esp32.py against a fake ESP32 and count network work.

Counts, at the coordinator -> device boundary:
  requests     HTTP requests the device answered
  connections  new TCP connections the device accepted (each one is a handshake round trip)
  lookups      name resolutions of esp32.local the coordinator asked the OS for

N simulated browser tabs each call fetch_status(), the same call /api/status makes once per poll,
then wait `interval` seconds before the next one (the UI's chained setTimeout). The esp32.py under
test is the file from git, unmodified; only its config module is stubbed.
"""
import argparse
import importlib.util
import json
import random
import socket
import statistics
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import ModuleType, SimpleNamespace

ap = argparse.ArgumentParser()
ap.add_argument("--code", required=True, help="path to the esp32.py under test")
ap.add_argument("--clients", type=int, required=True)
ap.add_argument("--interval", type=float, required=True, help="seconds between a tab's polls")
ap.add_argument("--seconds", type=float, default=20.0)
ap.add_argument("--device-ms", type=float, default=25.0, help="simulated device response time")
a = ap.parse_args()

stats = {"requests": 0, "connections": 0, "lookups": 0}
lock = threading.Lock()


def bump(k):
    with lock:
        stats[k] += 1


class Device(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"  # allows keep-alive, as the ESP32's server does

    def do_GET(self):
        time.sleep(a.device_ms / 1000)
        body = json.dumps({"state": "idle", "glass_present": True, "uptime": 1, "last_pour_ml": 0,
                           "nfc_uid": "", "nfc_tag_present": False, "nfc_ready": True}).encode()
        bump("requests")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def verify_request(self, request, client_address):  # called once per accepted connection
        bump("connections")
        return True


srv = Server(("127.0.0.1", 0), Device)
port = srv.server_address[1]
threading.Thread(target=srv.serve_forever, daemon=True).start()

real_gai, real_ghbn = socket.getaddrinfo, socket.gethostbyname


def gai(host, *args, **kw):
    if host == "esp32.local":
        bump("lookups")
        return real_gai("127.0.0.1", *args, **kw)
    return real_gai(host, *args, **kw)


def ghbn(host):
    if host == "esp32.local":
        bump("lookups")
        return "127.0.0.1"
    return real_ghbn(host)


socket.getaddrinfo, socket.gethostbyname = gai, ghbn

cfg = ModuleType("config")
cfg.settings = SimpleNamespace(esp32_url=f"http://esp32.local:{port}", esp32_ip=None,
                               esp32_status_timeout=1.0, esp32_dispense_timeout=2.0, mock_esp32=False)
sys.modules["config"] = cfg
spec = importlib.util.spec_from_file_location("esp32", a.code)
esp32 = importlib.util.module_from_spec(spec)
spec.loader.exec_module(esp32)

random.seed(a.clients * 1000 + int(a.interval * 1000))
polls, errors, lat = [0], [0], []
end = time.monotonic() + a.seconds


def tab(phase):
    time.sleep(phase)
    while time.monotonic() < end:
        t = time.perf_counter()
        try:
            esp32.fetch_status()
        except Exception:
            with lock:
                errors[0] += 1
        with lock:
            polls[0] += 1
            lat.append((time.perf_counter() - t) * 1000)
        time.sleep(a.interval)


threads = [threading.Thread(target=tab, args=(random.uniform(0, a.interval),)) for _ in range(a.clients)]
for t in threads:
    t.start()
for t in threads:
    t.join()

lat.sort()
print(json.dumps({
    "clients": a.clients, "interval": a.interval, "seconds": a.seconds, "polls": polls[0],
    "errors": errors[0], **stats,
    "lat_p50_ms": round(statistics.median(lat), 1) if lat else None,
    "lat_p95_ms": round(lat[int(len(lat) * 0.95) - 1], 1) if lat else None,
}))
