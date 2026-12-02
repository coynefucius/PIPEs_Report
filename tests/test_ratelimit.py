import multiprocessing as mp
import time

import pytest

from pipereport.ratelimit import RateLimiter


class FakeClock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def test_never_exceeds_rate_in_memory():
    clk = FakeClock()
    lim = RateLimiter(rate=8, burst=1, clock=clk, sleep=clk.sleep)
    stamps = []
    for _ in range(40):
        lim.acquire()
        stamps.append(clk.t)
    # Any 1-second window holds at most 8 acquisitions (+1 for the boundary token).
    for i, t in enumerate(stamps):
        assert sum(1 for u in stamps[i:] if u < t + 1.0) <= 8
    assert stamps[-1] - stamps[0] == pytest.approx(39 / 8)


def test_burst_allows_initial_tokens_then_paces():
    clk = FakeClock()
    lim = RateLimiter(rate=2, burst=4, clock=clk, sleep=clk.sleep)
    for _ in range(4):
        lim.acquire()
    # state starts with one token; burst caps accumulated tokens, it never pre-fills them
    assert clk.t == pytest.approx(1000.0 + 3 / 2)


def test_rejects_bad_parameters():
    with pytest.raises(ValueError):
        RateLimiter(rate=0)
    with pytest.raises(ValueError):
        RateLimiter(rate=1, burst=0.5)


def test_file_state_shared_with_fake_clock(tmp_path):
    clk = FakeClock()
    a = RateLimiter(rate=4, state_path=tmp_path / "s.json", clock=clk, sleep=clk.sleep)
    b = RateLimiter(rate=4, state_path=tmp_path / "s.json", clock=clk, sleep=clk.sleep)
    for _ in range(4):
        a.acquire()
        b.acquire()
    # 8 acquisitions from two limiters sharing a 4/s budget take 7/4 seconds
    assert clk.t == pytest.approx(1000.0 + 7 / 4)


def _worker(path, n, q):
    lim = RateLimiter(rate=10, state_path=path)
    out = []
    for _ in range(n):
        lim.acquire()
        out.append(time.time())
    q.put(out)


@pytest.mark.slow
def test_cross_process_budget_is_shared(tmp_path):
    path = tmp_path / "shared.json"
    ctx = mp.get_context("spawn")
    q = ctx.Queue()
    procs = [ctx.Process(target=_worker, args=(path, 6, q)) for _ in range(2)]
    for p in procs:
        p.start()
    stamps = sorted(q.get(timeout=30) + q.get(timeout=30))
    for p in procs:
        p.join(timeout=30)
    # 12 requests at 10/s shared must span at least ~1.1 s (would be ~0.5 s if not shared)
    assert stamps[-1] - stamps[0] >= 1.0
    for i, t in enumerate(stamps):
        assert sum(1 for u in stamps[i:] if u < t + 1.0) <= 11


def test_cooldown_pauses_all_limiters_sharing_state(tmp_path):
    clk = FakeClock()
    a = RateLimiter(rate=8, state_path=tmp_path / "s.json", clock=clk, sleep=clk.sleep)
    b = RateLimiter(rate=8, state_path=tmp_path / "s.json", clock=clk, sleep=clk.sleep)
    a.acquire()
    a.cooldown(600)
    start = clk.t
    b.acquire()  # a different worker must also wait out the cooldown
    assert clk.t - start == pytest.approx(600)
