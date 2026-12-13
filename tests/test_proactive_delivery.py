import json
import sqlite3

import pytest

from simulation.evaluation.check_run import check_proactive_delivery


@pytest.mark.parametrize('case', [
    'ok',
    'missing_budget',
    'missing_report',
    'duplicate_bill',
    'not_sent',
    'no_report'
])
def test_proactive_delivery(tmp_path, case):
    budget = 'finance:A:2026-12:shopping:80'
    report = 'finance:A:report:2026-11-23:2026-11-30'
    bill = 'documents:deadline:gas:2026-12-19'
    duplicate = bill + ':2026-12-13'

    truth = {
        'timeline': {
            'days': 90,
            'threshold_events': [{
                'event_key': budget.removeprefix('finance:'),
                'first_candidate_day': 20
            }]
        }
    }

    candidates = [
        {'source': 'finance', 'event_id': budget}
    ]

    if case != 'no_report':
        candidates.append({
            'source': 'finance',
            'event_id': report
        })

    for ident in [bill, duplicate]:
        candidates.append({
            'source': 'documents',
            'event_id': ident,
            'facts': {
                'document_id': 'gas',
                'due_date': '2026-12-19'
            }
        })

    selected = [budget, report, bill]

    if case == 'missing_budget':
        selected.remove(budget)

    if case in ('missing_report', 'no_report'):
        selected.remove(report)

    if case == 'duplicate_bill':
        selected.append(bill)

    connection = sqlite3.connect(tmp_path / 'state.db')

    with connection:
        connection.execute(
            'CREATE TABLE central_outbox '
            '(id TEXT, account_id TEXT, event_ids TEXT, status TEXT)'
        )

        connection.execute(
            'INSERT INTO central_outbox VALUES (?,?,?,?)',
            ('outbox', 'A', json.dumps(selected), 'sent')
        )

    connection.close()

    events = [{
        'type': 'proactive_wake',
        'day': 20,
        'response': {
            'candidates': candidates,
            'candidate_ids': [
                c['event_id'] for c in candidates
            ],
            'selected_ids': selected
        },
        'delivery': [] if case == 'not_sent' else [
            {'id': 'outbox', 'status': 'sent'}
        ]
    }]

    result = check_proactive_delivery(
        tmp_path, 'A', events, truth, 90
    )

    assert result['status'] == ('FAIL' if case == 'duplicate_bill' else 'PASS')

    if case == 'missing_budget':
        assert budget in result['evidence']['offered_but_not_delivered']

    if case == 'missing_report':
        assert report in result['evidence']['offered_but_not_delivered']

    if case == 'duplicate_bill':
        assert result['evidence']['duplicate_identities'] == [bill]
