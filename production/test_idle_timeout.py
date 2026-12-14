import json, os, queue, subprocess, sys, time, unittest
from pathlib import Path

from production_adapter import IDLE_TIMEOUT_ENV, idle_timeout_from_env, make_ask, serve


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class EchoServer:
    def __init__(self, clock, step=0.0):
        self.clock, self.step, self.seen = clock, step, []

    def handle(self, message):
        self.seen.append(message)
        self.clock.now += self.step
        return {'jsonrpc': '2.0', 'id': message.get('id'), 'result': {}}


class FeedQueue:
    """Hands out queued lines, then advances the fake clock on each empty poll."""

    def __init__(self, clock, lines, tick=10.0):
        self.clock, self.lines, self.tick, self.empty_polls = clock, list(lines), tick, 0

    def get(self, timeout=None):
        if self.lines:
            return self.lines.pop(0)
        self.empty_polls += 1
        self.clock.now += self.tick
        if self.empty_polls > 1000:
            raise AssertionError('serve() kept running with no idle limit and no end of input')
        raise queue.Empty


def line(ident):
    return (json.dumps({'jsonrpc': '2.0', 'id': ident, 'method': 'ping'}) + '\n').encode()


class IdleTimeoutEnv(unittest.TestCase):
    def test_default_has_no_limit(self):
        self.assertIsNone(idle_timeout_from_env({}))
        self.assertIsNone(idle_timeout_from_env({IDLE_TIMEOUT_ENV: ''}))
        self.assertIsNone(idle_timeout_from_env({IDLE_TIMEOUT_ENV: '0'}))

    def test_accepts_range(self):
        self.assertEqual(idle_timeout_from_env({IDLE_TIMEOUT_ENV: '60'}), 60)
        self.assertEqual(idle_timeout_from_env({IDLE_TIMEOUT_ENV: ' 3600 '}), 3600)
        self.assertEqual(idle_timeout_from_env({IDLE_TIMEOUT_ENV: '604800'}), 604800)

    def test_rejects_bad_values(self):
        for raw in ('59', '604801', '-5', '1.5', 'abc', '1e3'):
            with self.subTest(raw=raw), self.assertRaises(SystemExit):
                idle_timeout_from_env({IDLE_TIMEOUT_ENV: raw})


class Serve(unittest.TestCase):
    def test_no_limit_keeps_answering_past_five_minutes(self):
        clock = FakeClock()
        server = EchoServer(clock, step=400.0)  # every request takes longer than the old 300 s lifetime
        sent = []
        serve(server, FeedQueue(clock, [line(1), line(2), line(3), b'']), sent.append, None, clock)
        self.assertEqual([v['id'] for v in sent], [1, 2, 3])
        self.assertGreater(clock.now, 300)

    def test_end_of_input_stops(self):
        clock = FakeClock()
        sent = []
        serve(EchoServer(clock), FeedQueue(clock, [line(1), b'', line(2)]), sent.append, None, clock)
        self.assertEqual([v['id'] for v in sent], [1])

    def test_idle_limit_stops_after_quiet_period(self):
        clock = FakeClock()
        feed = FeedQueue(clock, [line(1)], tick=10.0)
        sent = []
        serve(EchoServer(clock), feed, sent.append, 60, clock)
        self.assertEqual([v['id'] for v in sent], [1])
        self.assertGreaterEqual(clock.now, 60)
        self.assertLess(feed.empty_polls, 10)

    def test_idle_limit_restarts_after_long_job(self):
        clock = FakeClock()
        server = EchoServer(clock, step=500.0)  # job longer than the idle limit must not end the session
        sent = []
        serve(server, FeedQueue(clock, [line(1), line(2), b''], tick=1.0), sent.append, 60, clock)
        self.assertEqual([v['id'] for v in sent], [1, 2])

    def test_ask_without_deadline_uses_approval_wait(self):
        incoming = queue.Queue()
        incoming.put(json.dumps({'jsonrpc': '2.0', 'id': 'bounded-mcp-approval-1', 'result': {'action': 'accept'}}).encode())
        reply = make_ask(incoming, [None], lambda v: None)('elicitation/create', {})
        self.assertEqual(reply['result']['action'], 'accept')
        reply = make_ask(queue.Queue(), None, lambda v: None)
        self.assertTrue(callable(reply))


class ProcessStaysUp(unittest.TestCase):
    def test_bad_env_value_refuses_to_start(self):
        root = Path(__file__).resolve().parent
        env = dict(os.environ, **{IDLE_TIMEOUT_ENV: 'abc'})
        proc = subprocess.run([sys.executable, '-B', str(root / 'production_adapter.py')], input='', cwd=root,
                              capture_output=True, text=True, timeout=20, env=env)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn(IDLE_TIMEOUT_ENV, proc.stderr)


if __name__ == '__main__':
    unittest.main()
