"""Paid calls and retries stop at the wall-clock boundary without story actions."""
import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

import library  # noqa: F401
from engine.agent import ChatProvider, Decision, MockProvider, ProviderPaused
from engine.checkpoint import snapshot_world
from engine.prompt import tool_specs
from engine.seed import build
from stories.agent_loop import play
from stories.paid_window import BEIJING, require_off_peak


def moment(hour, minute=0, day=12, month=11, year=2026):
    return dt.datetime(year, month, day, hour, minute, tzinfo=BEIJING)


class PaidWindowTests(unittest.TestCase):
    def test_beijing_boundaries_and_two_minute_margin(self):
        for hour, minute in ((0, 0), (8, 57), (12, 0), (13, 57), (18, 0), (23, 59)):
            require_off_peak(moment(hour, minute))
        for hour, minute, resume in ((8, 58, 12), (9, 0, 12), (11, 59, 12),
                                      (13, 58, 18), (14, 0, 18), (17, 59, 18)):
            with self.subTest(hour=hour, minute=minute), self.assertRaises(ProviderPaused) as caught:
                require_off_peak(moment(hour, minute).astimezone(dt.timezone.utc))
            self.assertEqual(dt.datetime.fromisoformat(caught.exception.resume_after).hour, resume)
        with self.assertRaises(ValueError):
            require_off_peak(dt.datetime(2026, 11, 12, 13))

    def test_weekends_holidays_and_unknown_years(self):
        require_off_peak(moment(10, day=14, month=2))  # makeup Saturday still off-peak by user rule
        require_off_peak(moment(15, day=17, month=2))
        require_off_peak(moment(10, day=4, month=5))
        with self.assertRaises(ProviderPaused):
            require_off_peak(moment(10, day=1, month=1, year=2027))

    def test_peak_has_zero_http_attempts_and_retry_cannot_cross_into_peak(self):
        provider = ChatProvider('deepseek-flash', retries=3,
                                request_gate=lambda: require_off_peak(moment(14)))
        with patch('urllib.request.urlopen') as network, self.assertRaises(ProviderPaused) as caught:
            provider.decide([], tool_specs())
        network.assert_not_called()
        self.assertEqual(caught.exception.attempts_made, 0)
        clock = iter([moment(13, 57), moment(14)])
        provider.request_gate = lambda: require_off_peak(next(clock))
        with patch('urllib.request.urlopen', side_effect=urllib.error.URLError('temporary')) as network, \
             patch('engine.agent.time.sleep'), self.assertRaises(ProviderPaused) as caught:
            provider.decide([], tool_specs())
        self.assertEqual(network.call_count, 1)
        self.assertEqual(caught.exception.attempts_made, 1)

    def test_pause_preserves_causal_checkpoint_and_resumes_without_consuming_an_opportunity(self):
        data = {'story': 'window', 'start_clock': 600,
                'places': [{'id': 'room', 'name': '屋内'}],
                'people': [{'id': 'a', 'name': '甲', 'parent': 'room'}], 'objects': []}
        import yaml
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            seed = home/'seed.yml'
            seed.write_text(yaml.safe_dump(data, allow_unicode=True), encoding='utf-8')
            common = dict(model='deepseek-flash', seed_path=seed, order=('a',),
                          summary=lambda run: {'结局': '预算观察'}, title='时段测试', time_aware=True)
            first = play(**common, turns_each=1, provider=MockProvider([Decision('wait', {})]),
                         artifact_dir=home/'first')
            source = home/'first'/'run.json'
            original = source.read_bytes()
            provider = ChatProvider('deepseek-flash')
            with patch('urllib.request.urlopen') as network:
                paused = play(**common, turns_each=2, provider=provider,
                              request_gate=lambda: require_off_peak(moment(14)),
                              resume_from=source, artifact_dir=home/'paused')
            network.assert_not_called()
            self.assertEqual(paused.status, 'off_peak_pause')
            self.assertEqual(paused.cursor, first.cursor)
            self.assertEqual(paused.log.to_json(), first.log.to_json())
            self.assertEqual(snapshot_world(paused.world), snapshot_world(first.world))
            self.assertEqual(paused.history, first.history)
            self.assertEqual(paused.scheduler, first.scheduler)
            self.assertEqual(source.read_bytes(), original)
            self.assertFalse(paused.failure['usage_unknown'])
            self.assertEqual(len(paused.items), len(first.items))
            self.assertEqual({p.name for p in (home/'paused').iterdir()},
                             {'run.json', 'context.md', 'transcript.md', 'events.jsonl'})
            saved = json.loads((home/'paused'/'run.json').read_text(encoding='utf-8'))
            self.assertEqual(saved['failure']['resume_after'], moment(18).isoformat())
            resumed = play(**common, turns_each=2, provider=MockProvider([Decision('wait', {})]),
                           resume_from=home/'paused'/'run.json', artifact_dir=home/'resumed')
            self.assertEqual(resumed.cursor, first.cursor + 1)
            self.assertEqual(resumed.log.to_json()[:len(first.log)], first.log.to_json())


if __name__ == '__main__':
    unittest.main()
