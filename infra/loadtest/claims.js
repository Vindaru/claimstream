// Plan 5.5: load test for claim intake through the load balancer.
//
//   docker run --rm --network claimstream_default -v "$PWD/infra/loadtest:/scripts" grafana/k6:1.4.2 \
//     run -e RATE=15 -e DURATION=60s -e BASE=http://load-balancer /scripts/claims.js
//
// RATE claims per second arrive at a constant rate (an open model: arrivals do not slow down when the
// system does, like real traffic). 10% of claims are sent twice with the same Idempotency-Key, as a
// client retry would be; the second answer must be the stored one (Idempotent-Replayed: true).
import http from 'k6/http';
import { check } from 'k6';
import exec from 'k6/execution';
import { Counter } from 'k6/metrics';

const RATE = Number(__ENV.RATE || 15);
const DURATION = __ENV.DURATION || '60s';
const BASE = __ENV.BASE || 'http://localhost:8080';
const RETRY_SHARE = Number(__ENV.RETRY_SHARE || 0.1);
const RUN = __ENV.RUN || String(Math.floor(Date.now() / 1000) % 100000).padStart(5, '0');

const replayed = new Counter('claims_replayed_ok');

export const options = {
  scenarios: {
    claims: {
      executor: 'constant-arrival-rate',
      rate: Math.round(RATE * 10), timeUnit: '10s', duration: DURATION,   // per 10 s, so 1.4/s works
      preAllocatedVUs: Math.max(10, RATE * 2), maxVUs: Math.max(50, RATE * 10),
    },
  },
  thresholds: {
    'http_req_failed': ['rate<0.01'],                          // under 1% errors
    'http_req_duration{kind:submit}': ['p(95)<300'],           // SLO: p95 under 300 ms
    'checks': ['rate>0.99'],
  },
  summaryTrendStats: ['avg', 'med', 'p(95)', 'p(99)', 'max'],
};

export default function () {
  const n = exec.scenario.iterationInTest;
  const claimId = `CLM-${RUN}${String(n).padStart(6, '0')}`;
  const body = JSON.stringify({
    claimId,
    memberId: `M-9${RUN}${String(n).padStart(6, '0')}`,    // synthetic covered member (ReferenceData)
    // Spread over both contracted providers and 300 days: one provider seeing 25+ patients in a day
    // trips the provider visit-limit rule (fraud signal), which would make every claim PENDED.
    providerNpi: n % 2 === 0 ? '1234567890' : '9876543210',
    dateOfService: new Date(Date.UTC(2026, 0, 1) + (Math.floor(n / 2) % 300) * 86400000).toISOString().slice(0, 10),
    lines: [{ lineNumber: 1, cptCode: '99213', billed: 150.0 }],
  });
  const params = { headers: { 'Content-Type': 'application/json', 'Idempotency-Key': `lt-${claimId}` } };

  const first = http.post(`${BASE}/api/v1/claims`, body, { ...params, tags: { kind: 'submit' } });
  check(first, { 'submitted: 201': (r) => r.status === 201 });

  if (Math.random() < RETRY_SHARE) {
    const again = http.post(`${BASE}/api/v1/claims`, body, { ...params, tags: { kind: 'retry' } });
    const ok = check(again, {
      'retry: same status': (r) => r.status === first.status,
      'retry: answered from the stored result': (r) => r.headers['Idempotent-Replayed'] === 'true',
    });
    if (ok) replayed.add(1);
  }
}
