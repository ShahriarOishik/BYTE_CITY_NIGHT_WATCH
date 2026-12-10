"""Natural language rule compiler. **Owner: Member 2.**

Owns English-to-AST compilation, keyword mapping, operator extraction,
nested conditions, AST validation, compilation failure reporting and
required fact extraction.

Pure: it never mutates banking state.
"""

__all__ = ["compiler"]
