import asyncio
import hashlib
import sqlite3
from datetime import date

import pytest
from langchain_core.messages import AIMessage

from penny.agent import evidence
from penny.agent.graph import Conversation, build_graph
from penny.agent.guardrails import Guardrail, explicit_bill_payment_status
from penny.agent.tools.document_tools import document_tools
from penny.documents.records.payment_status import (
    record_bill_payment_status,
    record_bill_payment_status_by_reference,
)
from penny.storage.db import PennyDB
from tests.test_finance_graph import FakeGuard, FakeModel
from tests.test_finance_repository import db


def save_bill(db, tmp_path, profile_id, document_id, status='confirmed', vendor='Power Demo',
              service_type='electricity', due_date='2026-11-22'):
    path = tmp_path / f'{document_id}.pdf'
    path.write_bytes(b'%PDF')
    db.save_document({
        'document_id': document_id,
        'profile_id': profile_id,
        'document_type': 'bill',
        'service_type': service_type,
        'vendor': vendor,
        'amount_cents': 9159,
        'issue_date': '2026-11-02',
        'due_date': due_date,
        'category': 'utilities',
        'file_path': str(path),
        'file_sha256': hashlib.sha256(document_id.encode()).hexdigest(),
        'linked_transaction_id': None,
        'status': status,
    })


def test_payment_status_migrates_existing_database_and_defaults_unknown(tmp_path):
    path = tmp_path / 'legacy.db'
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE documents (document_id TEXT PRIMARY KEY, profile_id TEXT NOT NULL, "
        "document_type TEXT NOT NULL, status TEXT NOT NULL)"
    )
    connection.execute("INSERT INTO documents VALUES ('bill-1', 'A', 'bill', 'confirmed')")
    connection.commit()
    connection.close()

    db = PennyDB(path)
    try:
        row = db.connection.execute(
            "SELECT payment_status FROM documents WHERE document_id='bill-1'"
        ).fetchone()
        assert row['payment_status'] == 'unknown'
    finally:
        db.close()


def test_payment_status_updates_are_scoped_idempotent_and_persistent(db, tmp_path):
    save_bill(db, tmp_path, 'A', 'bill-a')
    save_bill(db, tmp_path, 'B', 'bill-b')
    save_bill(db, tmp_path, 'A', 'pending-bill', status='pending_review')
    save_bill(db, tmp_path, 'A', 'rejected-bill', status='rejected')
    before_balance = db.get_balance('A')
    before_transactions = db.connection.execute(
        "SELECT COUNT(*) FROM transactions WHERE account_id='A'"
    ).fetchone()[0]
    before_budgets = [
        tuple(row) for row in db.connection.execute(
            "SELECT * FROM budgets WHERE profile_id='A' ORDER BY budget_id"
        )
    ]

    paid = record_bill_payment_status(db, 'A', 'bill-a', 'paid')
    repeated = record_bill_payment_status(db, 'A', 'bill-a', 'paid')
    corrected = record_bill_payment_status(db, 'A', 'bill-a', 'unpaid')

    assert paid == {'payment_status': 'paid', 'changed': True}
    assert repeated == {'payment_status': 'paid', 'changed': False}
    assert corrected == {'payment_status': 'unpaid', 'changed': True}
    restored = record_bill_payment_status(db, 'A', 'bill-a', 'paid')
    assert record_bill_payment_status(db, 'A', 'bill-b', 'paid') == {'error': 'bill_not_found'}
    assert record_bill_payment_status(db, 'A', 'missing-bill', 'paid') == {'error': 'bill_not_found'}
    assert record_bill_payment_status(db, 'A', 'pending-bill', 'paid') == {'error': 'bill_not_found'}
    assert record_bill_payment_status(db, 'A', 'rejected-bill', 'paid') == {'error': 'bill_not_found'}
    assert record_bill_payment_status(db, 'A', 'bill-a', 'unknown') == {'error': 'invalid_payment_status'}
    assert db.get_document('bill-a')['status'] == 'confirmed'
    assert db.get_document('bill-a')['amount_cents'] == 9159
    assert restored == {'payment_status': 'paid', 'changed': True}
    assert db.get_document('bill-b')['payment_status'] == 'unknown'
    assert db.get_balance('A') == before_balance
    assert db.connection.execute(
        "SELECT COUNT(*) FROM transactions WHERE account_id='A'"
    ).fetchone()[0] == before_transactions
    assert [
        tuple(row) for row in db.connection.execute(
            "SELECT * FROM budgets WHERE profile_id='A' ORDER BY budget_id"
        )
    ] == before_budgets

    path = tmp_path / 'state.db'
    target = PennyDB(path)
    db.connection.backup(target.connection)
    target.close()
    reopened = PennyDB(path)
    try:
        assert reopened.get_document('bill-a')['payment_status'] == 'paid'
    finally:
        reopened.close()


def test_new_documents_cannot_claim_a_payment_status(db, tmp_path):
    path = tmp_path / 'bill.pdf'
    path.write_bytes(b'%PDF')
    with pytest.raises(ValueError, match='unknown payment status'):
        db.save_document({
            'document_id': 'claimed-paid',
            'profile_id': 'A',
            'document_type': 'bill',
            'service_type': 'electricity',
            'vendor': 'Power Demo',
            'amount_cents': 9159,
            'issue_date': '2026-11-02',
            'due_date': '2026-11-22',
            'category': 'utilities',
            'file_path': str(path),
            'file_sha256': hashlib.sha256(b'claimed-paid').hexdigest(),
            'linked_transaction_id': None,
            'status': 'confirmed',
            'payment_status': 'paid',
        })


@pytest.mark.parametrize(("statement", "payment_status", "expected"), [
    ('I paid the electricity bill.', 'paid', 'I recorded the bill as paid.'),
    ('The electricity bill is still unpaid.', 'unpaid', 'I recorded the bill as unpaid.'),
    ('Ho pagato la bolletta elettrica Power Demo.', 'paid', 'Ho registrato la bolletta come pagata.'),
    ('Non ho pagato la bolletta elettrica Power Demo.', 'unpaid', 'Ho registrato la bolletta come non pagata.'),
])
def test_document_tools_read_and_record_payment_status(db, tmp_path, statement, payment_status, expected):
    save_bill(db, tmp_path, 'A', 'bill-a')
    read_tools = {item.name: item for item in document_tools(
        db, 'A', {'date': date(2026, 12, 1)})}
    assert 'set_bill_payment_status' not in read_tools
    unknown = asyncio.run(read_tools['get_document_info'].ainvoke({'document_id': 'bill-a'}))
    assert unknown['documents'][0]['payment_status'] == 'unknown'

    tools = {item.name: item for item in document_tools(
        db, 'A', {'date': date(2026, 12, 1)}, allow_payment_updates=True)}
    model = FakeModel('get_document_info', {})
    graph = build_graph({}, list(tools.values()), model=model, guard_model=FakeGuard())

    result = asyncio.run(
        Conversation(graph).ask(statement, date(2026, 12, 1))
    )

    assert result['text'] == expected
    assert result['tool_trace'][0]['name'] == 'set_bill_payment_status'
    saved = asyncio.run(tools['get_document_info'].ainvoke({'document_id': 'bill-a'}))
    assert saved['documents'][0]['payment_status'] == payment_status
    assert any('payment status: ' + payment_status in line for line in evidence.lines(saved))


def test_invalid_payment_status_is_reported_without_changing_the_bill(db, tmp_path):
    save_bill(db, tmp_path, 'A', 'bill-a')
    tools = document_tools(db, 'A', {'date': date(2026, 12, 1)}, allow_payment_updates=True)
    result = asyncio.run(tools[1].ainvoke({
        'document_id': 'bill-a',
        'payment_status': 'unknown',
    }))

    assert result == {'error': 'invalid_payment_status'}
    assert db.get_document('bill-a')['payment_status'] == 'unknown'


def test_ambiguous_explicit_payment_statement_asks_for_a_specific_bill(db, tmp_path):
    save_bill(db, tmp_path, 'A', 'bill-a')
    save_bill(db, tmp_path, 'A', 'bill-b')
    tools = document_tools(db, 'A', {'date': date(2026, 12, 1)}, allow_payment_updates=True)
    graph = build_graph(
        {}, tools, model=FakeModel('get_document_info', {}), guard_model=FakeGuard()
    )

    result = asyncio.run(
        Conversation(graph).ask('Ho pagato la bolletta elettrica.', date(2026, 12, 1))
    )

    assert 'Ho trovato più bollette compatibili.' in result['text']
    assert 'GG/MM/AAAA' in result['text']
    assert result['tool_trace'][0]['name'] == 'set_bill_payment_status'
    assert db.get_document('bill-a')['payment_status'] == 'unknown'
    assert db.get_document('bill-b')['payment_status'] == 'unknown'


@pytest.mark.parametrize("deadline", [
    "21 novembre",
    "21 novembre 2026",
    "21/11/2026",
    "2026-11-21",
    "November 21, 2026",
])
def test_due_date_in_payment_statement_disambiguates_same_vendor_bills(db, tmp_path, deadline):
    save_bill(db, tmp_path, 'A', 'october-gas', vendor='Gas Demo',
              service_type='gas', due_date='2026-10-21')
    save_bill(db, tmp_path, 'A', 'november-gas', vendor='Gas Demo',
              service_type='gas', due_date='2026-11-21')

    result = record_bill_payment_status_by_reference(
        db, 'A',
        f'Ho pagato la bolletta del gas di Gas Demo con scadenza il {deadline}.',
        'paid',
    )

    assert result == {'payment_status': 'paid', 'changed': True}
    assert db.get_document('october-gas')['payment_status'] == 'unknown'
    assert db.get_document('november-gas')['payment_status'] == 'paid'


@pytest.mark.parametrize("deadline", ["30/02/2026", "2026-13-21", "domani", "21/11/26", "21-11-2026-99"])
def test_invalid_due_date_never_updates_single_bill(db, tmp_path, deadline):
    save_bill(db, tmp_path, 'A', 'bill-a', vendor='Gas Demo', service_type='gas', due_date='2026-11-21')
    result = record_bill_payment_status_by_reference(
        db, 'A', f'Ho pagato la bolletta gas Gas Demo con scadenza {deadline}.', 'paid')
    assert result == {'error': 'invalid_due_date'}
    assert db.get_document('bill-a')['payment_status'] == 'unknown'


def test_explicit_mismatching_due_date_does_not_update(db, tmp_path):
    save_bill(db, tmp_path, 'A', 'bill-a', vendor='Gas Demo', service_type='gas', due_date='2026-11-21')
    result = record_bill_payment_status_by_reference(
        db, 'A', 'Ho pagato la bolletta gas Gas Demo con scadenza 2027-11-21.', 'paid')
    assert result == {'error': 'bill_not_found'}
    assert db.get_document('bill-a')['payment_status'] == 'unknown'


def test_same_due_date_stays_ambiguous(db, tmp_path):
    save_bill(db, tmp_path, 'A', 'bill-a', vendor='Gas Demo', service_type='gas', due_date='2026-11-21')
    save_bill(db, tmp_path, 'A', 'bill-b', vendor='Gas Demo', service_type='gas', due_date='2026-11-21')
    result = record_bill_payment_status_by_reference(
        db, 'A', 'Ho pagato la bolletta gas Gas Demo con scadenza 21/11/2026.', 'paid')
    assert result['error'] == 'ambiguous_bill'
    assert db.get_document('bill-a')['payment_status'] == 'unknown'
    assert db.get_document('bill-b')['payment_status'] == 'unknown'


def test_date_only_followup_completes_pending_payment_after_history_roundtrip(db, tmp_path):
    from langchain_core.messages import messages_to_dict, messages_from_dict
    save_bill(db, tmp_path, 'A', 'october-gas', vendor='Gas Demo', service_type='gas', due_date='2026-10-21')
    save_bill(db, tmp_path, 'A', 'november-gas', vendor='Gas Demo', service_type='gas', due_date='2026-11-21')
    tools = document_tools(db, 'A', {'date': date(2026, 12, 1)}, allow_payment_updates=True)
    graph = build_graph({}, tools, model=FakeModel('get_document_info', {}), guard_model=FakeGuard())
    conversation = Conversation(graph)
    first = asyncio.run(conversation.ask('Ho pagato la bolletta del gas di Gas Demo.', date(2026, 12, 1)))
    assert 'GG/MM/AAAA' in first['text']
    assert db.get_document('november-gas')['payment_status'] == 'unknown'
    restored = Conversation(graph)
    restored.history = messages_from_dict(messages_to_dict(conversation.history))
    invalid = asyncio.run(restored.ask('30/02/2026', date(2026, 12, 1)))
    assert 'GG/MM/AAAA' in invalid['text']
    assert db.get_document('november-gas')['payment_status'] == 'unknown'
    result = asyncio.run(restored.ask('2026-11-21', date(2026, 12, 1)))
    assert result['text'] == 'Ho registrato la bolletta come pagata.'
    assert db.get_document('october-gas')['payment_status'] == 'unknown'
    assert db.get_document('november-gas')['payment_status'] == 'paid'


def test_agent_records_payment_for_bill_selected_by_due_date(db, tmp_path):
    save_bill(db, tmp_path, 'A', 'october-gas', vendor='Gas Demo',
              service_type='gas', due_date='2026-10-21')
    save_bill(db, tmp_path, 'A', 'november-gas', vendor='Gas Demo',
              service_type='gas', due_date='2026-11-21')
    tools = document_tools(
        db, 'A', {'date': date(2026, 12, 1)}, allow_payment_updates=True
    )
    graph = build_graph(
        {}, tools, model=FakeModel('get_document_info', {}),
        guard_model=FakeGuard(),
    )

    result = asyncio.run(Conversation(graph).ask(
        'Ho pagato la bolletta del gas di Gas Demo con scadenza il 21 novembre 2026.',
        date(2026, 12, 1),
    ))

    assert result['text'] == 'Ho registrato la bolletta come pagata.'
    assert result['tool_trace'][0]['name'] == 'set_bill_payment_status'
    assert db.get_document('october-gas')['payment_status'] == 'unknown'
    assert db.get_document('november-gas')['payment_status'] == 'paid'


def test_utility_document_type_alias_finds_bills_and_invalid_type_is_explicit(db, tmp_path):
    save_bill(db, tmp_path, 'A', 'bill-a')
    tools = {item.name: item for item in document_tools(
        db, 'A', {'date': date(2026, 12, 1)})}

    utility = asyncio.run(
        tools['get_document_info'].ainvoke({'document_type': 'utility'})
    )
    invalid = asyncio.run(
        tools['get_document_info'].ainvoke({'document_type': 'something-else'})
    )

    assert utility['documents'][0]['document_id'] == 'bill-a'
    assert invalid == {'error': 'invalid_document_type'}


def test_document_info_filters_by_vendor_without_confusing_vendor_and_service(db, tmp_path):
    save_bill(db, tmp_path, 'A', 'bill-a', vendor='Power Demo Test A')
    save_bill(db, tmp_path, 'A', 'bill-b', vendor='Power Demo Test B')
    tools = {item.name: item for item in document_tools(
        db, 'A', {'date': date(2026, 12, 1)})}

    exact = asyncio.run(tools['get_document_info'].ainvoke({
        'document_type': 'bill',
        'vendor': ' power demo test a ',
    }))
    partial = asyncio.run(tools['get_document_info'].ainvoke({
        'document_type': 'bill',
        'vendor': 'POWER DEMO TEST',
    }))
    latest = asyncio.run(tools['get_document_info'].ainvoke({
        'document_type': 'bill',
        'vendor': 'Power Demo Test A',
        'latest_only': True,
    }))
    invalid = asyncio.run(tools['get_document_info'].ainvoke({'vendor': '  '}))

    assert [row['vendor'] for row in exact['documents']] == ['Power Demo Test A']
    assert {row['vendor'] for row in partial['documents']} == {
        'Power Demo Test A', 'Power Demo Test B',
    }
    assert [row['vendor'] for row in latest['documents']] == ['Power Demo Test A']
    assert invalid == {'error': 'invalid_vendor'}


def test_payment_write_guard_requires_an_explicit_statement():
    class AllowModel:
        async def ainvoke(self, messages):
            return AIMessage(content='{"decision":"allow","reason":"explicit"}')

    guard = Guardrail(AllowModel())
    call = {'name': 'set_bill_payment_status',
            'args': {'reference': 'I paid the electricity bill.',
                     'payment_status': 'paid'}}

    question = asyncio.run(guard.authorize('Is my electricity bill paid?', call, '2026-12-01'))
    statement = asyncio.run(guard.authorize('I paid the electricity bill.', call, '2026-12-01'))
    mismatch = asyncio.run(guard.authorize(
        'I paid the electricity bill.',
        {'name': 'set_bill_payment_status',
         'args': {'reference': 'I paid the electricity bill.', 'payment_status': 'unpaid'}},
        '2026-12-01'))

    assert question == {'decision': 'block', 'reason': 'unauthorized_write'}
    assert statement['decision'] == 'allow'
    assert mismatch == {'decision': 'block', 'reason': 'unauthorized_write'}
    assert explicit_bill_payment_status('Vorrei sapere se ho pagato la bolletta elettrica.') is None
    assert explicit_bill_payment_status('Do you know if I paid the electricity bill?') is None
    assert explicit_bill_payment_status('The electricity bill is still unpaid.') == 'unpaid'
