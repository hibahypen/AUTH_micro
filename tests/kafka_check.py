"""Verification Kafka (LAB 4 apres LAB 5) : relit le topic AUTH
depuis le debut avec un groupe neuf et affiche les derniers evenements.
Usage : python auth-service/tests/kafka_check.py [nombre]"""
import json
import os
import sys
import time
from uuid import uuid4

from confluent_kafka import Consumer

LAST = int(sys.argv[1]) if len(sys.argv) > 1 else 6
TOPIC = os.getenv("AUTH_KAFKA_TOPIC", "auth-events")

consumer = Consumer({
    "bootstrap.servers": os.getenv("KAFKA_BOOTSTRAP_SERVERS", "localhost:9092"),
    "group.id": f"lab5-check-{uuid4()}",
    "auto.offset.reset": "earliest",
    "enable.auto.commit": False,
})
consumer.subscribe([TOPIC])

events = []
idle_since = time.time()
while time.time() - idle_since < 8:
    msg = consumer.poll(1.0)
    if msg is None or msg.error():
        continue
    idle_since = time.time()
    e = json.loads(msg.value())
    events.append((e["timestamp"], e["event_type"], e["data"]["user_id"],
                   msg.partition(), msg.offset()))
consumer.close()

events.sort()
print(f"Topic {TOPIC} : {len(events)} evenements relus (replay)")
for ts, typ, uid, part, off in events[-LAST:]:
    print(f"{ts} | {typ:<15} | user {uid} | partition {part} | offset {off}")
