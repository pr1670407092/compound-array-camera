"""trackbench: a reproducible faint-target detection/tracking benchmark.

Modules
-------
synth    real-background 12-bit sequences with a documented sensor model
methods  score maps, detectors, calibration and the eight methods
track    global-nearest-neighbour + Kalman tracker
run      end-to-end benchmark driver
report   figures and markdown report
"""

__all__ = ["synth", "methods", "track", "run", "report"]
__version__ = "0.1.0"
