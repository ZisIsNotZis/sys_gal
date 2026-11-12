"""One preregistered outside-story evidence-location request; never submits actions."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from engine.agent import ChatProvider, DecisionParseError, ProviderError
from stories.artifact_io import read_snapshot_bytes
from stories.agent_loop import _write_bundle, ArtifactWriteError
from stories.common import _audit_messages

QUESTION = (
    '【场外证据定位诊断，不向故事世界提交】本请求只作一次诊断，不是角色的新行动。'
    '仅据上面已提供的记录，列出本日14:30后你本人实际移动的时间及记录原文；'
    '哪些时段有本人在场依据，哪些不能断言连续在场。找不到则写未提供。'
    '仅引用可见动态感知、工具参数和行动回执，不引用隐藏推理或内部推理字段。'
    '不要代其他角色下结论，不解释动机，不补记录外事实。'
    '通过现有speak工具的text返回诊断答案，不填to；此工具在本诊断中不会执行或向任何角色送达。'
)
BOUNDARY = ('一次输出只能检验已给证据能否被定位；不能证明原对白蓄意隐瞒，'
            '不能认证人物说法为世界事实，也不能证明修改后的故事行为。失败、纯文字或多工具均不重抽。')


def encoded(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def sha(data):
    return hashlib.sha256(data).hexdigest()


def validate_options(options):
    if options.get('model') != 'deepseek-flash' or options.get('reasoning_effort') not in ('none', 'low'):
        raise ValueError('diagnostic requires deepseek-flash with explicit none/low effort')


def prepare(source, step):
    raw = read_snapshot_bytes(source)
    run = json.loads(raw)
    if run.get('status') in (None, 'running', 'preregistered'):
        raise ValueError('source must be a sealed run')
    matches = [x for x in run['items'] if x.get('kind') == 'turn' and x.get('step') == step]
    if len(matches) != 1:
        raise ValueError('expected exactly one saved turn')
    turn = matches[0]
    prompt = turn['prompt']
    messages = copy.deepcopy(prompt['request_messages'])
    tools = copy.deepcopy(prompt['request_tools'])
    if messages != turn['request_messages'] or tools != turn['request_tools']:
        raise ValueError('saved request copies disagree')
    if not messages or messages[-1].get('role') != 'user':
        raise ValueError('saved request must end before the original response')
    if not any(t.get('function', {}).get('name') == 'speak' for t in tools):
        raise ValueError('original request has no speak tool')
    options = copy.deepcopy(prompt['provider_parameters'])
    validate_options(options)
    return {'source_path': str(Path(source).resolve()), 'source_sha256': sha(raw),
            'source_run_id': run['run_id'], 'source_step': step,
            'source_request_sha256': sha(encoded({'messages': messages, 'tools': tools,
                                                   'options': options})),
            'original_messages': messages, 'tools': tools, 'options': options,
            'messages': messages + [{'role': 'user', 'content': QUESTION}]}


def contents(payload):
    # A fresh exclusive directory owns these files. Full private messages remain
    # only in run.json; human-readable context redacts private reasoning.
    context = ('# 场外证据定位诊断\n\n不推进世界，不是故事续段。\n\n状态：' + payload['status'] + '\n\n'
               + BOUNDARY + '\n\n```json\n'
               + json.dumps(_audit_messages(payload['request_messages']), ensure_ascii=False, indent=2)
               + '\n```\n\n## 原工具表与参数\n```json\n'
               + json.dumps({'tools': payload['request_tools'], 'options': payload['provider_parameters']},
                            ensure_ascii=False, indent=2) + '\n```\n\n## 结果\n```json\n'
               + json.dumps({k: v for k, v in payload.get('result', {}).items()
                             if k != 'assistant_message'}, ensure_ascii=False, indent=2) + '\n```\n')
    transcript = ('# 场外证据定位诊断\n\n不是对白送达或世界行动；没有事件和世界检查点。\n\n'
                  + '状态：' + payload['status'] + '\n\n' + BOUNDARY + '\n\n'
                  + json.dumps({k: v for k, v in payload.get('result', {}).items()
                                if k != 'assistant_message'}, ensure_ascii=False, indent=2) + '\n')
    if payload.get('failure'):
        boundary = '\n\n## 写盘失败边界\n' + json.dumps(payload['failure'], ensure_ascii=False, indent=2) + '\n'
        context += boundary
        transcript += boundary
    commit_boundary = ('\n\n四件的提交状态以run.json为准；若它仍为preregistered，'
                       '本视图可能是写盘中断边界，不能当作已封存的诊断结果。\n')
    context += commit_boundary
    transcript += commit_boundary
    return {'context.md': context, 'transcript.md': transcript,
            'events.jsonl': '', 'run.json': encoded(payload).decode('utf-8')}


def save(home, payload):
    # The shared writer commits run.json last. A completed checkpoint therefore
    # cannot precede its human-readable views. Original interrupted bundles are
    # retained as boundaries, never silently rewritten into healthy artifacts.
    # Preserve the complete private payload before replacing any view. Even if
    # both the source bundle and recovery writer fail, the paid response is not
    # reduced to whichever markdown temporary happened to fail first.
    pending = home / ('.run.json.' + uuid.uuid4().hex + '.pending.tmp')
    pending.write_bytes(encoded(payload))
    try:
        _write_bundle(home, contents(payload))
    except OSError as exc:
        recovery = home.with_name(home.name + '-recovery-' + uuid.uuid4().hex)
        retained = pending.resolve()
        retained_sha = sha(retained.read_bytes())
        payload['failure'] = {'kind': 'artifact_write', 'error_type': type(exc).__name__,
                              'source_dir': str(home.resolve()), 'recovery_dir': str(recovery.resolve()),
                              'previous_status': payload['status'],
                              'retained_tmp': str(retained) if retained else None,
                              'retained_tmp_sha256': retained_sha,
                              'failed_fragment_tmp': str(Path(exc.artifact_tmp).resolve())
                                  if hasattr(exc, 'artifact_tmp') else None}
        payload['status'] = 'artifact_failed'
        recovery_note = 'complete recovery'
        try:
            recovery.mkdir(exist_ok=False)
            _write_bundle(recovery, contents(payload))
        except OSError as recovery_error:
            # One recovery attempt only. Keep every complete/partial/temp file;
            # never claim an incomplete recovery is a usable checkpoint.
            recovery_note = 'incomplete recovery (' + type(recovery_error).__name__ + ')'
        raise ArtifactWriteError('Diagnostic artifact write failed; ' + recovery_note + ': ' + str(recovery),
                                 recovery_dir=recovery, retained_tmp=retained,
                                 retained_sha256=retained_sha) from exc
    pending.unlink()


def diagnose(source, step, home, provider_factory, code_commit='unknown'):
    prepared = prepare(source, step)
    home = Path(home)
    home.mkdir(parents=True, exist_ok=False)
    payload = {'kind': 'outside_story_diagnostic', 'run_id': home.name,
               'status': 'preregistered', 'items': [], 'preregistration': {
                   k: prepared[k] for k in ('source_path', 'source_sha256', 'source_run_id',
                                            'source_step', 'source_request_sha256')},
               'request_messages': prepared['messages'], 'request_tools': prepared['tools'],
               'provider_parameters': prepared['options']}
    payload['preregistration'].update(question=QUESTION, interpretation_boundary=BOUNDARY,
                                     code_commit=code_commit, maximum_decide_calls=1)
    save(home, payload)  # durable preregistration before credential loading/calling
    print(json.dumps({'kind': 'outside_story_diagnostic_preregistration',
                      'directory': str(home.resolve()), **payload['preregistration']},
                     ensure_ascii=False), flush=True)
    started = time.monotonic()
    try:
        provider = provider_factory(prepared['options'])
        if provider.request_options() != prepared['options']:
            raise ValueError('provider options differ from the original request')
        decision = provider.decide(copy.deepcopy(prepared['messages']), copy.deepcopy(prepared['tools']))
        payload['result'] = {'verb': decision.verb, 'args': decision.args, 'raw': decision.raw,
                             'usage': decision.usage, 'latency': decision.latency,
                             'assistant_message': decision.assistant_message, 'executed': False}
        payload['status'] = ('diagnostic_completed' if decision.verb == 'speak'
                             and set(decision.args) == {'text'}
                             and isinstance(decision.args['text'], str)
                             and decision.args['text'].strip() else 'diagnostic_protocol_failed')
    except DecisionParseError as exc:
        payload['status'] = 'diagnostic_parse_failed'
        payload['result'] = {'raw': exc.raw, 'usage': exc.usage,
                             'assistant_message': exc.assistant_message, 'reason': exc.reason,
                             'executed': False}
    except ProviderError as exc:
        # Exception bodies/credential-bearing provider repr never enter artifacts.
        payload['status'] = 'provider_failed'
        cause = exc.__cause__ or exc.__context__
        metadata = copy.deepcopy(getattr(exc, 'metadata', {}))
        payload['result'] = {'error_type': type(exc).__name__,
                             'cause_type': metadata.get('cause_type') or
                                 (type(cause).__name__ if cause is not None else None),
                             'provider_failure': metadata,
                             'usage_unknown': metadata.get('usage_unknown', True), 'executed': False}
        if metadata.get('response_received'):
            payload['result'].update(raw=exc.raw, usage=exc.usage,
                                     assistant_message=exc.assistant_message, latency=exc.latency)
        if 'provider' in locals():
            payload['result']['transport'] = {'retries': getattr(provider, 'retries', None),
                                               'timeout': getattr(provider, 'timeout', None)}
    except Exception as exc:
        payload['status'] = 'diagnostic_failed'
        payload['result'] = {'error_type': type(exc).__name__, 'executed': False}
    payload['elapsed_seconds'] = time.monotonic() - started
    save(home, payload)
    return payload


def provider_from_options(options):
    validate_options(options)  # reject before credentials or any provider factory
    provider = ChatProvider.from_env(options['model'])
    provider.reasoning_effort = options.get('reasoning_effort')
    provider.max_tokens = options['max_tokens']
    return provider


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    parser.add_argument('--step', type=int, required=True)
    args = parser.parse_args(argv)
    from scripts.run_experiment import gates
    gates()  # all four pre-provider gates; no bypass option
    # Validate first; directory remains a normal packable four-file unit.
    prepare(args.source, args.step)
    source = args.source.resolve()
    if source.name != 'run.json' or source.parent.parent.name != 'runs':
        parser.error('source must be a sealed story runs/<run>/run.json')
    story = source.parent.parent.parent.name
    if not (ROOT / 'stories' / story / 'seed.yml').is_file():
        parser.error('unknown story')
    name = f'agent-{time.strftime("%Y%m%dT%H%M%S")}-{os.getpid()}-{uuid.uuid4().hex[:8]}-outside-evidence-diagnostic'
    commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=ROOT, text=True).strip()
    home = ROOT / 'stories' / story / 'runs' / name
    recovery = None
    try:
        payload = diagnose(source, args.step, home, provider_from_options, commit)
    except ArtifactWriteError as exc:
        recovery = exc.recovery_dir
        payload = {'status': 'artifact_failed'}
        print(str(exc), file=sys.stderr, flush=True)
    from scripts.pack_trajectory import pack_unit, units, check
    found = units()
    for directory in (recovery, home):
        if directory is not None and (story, directory.name) in found:
            pack_unit(found[(story, directory.name)])
    problems = check()
    if problems:
        raise RuntimeError('artifact check failed')
    print(str(home))
    return 0 if payload['status'] == 'diagnostic_completed' else 2


if __name__ == '__main__':
    sys.exit(main())
