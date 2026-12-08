"""The first-pass harness (emc.py, unchanged) with ONLY the Unicorn IT-state
correction added, so the v1 measurements can be re-judged in isolation:
    python3 v1fix.py   # runs measure.py on it (requires EMC_IPL_PATH)
"""
import emc
from itfix import ItTracker, thumb_len

_orig_init, _orig_code = emc.Emc.__init__, emc.Emc._on_code


def _init(self, *a, **k):
    self.it = None
    _orig_init(self, *a, **k)
    self.it = ItTracker(self.uc, thumb_len(self.uc))


def _code(self, uc, addr, size, u):
    if self.it is not None and self.it.on_code(addr, size):
        return
    return _orig_code(self, uc, addr, size, u)


emc.Emc.__init__ = _init
emc.Emc._on_code = _code

if __name__ == "__main__":
    import measure
    measure.task2_fidelity(); print(); measure.task3_overflow(); print(); measure.task4_sweep()
