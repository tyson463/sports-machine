# Change VERSION whenever the engine's logic or weights change.
VERSION = "2026-12-08-b"

HISTORY = [
    ("2026-12-05", "baseline", "Engine, Elo, form and venue, odds blend"),
    ("2026-12-08-a", "win mode v1",
     "Goals in venue rating, strict win mode (70% blend), challenger, "
     "risk detector, value check"),
    ("2026-12-08-b", "trap and evidence reliability",
     "Unified trap score in daily picks; provenance-aware reliability scoring; "
     "malformed evidence fails closed"),
]
