# Cortext1 Pulse

Pulse Monitor observes Spine and OpenClaw, records incidents and sends alerts to approved destinations. The first delivery runs with heartbeats explicitly disabled. Monitor reports that independent coverage is disabled and can still evaluate health, record evidence and use its primary alert path. A later deployment can add the off-host Deadman to detect silence and send fallback alerts.

- [High-Level Design and diagrams](specs/HLD.md)
- [Leaf Specifications](specs/leaves/INDEX.md)
- [Machine Contracts, schemas and fixtures](contracts/INDEX.md)
- [Interface Specifications](specs/interfaces/INDEX.md)
- [Conformance Requirements](specs/conformance/INDEX.md) and [requirements traceability](specs/TRACEABILITY.md)
- [Design decisions](DECISIONS.md)
- [Implementation plan, review results and approval status](docs/implementation-plan.md)
- [Roadmap](docs/roadmap.md) and [source observations](docs/evidence/orientation.md)

Run `python3 scripts/validate_spec.py` from the project root with `jsonschema` installed to check the specifications, fixtures, signatures and links offline.
