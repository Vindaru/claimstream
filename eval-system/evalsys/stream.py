"""Step 7. Claims flow through Kafka; the controller scores what comes out.

    claims.submitted ──► crew worker ──► claims.decided ──► controller (scores every output)

    python -m evalsys.stream submit --run-id v1          # put the 6 test claims on claims.submitted
    python -m evalsys.stream worker                      # crew: submitted -> decided (Ctrl-C or idle stop)
    python -m evalsys.controller --run-id v1 --source kafka

Test labels (the "expected" answers) are NOT sent through Kafka: production messages never carry
answers. The controller joins decided messages back to the golden set by claim id.
"""
from __future__ import annotations

import argparse
import os

from evalsys import apps
from evalsys.bus import DECIDED, SUBMITTED, get_bus
from evalsys.crew import CrewOutput, load_claims


def submit(bus, run_id: str, cases: list[dict]) -> int:
    bus.ensure_topics([SUBMITTED, DECIDED])
    for case in cases:
        claim = {k: v for k, v in case.items() if k != "expected"}
        bus.publish(SUBMITTED, claim["claim_id"], {"run_id": run_id, "claim": claim})
    bus.flush()
    return len(cases)


def work(bus, app: str, model: str, idle_timeout: float = 5.0, max_messages: int | None = None,
         group: str | None = None) -> int:
    crew, done = apps.build(app, model), 0
    bus.ensure_topics([SUBMITTED, DECIDED])
    for msg in bus.consume(SUBMITTED, group=group or f"{app}-worker", idle_timeout=idle_timeout,
                           max_messages=max_messages):
        out = crew.run(msg["claim"])
        bus.publish(DECIDED, out.claim_id, {"run_id": msg["run_id"], "app": app, "output": out.to_dict()})
        bus.flush()
        done += 1
    return done


def collect(bus, run_id: str, cases: list[dict], idle_timeout: float = 5.0) -> list[tuple[str, dict, CrewOutput]]:
    """Read claims.decided for one run and pair each output with its golden case."""
    golden = {c["claim_id"]: c for c in cases}
    latest: dict[tuple[str, str], tuple[str, dict, CrewOutput]] = {}
    # commit=False: the scorer re-reads the topic each time and never moves the worker's offsets.
    for msg in bus.consume(DECIDED, group=f"eval-{run_id}", idle_timeout=idle_timeout, commit=False):
        out = CrewOutput.from_dict(msg["output"])
        if msg["run_id"] == run_id and out.claim_id in golden:
            latest[(msg["app"], out.claim_id)] = (msg["app"], golden[out.claim_id], out)  # dedupe replays
    return list(latest.values())


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("submit")
    s.add_argument("--run-id", default="v1")
    w = sub.add_parser("worker")
    w.add_argument("--app", default=apps.DEFAULT_APP)
    w.add_argument("--model", default=os.getenv("EVAL_MODEL", apps.DEFAULT_MODEL))
    w.add_argument("--forever", action="store_true", help="never stop on idle (for the Docker service)")
    args = p.parse_args(argv)

    os.environ.setdefault("EVAL_BUS", "kafka")
    bus = get_bus()
    if args.cmd == "submit":
        print(f"submitted {submit(bus, args.run_id, load_claims())} claims to {SUBMITTED}")
    else:
        print(f"crew worker: app={args.app} model={args.model} listening on {SUBMITTED}", flush=True)
        n = work(bus, args.app, args.model, idle_timeout=0 if args.forever else 10)
        print(f"decided {n} claims -> {DECIDED}")


if __name__ == "__main__":
    main()
