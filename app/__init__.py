"""Night Watch -- the bank's real-time rule engine.

Four modules, four owners:

* ``app.gateway``  -- Member 1: HTTP, sessions, sequencing, caching.
* ``app.compiler`` -- Member 2: English to AST.
* ``app.features`` -- Member 3: built-in facts and historical features.
* ``app.engine``   -- Member 4: evaluation and banking mechanics.

``app.core`` holds the shared models and contracts that every module depends
on. It imports nothing from the four modules above.
"""

__all__ = ["compiler", "core", "engine", "features", "gateway"]
