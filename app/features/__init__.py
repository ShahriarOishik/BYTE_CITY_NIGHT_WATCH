"""Facts and historical features. **Owner: Member 3.**

Owns event history access, built-in facts, the historical feature registry,
time-window calculations, count/sum/maximum/distinct aggregations and the
missing fact semantics.

Read-only: it computes facts against pre-event state and never mutates
banking state.
"""

__all__ = ["features"]
