import copy
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import tempfile
import unittest

from scripts.story_reader import extract, generate


def fixture():
    return {'status': 'operator_checkpoint',
            'checkpoint': {'state': {'world': {'date': '2026-03-16', 'clock': 1980,
                'entities': [{'id': 'a', 'name': '陈默'}, {'id': 'b', 'name': '林瑶'}]}},
                'history': {'a': [{'reasoning_content': 'HIDDEN_REASONING_SENTINEL'}]}},
            'sessions': [{'content': 'PRIVATE_SESSION_SENTINEL', 'reasoning_content': 'HIDDEN_REASONING_SENTINEL'}],
            'items': []}


def turn(verb='speak', ok=True, args=None, **extra):
    return {'kind': 'turn', 'actor': 'a', 'verb': verb, 'ok': ok, 'at': 500,
            'raw': json.dumps({'function': {'name': verb, 'arguments': json.dumps(args or {'text': '我听见了。'})}}),
            'texts': ['本人结果'], 'prompt': {'turn': '本轮可见原话', 'system': 'SYSTEM_SECRET',
              'request_messages': [{'reasoning_content': 'HIDDEN_REASONING_SENTINEL'}]},
            'request_messages': [{'reasoning_content': 'HIDDEN_REASONING_SENTINEL'}],
            'reasoning_content': 'HIDDEN_REASONING_SENTINEL', **extra}


class Parser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.scripts, self.current = [], [], None
    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))
        if tag == 'script':
            self.current = []
    def handle_data(self, data):
        if self.current is not None:
            self.current.append(data)
    def handle_endtag(self, tag):
        if tag == 'script' and self.current is not None:
            self.scripts.append(''.join(self.current))
            self.current = None


class StoryReaderTests(unittest.TestCase):
    def generate(self, saved, title='《十二日旧约》：次晨九点'):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        home = Path(directory.name)
        source = home/'evidence'/'run.json'
        source.parent.mkdir()
        source.write_text(json.dumps(saved, ensure_ascii=False), encoding='utf8')
        # Preserve all four source artifacts, not only run.json.
        for name in ('context.md', 'transcript.md', 'events.jsonl'):
            (source.parent/name).write_bytes(('原始证据'+name).encode('utf8'))
        before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.parent.iterdir()}
        result = generate(source, home/'reader', title)
        after = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in source.parent.iterdir()}
        self.assertEqual(before, after)
        return result, result.read_text(encoding='utf8')

    def test_allowlist_excludes_reasoning_session_system_and_unknown_fields(self):
        saved = fixture()
        saved['items'] = [turn()]
        saved['unknown'] = {'secret': 'UNKNOWN_FIELD_SENTINEL'}
        _, page = self.generate(saved)
        for forbidden in ('HIDDEN_REASONING_SENTINEL', 'PRIVATE_SESSION_SENTINEL',
                          'SYSTEM_SECRET', 'UNKNOWN_FIELD_SENTINEL', 'reasoning_content', 'request_messages'):
            self.assertNotIn(forbidden, page)
        self.assertIn('本轮可见原话', page)
        self.assertIn('完整保留会话与工具表见原始 context.md', page)
        self.assertIn('不是全场共有知识', page)

    def test_utf8_offline_and_xss_is_literal_text_not_markup(self):
        payload = '</script><img src=x onerror=alert(1)>中文<&'
        saved = fixture()
        saved['items'] = [turn(args={'text': payload})]
        path, page = self.generate(saved, title='<svg onload=alert(2)>中文')
        parser = Parser()
        parser.feed(page)
        self.assertEqual(len(parser.scripts), 2)
        data = json.loads(parser.scripts[0])
        self.assertEqual(data['rows'][0]['body'], payload)
        self.assertEqual(data['title'], '<svg onload=alert(2)>中文')
        self.assertFalse(any(tag in ('img', 'svg', 'iframe', 'link') for tag, _ in parser.tags))
        self.assertFalse(any('src' in attrs or 'href' in attrs for _, attrs in parser.tags))
        self.assertNotIn('innerHTML', page)
        self.assertNotIn('fetch(', page)
        self.assertIn('textContent', page)
        self.assertIn(b'\xe4\xb8\xad\xe6\x96\x87', path.read_bytes())

    def test_failed_speech_and_unexecuted_batch_never_become_dialogue(self):
        saved = fixture()
        saved['status'] = 'provider_failed'
        saved['items'] = [turn(ok=False, args={'text': 'FAILED_ATTEMPT_SENTINEL'}, reason='未执行'),
                          turn(verb='-', ok=False, raw=json.dumps([
                              {'name': 'announce', 'arguments': {'text': 'UNEXECUTED_BATCH_SENTINEL'}},
                              {'name': 'wait', 'arguments': {}}]), reason='整批无法解析')]
        _, page = self.generate(saved)
        self.assertNotIn('FAILED_ATTEMPT_SENTINEL', page)
        self.assertNotIn('UNEXECUTED_BATCH_SENTINEL', page)
        data = extract(saved, '探针')
        self.assertTrue(all(r['kind'] == '拒绝或失败' for r in data['rows']))
        self.assertIn('调用中断', data['status'])
        self.assertIn('未提交', data['boundary'])

    def test_private_public_reflection_and_success_only_match_actual_tool(self):
        saved = fixture()
        saved['items'] = [turn(args={'text': '私下原话', 'to': 'b'}, to='b'),
                          turn('announce', args={'text': '公开原话'}),
                          turn('reflect', args={'statement': '这是我的判断，不一定对', 'source': '本人原话'}),
                          turn(raw=json.dumps({'function': {'name': 'wait', 'arguments': '{"text":"WRONG_TOOL"}'}}))]
        rows = extract(saved, '探针')['rows']
        self.assertEqual([r['kind'] for r in rows[:3]], ['私话', '公开对白', '私人反思'])
        self.assertEqual(rows[0]['label'], '陈默 → 林瑶')
        self.assertNotIn('WRONG_TOOL', json.dumps(rows))

    def test_world_without_perception_cannot_invent_details_and_repeat_is_switchable(self):
        saved = fixture()
        saved['items'] = [{'kind': 'world', 'at': 500, 'what': 'UNSEEN_SECRET_EFFECT', 'perceived': []},
                          turn('read', args={'target': '纸册'}, target='纸册'),
                          turn('read', args={'target': '纸册'}, target='纸册'),
                          turn('read', args={'target': '纸册'}, target='纸册', texts=['后来真正改变的内容'])]
        data = extract(saved, '探针')
        self.assertNotIn('UNSEEN_SECRET_EFFECT', json.dumps(data))
        self.assertIn('没有角色收到感知', data['rows'][0]['body'])
        self.assertEqual([r['secondary'] for r in data['rows'][1:]], [False, True, False])

    def test_block_fallback_is_whitelisted_and_sort_uses_actual_settlement_time(self):
        saved = fixture()
        saved['items'] = [turn('move', prompt={}, context={
            'glance': {'time': '08:20', 'place': '街口', 'hands': ['纸册'], 'here': [],
                       'reasoning_content': 'HIDDEN_REASONING_SENTINEL'},
            'beliefs': ['个人旧信念'], 'recent': ['本人收到的消息'],
            'reasoning_content': 'HIDDEN_REASONING_SENTINEL'}, started_at=500, finished_at=510),
            {'kind': 'world', 'at': 505, 'perceived': [['b', '实际收到门声']]}]
        data = extract(saved, '探针')
        self.assertEqual(data['rows'][0]['kind'], '世界感知')
        self.assertIn('本人收到的消息', data['rows'][1]['context'])
        self.assertNotIn('HIDDEN_REASONING_SENTINEL', json.dumps(data))

    def test_output_is_separate_exclusive_and_source_must_be_sealed(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            source = home/'source'/'run.json'
            source.parent.mkdir()
            source.write_text(json.dumps(fixture()), encoding='utf8')
            for bad in (source.parent, home/'runs'/'reader', home/'RUNS'/'reader'):
                with self.assertRaises(ValueError):
                    generate(source, bad)
            generate(source, home/'reader')
            with self.assertRaises(FileExistsError):
                generate(source, home/'reader')
            saved = fixture()
            saved['status'] = 'running'
            source.write_text(json.dumps(saved), encoding='utf8')
            with self.assertRaises(ValueError):
                generate(source, home/'new-reader')
