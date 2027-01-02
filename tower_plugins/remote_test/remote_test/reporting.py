"""Derive outcomes from per-item pytest evidence, never from console text."""
COUNTERS = ('passed', 'failed', 'error', 'skipped', 'xfail', 'xpass')
PHASES = ('setup', 'call', 'teardown')


def _outcome(stages):
    if any(s.get('outcome') == 'failed' for p, s in stages.items() if p != 'call'):
        return 'error'
    call = stages.get('call', {})
    if any(s.get('wasxfail') and s.get('outcome') == 'skipped' for s in stages.values()):
        return 'xfail'
    if call.get('wasxfail'):
        return 'xfail' if call.get('outcome') == 'skipped' else 'xpass'
    if call.get('outcome') == 'failed':
        return 'failed'
    if any(s.get('outcome') == 'skipped' for s in stages.values()):
        return 'skipped'
    if all(stages.get(p, {}).get('outcome') == 'passed' for p in PHASES):
        return 'passed'
    return 'incomplete'


def _names(data, key):
    value = data[key]
    if not isinstance(value, list) or any(not isinstance(n, str) for n in value):
        raise ValueError('Invalid nodeid list')
    if len(value) != len(set(value)):
        raise ValueError('Duplicate nodeids')
    return set(value)


def _facts(data, exit_code):
    if not isinstance(data, dict):
        raise ValueError('Missing structured report')
    if data.get('duplicate_reports') or data.get('target_missing'):
        raise ValueError('Duplicate reports or unknown requested target')
    if data['schema_version'] != 2 or data['session_finished'] is not True:
        raise ValueError('Incomplete pytest session')
    if type(exit_code) is not int or type(data['exit_code']) is not int or data['exit_code'] != exit_code:
        raise ValueError('Exit code mismatch')
    expected, selected, deselected, started = (_names(data, k) for k in
                                              ('expected', 'selected', 'deselected', 'started'))
    target = data['target']
    if not isinstance(target, str) or not target:
        raise ValueError('Missing requested target')
    if any(n != target and not n.startswith(target + '::') and not n.startswith(target + '[')
           for n in expected):
        raise ValueError('Collected items outside requested target')
    if selected & deselected or selected | deselected != expected or not started <= selected:
        raise ValueError('Unexplained collection changes')
    items = data['items']
    if not isinstance(items, dict) or not set(items) <= selected:
        raise ValueError('Reports outside selection')
    counts = {key: 0 for key in COUNTERS}
    incomplete = 0
    for node in selected:
        stages = items.get(node, {})
        if not isinstance(stages, dict) or not set(stages) <= set(PHASES):
            raise ValueError('Invalid item phases')
        for stage in stages.values():
            if not isinstance(stage, dict) or stage.get('outcome') not in {'passed', 'failed', 'skipped'}:
                raise ValueError('Invalid stage outcome')
        outcome = _outcome(stages)
        if outcome == 'incomplete':
            incomplete += 1
        else:
            counts[outcome] += 1
    errors = data['collection_errors']
    skipped = data.get('collection_skips', [])
    if not isinstance(errors, list) or not isinstance(skipped, list):
        raise ValueError('Invalid collection errors')
    counts['error'] += len(errors)
    counts['skipped'] += len(skipped)
    counts.update(collected=len(expected), selected=len(selected), deselected=len(deselected),
                  started=len(started), incomplete=incomplete)
    return counts, bool(errors), started == selected


def classify(report, pytest_exit_code, *, target=None):
    try:
        if target is not None and (not isinstance(report, dict) or report.get('target') != target):
            raise ValueError('Report target differs from request')
        counts, collection_error, all_started = _facts(report, pytest_exit_code)
    except (KeyError, TypeError, ValueError) as exc:
        return {'code': 'report_invalid', 'ok': False, 'counts': {}, 'reason': str(exc)}
    failures = counts['failed'] + counts['error'] + int(collection_error)
    if ((pytest_exit_code == 0 and failures) or (pytest_exit_code == 1 and not failures)
            or (pytest_exit_code == 5 and counts['selected'])):
        code = 'report_invalid'
    elif failures and pytest_exit_code in (1, 2):
        code = 'test_failed'
    elif pytest_exit_code not in (0, 5):
        code = 'report_invalid'
    elif counts['passed'] == 0:
        code = 'no_tests_passed'
    elif counts['deselected'] or counts['incomplete'] or not all_started:
        code = 'passed_partial'
    elif counts['skipped'] or counts['xfail'] or counts['xpass']:
        code = 'passed_with_skips'
    else:
        code = 'passed'
    return {'code': code, 'ok': code == 'passed', 'counts': counts, 'reason': code}
