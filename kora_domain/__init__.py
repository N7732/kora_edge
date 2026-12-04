"""
kora_domain
===========
PERFORMS: KORA's framework-free core logic. The task state machine (F2) and the
adaptive router (F6) go here.

RULE: nothing in this package may import Django, DRF or any web framework.
It is plain Python, so it can be unit-tested in milliseconds and reused by
workers (F7) without a web server. Enforced by
Core.tests.DomainPurityTests. See docs/decisions/ADR-002.
"""
