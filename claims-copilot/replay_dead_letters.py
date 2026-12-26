"""Sends the claims on the dead-letter topic through the rules engine again, once the cause is fixed.

Safe to run twice: a claim that already has a decision is skipped. A message that still can't be read goes back to
the dead letters. Kafka keeps them for 7 days.

  docker compose exec copilot-api python replay_dead_letters.py
"""
import os

import httpx

import auth


def replay(client, adjudication):
    response = client.post(f"{adjudication}/api/v1/dead-letters/replay", timeout=120,
                           headers={"Authorization": f"Bearer {auth.issue('service', ttl_s=60)}"})
    response.raise_for_status()
    return response.json()["replayed"]


if __name__ == "__main__":
    with httpx.Client() as http:
        print(f"{replay(http, os.getenv('ADJUDICATION_URL', 'http://localhost:8081'))} messages sent through again")
