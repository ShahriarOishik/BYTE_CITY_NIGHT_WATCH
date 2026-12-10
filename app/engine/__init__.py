"""Rule evaluation and banking mechanics. **Owner: Member 4.**

Owns deterministic condition evaluation, rule priorities and stop flags, the
banking decision pipeline, the ledger, account freezes, holds and analyst
capacity, analyst verdicts, internal transfers and response generation.

The banking engine owns every mutation of balances, holds, freezes and
verdicts.
"""

__all__ = ["banking", "evaluator"]
