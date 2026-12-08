# Change VERSION whenever the engine's logic or weights change.
VERSION = "2026-12-08-d"

HISTORY = [
    ("2026-12-05", "baseline", "Engine, Elo, form and venue, odds blend"),
    ("2026-12-08-a", "win mode v1",
     "Goals in venue rating, strict win mode (70% blend), challenger, "
     "risk detector, value check"),
    ("2026-12-08-b", "trap and evidence reliability",
     "Unified trap score in daily picks; provenance-aware reliability scoring; "
     "malformed evidence fails closed"),
    ("2026-12-08-c", "trap-aware bad day gate",
     "Day-level risk gate now considers concentration of TRAP-rated fixtures"),
    ("2026-12-08-d", "evidence vault",
     "Daily picks archive decision snapshots in a hash-chained SQLite vault"),
]
