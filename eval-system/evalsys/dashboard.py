"""Step 9. The HTML dashboard: one self-contained file, no server, no CDN.

    python -m evalsys.dashboard                 # the last two saved runs -> reports/dashboard.html
    python -m evalsys.dashboard --runs v1 v2

Tiles (Accuracy, Faithfulness, Latency p95), a "score per eval step" chart comparing runs, the named
PASS/FAIL checks per run, and the latest run's failures with their reasons.
"""
from __future__ import annotations

import argparse
import html
from pathlib import Path

from evalsys.checks import CHECKS
from evalsys.history import RunStore
from evalsys.stats import wilson

OUT = Path(__file__).resolve().parent.parent / "reports" / "dashboard.html"
STEPS = ["intake", "policy", "decision", "explain", "final"]
MAX_RUNS = 3          # categorical slots 1-3 validate in every pairing; more runs -> compare in pairs


def _esc(x) -> str:
    return html.escape(str(x))


def _tile(label: str, value: str, delta: str, good: bool | None, note: str) -> str:
    cls = "" if good is None else ("up" if good else "down")
    icon = "" if good is None else ("▲ " if good else "▼ ")
    return (f'<div class="tile"><div class="tile-label">{_esc(label)}</div>'
            f'<div class="tile-value">{_esc(value)}</div>'
            f'<div class="tile-delta {cls}">{icon}{_esc(delta)}</div>'
            f'<div class="tile-note">{_esc(note)}</div></div>')


def _tiles(runs: list[dict]) -> str:
    cur, prev = runs[-1]["headline"], (runs[-2]["headline"] if len(runs) > 1 else None)
    base = f"vs {runs[-2]['run_id']}" if prev else "first run"

    def pct_delta(key):
        if not prev:
            return "", None
        d = cur[key] - prev[key]
        return (f"{d * 100:+.0f} pts {base}", d >= 0) if abs(d) > 1e-9 else (f"no change {base}", None)

    acc_d, acc_g = pct_delta("accuracy")
    fai_d = f"{cur['faithfulness'] - prev['faithfulness']:+.2f} {base}" if prev else ""
    fai_g = None
    if prev and cur["faithfulness"] != prev["faithfulness"]:
        fai_g = cur["faithfulness"] > prev["faithfulness"]
    lat_g = cur["latency_p95_ms"] <= 2000
    return "".join([
        _tile("Accuracy", f"{cur['accuracy']:.0%}", acc_d, acc_g, "decision and denial code both right"),
        _tile("Faithfulness", f"{cur['faithfulness']:.2f}", fai_d, fai_g,
              "member message matches decision, code, policy"),
        _tile("Latency p95", f"{cur['latency_p95_ms']:.1f} ms", "within 2 s budget" if lat_g else "over 2 s budget",
              lat_g, "whole crew, per claim"),
    ])


def _step_chart(runs: list[dict]) -> str:
    """Grouped bars: x = agent step, one bar per run. Inline SVG, values placed from the data."""
    W, H, left, right, top, bottom = 720, 300, 44, 12, 28, 40
    pw, ph = W - left - right, H - top - bottom
    group_w = pw / len(STEPS)
    bar_w = min(36, (group_w - 24) / len(runs))

    def y(v: float) -> float:
        return top + ph * (1 - v)

    parts = [f'<svg viewBox="0 0 {W} {H}" role="img" aria-labelledby="chart-title" class="chart">']
    for t in (0, 0.25, 0.5, 0.75, 1.0):
        parts.append(f'<line class="grid" x1="{left}" x2="{W - right}" y1="{y(t):.1f}" y2="{y(t):.1f}"/>'
                     f'<text class="tick" x="{left - 8}" y="{y(t) + 4:.1f}" text-anchor="end">{t:.2f}</text>')
    parts.append(f'<line class="axis" x1="{left}" x2="{W - right}" y1="{y(0):.1f}" y2="{y(0):.1f}"/>')
    for gi, step in enumerate(STEPS):
        gx = left + gi * group_w + (group_w - bar_w * len(runs) - 2 * (len(runs) - 1)) / 2
        for ri, run in enumerate(runs):
            v = run["by_step"].get(step)
            if v is None:
                continue
            x, h = gx + ri * (bar_w + 2), max(ph * v, 1)
            r = min(4, h)
            # rounded data-end (top), square at the baseline
            d = (f"M{x:.1f},{y(0):.1f} V{y(v) + r:.1f} Q{x:.1f},{y(v):.1f} {x + r:.1f},{y(v):.1f} "
                 f"H{x + bar_w - r:.1f} Q{x + bar_w:.1f},{y(v):.1f} {x + bar_w:.1f},{y(v) + r:.1f} V{y(0):.1f} Z")
            tip = f"{run['run_id']} · {step}: {v:.2f}"
            parts.append(f'<g class="bar" data-tip="{_esc(tip)}"><rect class="hit" x="{x - 1:.1f}" y="{top}" '
                         f'width="{bar_w + 2:.1f}" height="{ph}"/><path class="s{ri + 1}" d="{d}"/></g>')
            parts.append(f'<text class="val" x="{x + bar_w / 2:.1f}" y="{y(v) - 6:.1f}" '
                         f'text-anchor="middle">{v:.2f}</text>')
        parts.append(f'<text class="tick" x="{left + gi * group_w + group_w / 2:.1f}" y="{H - bottom + 18}" '
                     f'text-anchor="middle">{step}</text>')
    parts.append("</svg>")
    return "".join(parts)


def _legend(runs: list[dict]) -> str:
    return "".join(f'<span class="key"><i class="sw s{i + 1}"></i>{_esc(r["run_id"])} '
                   f'<span class="muted">({_esc(r["model"])})</span></span>' for i, r in enumerate(runs))


def _step_table(runs: list[dict]) -> str:
    head = "".join(f"<th>{_esc(r['run_id'])}</th>" for r in runs)
    rows = "".join(f"<tr><td>{s}</td>" + "".join(
        f"<td class='num'>{r['by_step'].get(s, 0):.2f}</td>" for r in runs) + "</tr>" for s in STEPS)
    return f"<table class='data'><thead><tr><th>agent step</th>{head}</tr></thead><tbody>{rows}</tbody></table>"


def _checks_table(runs: list[dict]) -> str:
    head = "".join(f"<th>{_esc(r['run_id'])}</th>" for r in runs)
    rows = []
    for check in CHECKS:
        cells = []
        for r in runs:
            res = [x for x in r["results"] if x["check"] == check.name]
            ok = sum(x["passed"] for x in res)
            status = "pass" if ok == len(res) else "fail"
            label = "PASS" if status == "pass" else "FAIL"
            icon = "✓" if status == "pass" else "✗"
            low, high = wilson(ok, len(res))
            cells.append(f"<td><span class='badge {status}'><b>{icon}</b> {label}</span> "
                         f"<span class='num'>{ok}/{len(res)}</span> "
                         f"<span class='muted num' title='95% confidence interval'>{low:.0%}–{high:.0%}</span></td>")
        rows.append(f"<tr><td>{_esc(check.name)}</td><td class='muted'>{check.agent_step}</td>{''.join(cells)}</tr>")
    return (f"<table class='data'><thead><tr><th>check</th><th>step</th>{head}</tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table>")


def _failures(run: dict) -> str:
    fails = [r for r in run["results"] if not r["passed"]]
    if not fails:
        return f"<p class='muted'>No failures in {_esc(run['run_id'])}.</p>"
    rows = "".join(f"<tr><td>{_esc(r['case_id'])}</td><td class='muted'>{_esc(r['agent_step'])}</td>"
                   f"<td>{_esc(r['check'])}</td><td>{_esc(r['reason'])}</td></tr>" for r in fails)
    return (f"<table class='data'><thead><tr><th>claim</th><th>step</th><th>check</th><th>reason</th></tr></thead>"
            f"<tbody>{rows}</tbody></table>")


CSS = """
.viz-root{color-scheme:light;--surface-1:#fff;--plane:#f9f9f9;--text-primary:#191919;--text-secondary:#666;
 --grid:#e7e7e7;--axis:#c2c2c2;--border:rgba(11,11,11,.10);--s1:#257de0;--s2:#f47230;--s3:#00b894;
 --good:#0aac23;--good-text:#006c10;--critical:#dc3c3d}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;
 --surface-1:#191919;--plane:#0b0b0b;--text-primary:#efefef;--text-secondary:#9c9c9c;--grid:#303030;--axis:#474747;
 --border:rgba(255,255,255,.10);--s1:#338ced;--s2:#e76624;--s3:#00a888;--good-text:#53c556}}
:root[data-theme="dark"] .viz-root{color-scheme:dark;--surface-1:#191919;--plane:#0b0b0b;--text-primary:#efefef;
 --text-secondary:#9c9c9c;--grid:#303030;--axis:#474747;--border:rgba(255,255,255,.10);--s1:#338ced;--s2:#e76624;
 --s3:#00a888;--good-text:#53c556}
*{box-sizing:border-box}body{margin:0}
.viz-root{background:var(--plane);color:var(--text-primary);font:14px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;
 min-height:100vh;padding:28px}
.wrap{max-width:1040px;margin:0 auto}
h1{font-size:22px;margin:0 0 4px}h2{font-size:16px;margin:0 0 4px}
.muted,.sub{color:var(--text-secondary)}.sub{margin:0 0 20px}
.card{background:var(--surface-1);border:1px solid var(--border);border-radius:12px;padding:18px 20px;margin-bottom:16px}
.tiles{display:grid;grid-template-columns:repeat(3,1fr);gap:16px;margin-bottom:16px}
.tile{background:var(--surface-1);border:1px solid var(--border);border-radius:12px;padding:16px 18px}
.tile-label{color:var(--text-secondary);font-size:13px}.tile-value{font-size:32px;font-weight:600;margin:2px 0}
.tile-delta{font-size:13px;color:var(--text-secondary)}.tile-delta.up{color:var(--good-text)}
.tile-delta.down{color:var(--critical)}.tile-note{color:var(--text-secondary);font-size:12px;margin-top:6px}
.legend{display:flex;gap:18px;margin:6px 0 4px;color:var(--text-primary);font-size:13px}
.sw{display:inline-block;width:10px;height:10px;border-radius:2px;margin-right:6px;vertical-align:-1px}
.sw.s1,path.s1{background:var(--s1);fill:var(--s1)}.sw.s2,path.s2{background:var(--s2);fill:var(--s2)}
.sw.s3,path.s3{background:var(--s3);fill:var(--s3)}
.chart{width:100%;height:auto;display:block}.grid{stroke:var(--grid);stroke-width:1}
.axis{stroke:var(--axis);stroke-width:1}.tick{fill:var(--text-secondary);font-size:12px}
.val{fill:var(--text-primary);font-size:11px;font-variant-numeric:tabular-nums}
.hit{fill:transparent}.bar:hover path{opacity:.85}
#tip{position:fixed;pointer-events:none;background:var(--surface-1);color:var(--text-primary);border:1px solid var(--border);
 border-radius:6px;padding:4px 8px;font-size:12px;box-shadow:0 2px 8px rgba(0,0,0,.12);display:none}
table.data{border-collapse:collapse;width:100%;font-size:13px}
table.data th{text-align:left;color:var(--text-secondary);font-weight:500;border-bottom:1px solid var(--axis);padding:6px 8px}
table.data td{border-bottom:1px solid var(--grid);padding:6px 8px;vertical-align:top}.num{font-variant-numeric:tabular-nums}
.badge{display:inline-block;border-radius:4px;padding:1px 7px;font-size:12px;font-weight:600;color:#fff}
.badge.pass{background:var(--good)}.badge.fail{background:var(--critical)}
details{margin-top:10px}summary{cursor:pointer;color:var(--text-secondary);font-size:13px}
@media (max-width:700px){.tiles{grid-template-columns:1fr}.viz-root{padding:14px}}
"""

JS = """
const tip=document.getElementById('tip');
document.querySelectorAll('.bar').forEach(b=>{
 b.addEventListener('mousemove',e=>{tip.textContent=b.dataset.tip;tip.style.display='block';
  tip.style.left=(e.clientX+12)+'px';tip.style.top=(e.clientY-28)+'px';});
 b.addEventListener('mouseleave',()=>{tip.style.display='none';});});
"""


def render(runs: list[dict]) -> str:
    latest = runs[-1]
    names = " vs ".join(r["run_id"] for r in runs)
    cases = len({r["case_id"] for r in latest["results"]})
    return f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>ClaimStream evaluation dashboard</title><style>{CSS}</style></head>
<body><div class="viz-root"><div class="wrap">
<h1>ClaimStream evaluation dashboard</h1>
<p class="sub">Claims crew (Intake → Policy → Decision → Explain) · runs {_esc(names)} · {cases} test claims ·
{len(CHECKS)} checks · latest: {_esc(latest['run_id'])} ({_esc(latest['model'])}, git {_esc(latest['git_sha'])},
{_esc(latest['created_at'])})</p>
<div class="tiles">{_tiles(runs)}</div>
<div class="card"><h2 id="chart-title">Score per eval step, {_esc(names)}</h2>
<p class="muted" style="margin:0">Average check score (0 to 1) for each agent step; "final" covers the whole crew.</p>
<div class="legend">{_legend(runs)}</div>{_step_chart(runs)}
<details><summary>Show as table</summary>{_step_table(runs)}</details></div>
<div class="card"><h2>Checks</h2><p class="muted" style="margin:0 0 8px">PASS means every test claim passed.
The range is the 95% confidence interval for the true pass rate, given how many claims were tested.</p>
{_checks_table(runs)}</div>
<div class="card"><h2>Failures in {_esc(latest['run_id'])}</h2>{_failures(latest)}</div>
</div><div id="tip" role="tooltip"></div></div><script>{JS}</script></body></html>
"""


def load_runs(run_ids: list[str] | None) -> list[dict]:
    store = RunStore()
    ids = run_ids or [r["run_id"] for r in store.list_runs()][-2:]
    if not ids:
        raise SystemExit("no saved runs: run the controller with --save first")
    if len(ids) > MAX_RUNS:
        raise SystemExit(f"show at most {MAX_RUNS} runs at once")
    runs = []
    for run_id in ids:
        record, card = store.load(run_id)
        record["by_step"] = card.by_step()
        runs.append(record)
    return runs


def main(argv: list[str] | None = None) -> Path:
    p = argparse.ArgumentParser()
    p.add_argument("--runs", nargs="+", help="run ids, oldest first (default: last two saved)")
    p.add_argument("--out", type=Path, default=OUT)
    args = p.parse_args(argv)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(render(load_runs(args.runs)))
    print(f"dashboard: {args.out}")
    return args.out


if __name__ == "__main__":
    main()
