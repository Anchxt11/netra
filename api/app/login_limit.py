"""A limit on failed sign-ins, so passwords can't be guessed by trying many.

Counted per address, and per address and account: locking an account for everyone would let a stranger
keep its real owner out. Kept in memory, which fits the single API process this project runs.
"""
import time
from collections import deque

WINDOW_S = 300
PER_ACCOUNT = 5    # wrong passwords for one account from one address
PER_ADDRESS = 30   # wrong passwords from one address, whatever the account
MAX_KEYS = 10_000


class LoginLimit:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.tries: dict[tuple, deque[float]] = {}

    def _recent(self, key: tuple) -> deque[float]:
        q = self.tries.get(key, deque())
        cutoff = self.clock() - WINDOW_S
        while q and q[0] <= cutoff:
            q.popleft()
        if not q:
            self.tries.pop(key, None)
        return q

    def start(self, address: str, username: str) -> int:
        """Call before checking a password. 0: go ahead, and this try now counts, so many at the same moment
        can't slip through together. Otherwise: how many seconds to wait."""
        wait = 0
        for key, most in (((address, username.lower()), PER_ACCOUNT), ((address,), PER_ADDRESS)):
            q = self._recent(key)
            if len(q) >= most:
                wait = max(wait, int(q[0] + WINDOW_S - self.clock()) + 1)
        if wait:
            return wait
        if len(self.tries) >= MAX_KEYS:
            for key in list(self.tries):
                self._recent(key)  # forgets the ones that ran out
        for key in ((address, username.lower()), (address,)):
            self.tries.setdefault(key, deque()).append(self.clock())
        return 0

    def succeeded(self, address: str, username: str):
        """The password was right: its tries no longer count."""
        mine = self.tries.pop((address, username.lower()), deque())
        q = self._recent((address,))
        for _ in range(min(len(mine), len(q))):
            q.pop()
        if not q:
            self.tries.pop((address,), None)


limit = LoginLimit()
