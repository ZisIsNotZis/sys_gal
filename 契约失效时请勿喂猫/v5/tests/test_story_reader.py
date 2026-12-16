import copy
import hashlib
from html.parser import HTMLParser
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from scripts.story_reader import add_bookmarks, extract, generate, main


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
    def test_new_lived_actions_have_labels_without_inventing_introduction_dialogue(self):
        saved = fixture()
        saved['items'] = [turn('introduce', args={'name': '许宁', 'to': 'b'}),
                          turn('consume', target='封装饼干'), turn('leave_scene'),
                          turn('reenter_scene'), turn('speak', args={'text': '你好', 'name': 'UNUSED_NAME_SENTINEL'})]
        rows = extract(saved, '原始动作')['rows']
        self.assertIn('自报称呼 · 许宁', rows[0]['body'])
        self.assertEqual(rows[0]['kind'], '实际动作')
        self.assertNotIn('我叫许宁', rows[0]['body'])
        self.assertEqual(rows[0]['results'], ['本人结果'])
        self.assertIn('用尽单份食饮', rows[1]['label'])
        self.assertIn('离开场景', rows[2]['label'])
        self.assertIn('自主返场', rows[3]['label'])
        self.assertNotIn('UNUSED_NAME_SENTINEL', json.dumps(rows, ensure_ascii=False))

    def generate(self, saved, title='《契约失效时请勿喂猫》：次晨九点', bookmarks=None):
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
        result = generate(source, home/'reader', title, bookmarks)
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

    def test_resource_extension_is_visible_to_the_reader_without_becoming_character_knowledge(self):
        saved = fixture()
        saved['items'] = [
            {'kind': 'maintenance', 'maintenance_type': 'affordance_repair', 'at': 500,
             'reason': '新增六份食材和两台设备，旧承诺保留', 'perceived': [],
             'changes': [{'op': 'add_preparation_supply', 'entity': 'INTERNAL_RESOURCE_ID'}],
             'reasoning_content': 'HIDDEN_REASONING_SENTINEL'},
            turn('prepare', args={'target': '红袋冲调粥', 'with': '热水机'}, target='红袋冲调粥')]
        rows = extract(saved, '资源条件')['rows']
        self.assertEqual(rows[0]['kind'], '实验条件扩展')
        self.assertIn('新增六份食材和两台设备', rows[0]['body'])
        self.assertIn('非人物知识', rows[0]['body'])
        self.assertIn('没有角色收到感知', rows[0]['body'])
        self.assertEqual(rows[1]['label'], '陈默 · 准备单份食饮')
        self.assertEqual(rows[1]['tool']['with'], '热水机')
        self.assertNotIn('INTERNAL_RESOURCE_ID', json.dumps(rows))
        self.assertNotIn('HIDDEN_REASONING_SENTINEL', json.dumps(rows))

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

    def test_bookmark_resolves_to_first_existing_record_at_or_after_requested_time(self):
        saved = fixture()
        saved['items'] = [turn(at=500), turn('read', at=510)]
        data = extract(saved, '片段定位')
        add_bookmarks(data, ['已有原话=2026-03-16 08:20', '中间时刻=2026-03-16 08:21'])
        self.assertEqual(data['bookmarks'], [
            {'label': '已有原话', 'record': 0, 'when': '2026-03-16 08:20'},
            {'label': '中间时刻', 'record': 1, 'when': '2026-03-16 08:30'}])
        self.assertEqual(data['rows'][1]['anchor'], 'record-1')
        self.assertEqual(len(data['rows']), len(saved['items']))

    def test_bookmark_rejects_bad_or_outside_times_and_default_projection_is_unchanged(self):
        saved = fixture()
        saved['items'] = [turn(at=500), turn(at=510)]
        original = extract(saved, '默认')
        for bad in ('无日期', '=2026-03-16 08:20', '早=2026-03-16 08:19',
                    '晚=2026-03-16 08:31', '错=2026-02-30 08:20', '格式=2026-3-16 8:20'):
            data = copy.deepcopy(original)
            with self.subTest(bookmark=bad), self.assertRaises(ValueError):
                add_bookmarks(data, [bad])
            self.assertEqual(data, original)
        add_bookmarks(original, [])
        self.assertNotIn('bookmarks', original)
        self.assertTrue(all('anchor' not in row for row in original['rows']))

    def test_bookmark_label_is_literal_safe_and_can_locate_hidden_repeat_without_new_context(self):
        saved = fixture()
        saved['items'] = [turn('read', at=500), turn('read', at=510)]
        label = '</script><img src=x onerror=alert(1)>片段'
        _, page = self.generate(saved, bookmarks=[label+'=2026-03-16 08:30'])
        parser = Parser()
        parser.feed(page)
        data = json.loads(parser.scripts[0])
        self.assertEqual(data['bookmarks'][0]['label'], label)
        self.assertEqual(data['bookmarks'][0]['record'], 1)
        self.assertTrue(data['rows'][1]['secondary'])
        self.assertFalse(any(tag == 'img' for tag, _ in parser.tags))
        self.assertEqual(data['rows'][1]['context'], '本轮可见原话')
        self.assertNotIn('HIDDEN_REASONING_SENTINEL', page)

    def test_cli_preserves_multiple_explicit_bookmarks(self):
        with patch('scripts.story_reader.generate', return_value=Path('reader/index.html')) as generated, \
                patch('builtins.print'):
            main(['sealed.json', '--output', 'reader', '--bookmark', '早段=2026-03-16 23:03',
                  '--bookmark', '晚段=2026-03-17 14:00'])
        self.assertEqual(generated.call_args.args[3], ['早段=2026-03-16 23:03', '晚段=2026-03-17 14:00'])

    def test_sealed_pack_is_refused_by_a_named_check_not_by_the_utf8_decoder(self):
        """A `.zst` must be refused with a reason. `UnicodeDecodeError` is a
        `ValueError` subclass, so `assertRaises(ValueError)` alone stays green on
        a decode failure; this pins the exact type and the message content."""
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            pack = home/'run.jsonl.zst'
            pack.write_bytes(b'\x28\xb5\x2f\xfd\x00\x58\x00\x00\x00\x00\x00\xff')
            with self.assertRaises(ValueError) as raised:
                generate(pack, home/'reader')
            self.assertIs(type(raised.exception), ValueError)
            message = str(raised.exception)
            self.assertIn('unpack', message)
            self.assertIn('.zst', message)
            self.assertNotIn('codec can', message)

    def test_prose_is_refused_with_a_readable_reason_not_a_json_decoder_error(self):
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            prose = home/'a.md'
            prose.write_text('# 第一夜\n\n“吃饭了没有？”\n', encoding='utf8')
            with self.assertRaises(ValueError) as raised:
                generate(prose, home/'reader')
            self.assertIs(type(raised.exception), ValueError)
            self.assertIn('.md', str(raised.exception))

    def test_real_zstd_pack_on_disk_is_refused_by_the_same_check(self):
        """Negative control on a real artefact: the refusal reads the real zstd magic,
        not a hand-made header. Skipped only if the tracked pack is absent."""
        pack = Path(__file__).resolve().parents[1]/'runs'/'s1_last_bus-a.jsonl.zst'
        if not pack.is_file():
            self.skipTest('tracked pack absent')
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError) as raised:
                generate(pack, Path(td)/'reader')
            self.assertIs(type(raised.exception), ValueError)
            self.assertIn('zstd', str(raised.exception))

    def test_unpacked_checkpoint_still_renders_a_page(self):
        """The check must not over-refuse: a sealed run.json still produces a page."""
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            source = home/'source'/'run.json'
            source.parent.mkdir()
            saved = fixture()
            saved['items'] = [turn()]
            source.write_text(json.dumps(saved), encoding='utf8')
            page = generate(source, home/'reader')
            self.assertTrue(page.is_file())
            self.assertGreater(page.stat().st_size, 0)

    # --- transcript name fallback (#887) -------------------------------------
    # Names live in `transcript.md` for packs whose checkpoint carries no entity
    # table. The recovery is position *and* minute anchored, so a reordered or
    # padded page must yield no names at all rather than a wrong name on a real body.

    def transcript(self, times, names, tag='[角色]'):
        lines = ['# 《探针》', '']
        for at, name in zip(times, names):
            lines += ['`%s` **%02d:%02d** %s 读 通知' % (tag, at//60 % 24, at % 60, name),
                      '> 你读着通知。', '']
        return '\n'.join(lines)

    def unnamed(self, times, actors):
        return {'status': 'operator_checkpoint',
                'checkpoint': {'state': {'world': {'date': '2026-03-16', 'clock': 480}}},
                'items': [{'kind': 'turn', 'actor': actor, 'verb': 'read', 'ok': True, 'at': at,
                           'target': '通知', 'texts': ['本人结果']}
                          for actor, at in zip(actors, times)]}

    def test_transcript_names_reach_the_reader_and_the_page(self):
        saved = self.unnamed([500, 501, 502], ['a', 'b', 'a'])
        prose = self.transcript([500, 501, 502], ['甲', '乙', '甲'])
        rows = extract(saved, '探针', prose)['rows']
        self.assertEqual([r['actors'] for r in rows], [['甲'], ['乙'], ['甲']])
        with tempfile.TemporaryDirectory() as td:
            home = Path(td)
            source = home/'source'/'run.json'
            source.parent.mkdir()
            source.write_text(json.dumps(saved), encoding='utf8')
            (source.parent/'transcript.md').write_text(prose, encoding='utf8')
            parser = Parser()
            parser.feed(generate(source, home/'reader').read_text(encoding='utf8'))
            self.assertNotIn('未具名角色', parser.scripts[0])

    def test_reordered_transcript_yields_no_names(self):
        saved = self.unnamed([500, 501], ['a', 'b'])
        intact = extract(saved, '探针', self.transcript([500, 501], ['甲', '乙']))['rows']
        # The whole line moves, timestamp included: the page is out of chronological
        # order, so position+minute cannot both hold and the page is void.
        swapped = extract(saved, '探针', self.transcript([501, 500], ['乙', '甲']))['rows']
        self.assertEqual([r['actors'] for r in intact], [['甲'], ['乙']])
        self.assertEqual([r['actors'] for r in swapped], [['未具名角色'], ['未具名角色']])

    def test_renamed_but_in_order_page_is_indistinguishable_and_not_claimed(self):
        """Control on the limit of the check: swapping only the names keeps every
        invariant, so the reader would show the wrong name on a real body. The
        record cannot tell that apart from the truth; this test records it as a
        known, unpatchable limit rather than pretending the check covers it."""
        saved = self.unnamed([500, 501], ['a', 'b'])
        rows = extract(saved, '探针', self.transcript([500, 501], ['乙', '甲']))['rows']
        self.assertEqual([r['actors'] for r in rows], [['乙'], ['甲']])

    def test_transcript_that_does_not_line_up_invents_no_names(self):
        saved = self.unnamed([500, 501], ['a', 'b'])
        good = self.transcript([500, 501], ['甲', '乙'])
        cases = {
            'missing line': self.transcript([500], ['甲']),
            'extra line': self.transcript([500, 501, 502], ['甲', '乙', '丙']),
            'minute moved': self.transcript([500, 511], ['甲', '乙']),
            'same actor, same name twice': self.transcript([500, 502], ['甲', '甲']),
            'no role lines': self.transcript([500, 501], ['甲', '乙'], tag='[脚本]'),
            'no prose': '',
        }
        for tag, prose in cases.items():
            with self.subTest(tag):
                rows = extract(saved, '探针', prose)['rows']
                self.assertEqual([r['actors'] for r in rows], [['未具名角色']] * 2)
        self.assertEqual([r['actors'] for r in extract(saved, '探针', good)['rows']], [['甲'], ['乙']])
        # One actor cannot carry two names: the whole page is void.
        single = self.unnamed([500, 501], ['a', 'a'])
        rows = extract(single, '探针', self.transcript([500, 501], ['甲', '阿甲']))['rows']
        self.assertEqual([r['actors'] for r in rows], [['未具名角色'], ['未具名角色']])

    def test_checkpoint_names_win_and_transcript_cannot_change_named_packs(self):
        saved = fixture()
        saved['items'] = [turn()]
        prose = self.transcript([500], ['不该出现的名字'])
        self.assertEqual(extract(saved, '探针'), extract(saved, '探针', prose))
        self.assertEqual(extract(saved, '探针', prose)['rows'][0]['actors'], ['陈默'])
