"""Metis telemetry: the one place every operational signal lands.

Producers stay where the work happens (request diagnostics, console performance,
structured logging, processing trace, publication evidence, publish refusals and
the Storeopdracht). They all feed this hub, which owns the event model, the
correlation context, bounded local storage, safe error fingerprints, analysis,
remediation guidance and the Inzicht system tab. Operational evidence only: never
domain state, never an authority.
"""
