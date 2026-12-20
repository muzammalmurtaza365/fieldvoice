"""Constant traffic. Remembers every accepted write and checks that it can be read back."""

import http.client
import json
import random
import signal
import threading
import time
import uuid

stopping = threading.Event()
signal.signal(signal.SIGTERM, lambda *_: stopping.set())
lock = threading.Lock()
stats = {"requests": 0, "failed": 0, "wrong_values": 0, "slowest_ms": 0, "errors": []}
timings: list[int] = []
slow: list[str] = []


def call(connection, method, key, number=None):
    started = time.monotonic()
    body = None
    try:
        connection.request(method, f"/api/rehearsal/{key}" + (f"/{number}" if number else ""))
        response = connection.getresponse()
        raw = response.read()
        error = None if response.status == 200 else f"{method} {response.status}"
        body = json.loads(raw) if not error else None
    except Exception as exc:
        connection.close()
        error = f"{method} {type(exc).__name__}"
    with lock:
        stats["requests"] += 1
        took = int((time.monotonic() - started) * 1000)
        timings.append(took)
        stats["slowest_ms"] = max(stats["slowest_ms"], took)
        if took > 1000:
            slow.append(f"{time.strftime('%H:%M:%S')} {method} {took}ms")
        if error:
            stats["failed"] += 1
            if error not in stats["errors"]:
                stats["errors"].append(error)
    return body


def check(body, expected):
    if body and body["number"] != expected:
        with lock:
            stats["wrong_values"] += 1


def user(keep_connection):
    connection = http.client.HTTPConnection("edge", 8080, timeout=40)
    saved = {}
    while not stopping.is_set():
        number = str(random.randrange(10**9, 10**10))
        action = random.random()
        if action < 0.3 or not saved:
            key = uuid.uuid4()
            if call(connection, "POST", key, number):
                saved[key] = number
        elif action < 0.6:
            key = random.choice(list(saved))
            # An update whose reply was lost may or may not have been saved, so forget the row.
            del saved[key]
            if call(connection, "PUT", key, number):
                saved[key] = number
        else:
            key = random.choice(list(saved))
            check(call(connection, "GET", key), saved[key])
        if not keep_connection:
            connection.close()
        time.sleep(0.1)
    for key, number in saved.items():
        check(call(connection, "GET", key), number)


threads = [threading.Thread(target=user, args=(i % 2 == 0,)) for i in range(8)]
for thread in threads:
    thread.start()
for thread in threads:
    thread.join()
timings.sort()
stats["p99_ms"] = timings[int(len(timings) * 0.99)] if timings else 0
for line in slow[:20]:
    print("slow:", line)
print(json.dumps(stats))
