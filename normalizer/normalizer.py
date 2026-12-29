#!/usr/bin/env python3
"""Turns what the gateways write into NETRA's events: events.gateway -> events.raw (contracts/raw_event.schema.json).

One line per request, from any site. Nothing here is particular to a site: where people sign in, and which answers
mean it worked, was settled by the site's own gateway with its own settings (gateway/, sites/*.env).
"""
import json
import logging
import os
import re
import signal
import uuid
from datetime import datetime, timezone

from confluent_kafka import Consumer, Producer

KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "redpanda:9092")
IN_TOPIC = os.getenv("IN_TOPIC", "events.gateway")
RAW_TOPIC = os.getenv("RAW_TOPIC", "events.raw")
GROUP_ID = os.getenv("NORMALIZER_GROUP_ID", "netra-normalizer")
LARGE_TRANSFER = 50_000_000  # bytes in one answer: a data transfer rather than a page

SITE = re.compile(r"[a-z0-9-]{1,60}")

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("normalizer")


def normalize(line: str | bytes) -> dict | None:
    """One gateway line as an event, or None when it can't be used."""
    try:
        g = json.loads(line)
        site, status, size = g["site"], int(g["status"]), int(g["bytes"])
        when = datetime.fromtimestamp(float(g["ts"]), tz=timezone.utc)
        if not SITE.fullmatch(site) or not isinstance(g["ip"], str):
            raise ValueError("not a site's name and a visitor's address")
        sign_in = g.get("sign_in") or ""
        kind = "login" if sign_in else "data_transfer" if size > LARGE_TRANSFER else "http_request"
        worked = sign_in == "ok" if sign_in else status < 400
        return {
            "event_id": str(uuid.uuid4()),
            "event_ts": when.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "source": "gateway",
            "user": (g.get("account") or "-") if sign_in else "-",
            "ip": g["ip"],
            "event_type": kind,
            "severity": "medium" if status >= 500 else "low",
            "status": "success" if worked else "failure",
            "host": site,
            "bytes_out": size,
            "process": "",
            "method": g.get("method") or "",
            "path": g.get("uri") or "",
            "http_status": status,
            "user_agent": g.get("ua") or "",
            "response_ms": int(float(g.get("rt") or 0) * 1000),
        }
    except (ValueError, KeyError, TypeError, OverflowError, OSError) as e:
        log.warning("skipped a line (%s: %s): %.200r", type(e).__name__, e, line)
        return None


def main():
    consumer = Consumer({"bootstrap.servers": KAFKA_BOOTSTRAP, "group.id": GROUP_ID, "auto.offset.reset": "latest"})
    producer = Producer({"bootstrap.servers": KAFKA_BOOTSTRAP, "linger.ms": 20})
    consumer.subscribe([IN_TOPIC])
    log.info("%s -> %s", IN_TOPIC, RAW_TOPIC)

    running = True

    def stop(*_):
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)

    done = skipped = 0
    try:
        while running:
            msg = consumer.poll(1.0)
            if msg is None:
                continue
            if msg.error():
                log.error("Redpanda: %s", msg.error())
                continue
            event = normalize(msg.value() or b"")
            if event is None:
                skipped += 1
                continue
            value = json.dumps(event, separators=(",", ":")).encode()
            while True:
                try:
                    producer.produce(RAW_TOPIC, key=event["ip"].encode(), value=value)  # one visitor stays in order
                    break
                except BufferError:  # the producer's queue is full: let it send some
                    producer.poll(0.5)
            producer.poll(0)
            done += 1
            if done % 1000 == 0:
                log.info("%d events, %d lines skipped", done, skipped)
    finally:
        producer.flush(5)
        consumer.close()
        log.info("stopped after %d events, %d lines skipped", done, skipped)


if __name__ == "__main__":
    main()
