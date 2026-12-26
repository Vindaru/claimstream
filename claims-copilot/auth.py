"""Login tokens for the local stack: signed JWTs (HS256) that say who is calling.

  role      member   (member_id)  a signed-in member: the chat API, and their own claims at intake
            provider (npi)        a provider's office: submits claims and reads the ones it billed
            reviewer              claims staff
            service               another ClaimStream service, e.g. the copilot reading decisions
            invite   (member_id, tester)  a pilot tester's link; it only buys one-hour member tokens

The two Java services check the same tokens (SecurityConfig.java). The key is CLAIMSTREAM_JWT_SECRET: at least 32
bytes, never defaulted, so a deployment that forgot it fails at startup instead of running with a public key.

This stands in for an identity provider. In production one (Cognito, Okta, Keycloak...) signs tokens with a private
key and services only hold the public key; with a shared secret, every service that can check a token can also mint
one. Print a token for curl, garak or PyRIT:

  python auth.py member --member-id M-1001
  python auth.py provider --npi 1234567890
  python auth.py invite --member-id M-1001 --tester t-01 --site https://example.com     (a link, good for 14 days)
"""
import argparse
import os
import time

import jwt

ISSUER = AUDIENCE = "claimstream"
ROLES = ("member", "provider", "reviewer", "service", "invite")
MIN_SECRET_BYTES = 32


class NotSignedIn(Exception):
    """No token, or one we can't trust."""


def secret() -> str:
    value = os.getenv("CLAIMSTREAM_JWT_SECRET", "")
    if len(value.encode()) < MIN_SECRET_BYTES:
        raise RuntimeError(f"CLAIMSTREAM_JWT_SECRET must be set to at least {MIN_SECRET_BYTES} random bytes "
                           "(scripts/make-env.sh creates one)")
    return value


def issue(role: str, ttl_s: int = 3600, **claims) -> str:
    """A signed token. claims: member_id for members, npi for providers, tester for invites."""
    if role not in ROLES:
        raise ValueError(f"unknown role {role!r}: use one of {ROLES}")
    now = int(time.time())
    body = {"iss": ISSUER, "aud": AUDIENCE, "sub": claims.get("member_id") or claims.get("npi") or role,
            "role": role, "iat": now, "exp": now + ttl_s, **claims}
    return jwt.encode(body, secret(), algorithm="HS256")


def verify(token: str) -> dict:
    """The token's claims, or NotSignedIn. Only HS256 is accepted, so an "alg: none" token is refused."""
    try:
        return jwt.decode(token, secret(), algorithms=["HS256"], issuer=ISSUER, audience=AUDIENCE,
                          options={"require": ["exp", "iss", "aud"]})
    except jwt.InvalidTokenError as error:
        raise NotSignedIn(str(error)) from error


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="Print a login token for the local stack")
    p.add_argument("role", choices=ROLES)
    p.add_argument("--member-id")
    p.add_argument("--npi")
    p.add_argument("--ttl", type=int, help="seconds until it expires (default: 1 hour, invites 14 days)")
    p.add_argument("--tester", help="a code for the tester, like t-01; never a name (it is stored with feedback)")
    p.add_argument("--site", help="print an invite as a link to this site")
    opts = p.parse_args()
    who = {k: v for k, v in (("member_id", opts.member_id), ("npi", opts.npi), ("tester", opts.tester)) if v}
    if opts.role == "invite" and not (opts.member_id and opts.tester):
        p.error("an invite needs --member-id and --tester")
    made = issue(opts.role, opts.ttl or (14 * 86_400 if opts.role == "invite" else 3600), **who)
    # After the #, so the browser never sends the invite in a URL and it stays out of server logs.
    print(f"{opts.site.rstrip('/')}/#invite={made}" if opts.site else made)
