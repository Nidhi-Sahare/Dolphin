"""Public demonstration fixtures. The planner receives only the observation panel."""
from causaltwin import Evidence

# Fixed example panels are illustrative inputs, independent of held-out evaluation.
FIXTURES = {
    "sensor": ("Sensor fault", (
        Evidence("frequency", 4.96), Evidence("reference", .62), Evidence("gain_check", 1.15))),
    "structural": ("Stiffness loss", (
        Evidence("frequency", 4.08), Evidence("reference", .89), Evidence("gain_check", 1.))),
    "ambiguous": ("Incomplete evidence", (
        Evidence("frequency", 4.31), Evidence("reference", .89, "unreliable"))),
    "both": ("Mixed symptoms", (
        Evidence("frequency", 4.69), Evidence("reference", .89), Evidence("gain_check", 1.15))),
}
