import asyncio
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
import json
import yaml

from penny.agent.tools.document_tools import document_tools
from penny.agent.graph import Conversation, build_graph
from penny.storage.db import PennyDB
from penny.core.preferences import Preferences
from penny.proactive.decision import CheckContext, get_providers
from penny.proactive.scheduler import CentralProactive
from penny.core.session import TelegramSession
from penny.documents.ingestion.pipeline import DocumentPipeline
from penny.documents.review import DocumentReview
from penny.telegram_bot.bot import TelegramHandlers
from tests.test_finance_repository import db
from simulation.runner import run
from tests.test_finance_graph import FakeModel, FakeGuard
from penny.documents.reminders import DocumentReminderProvider
from penny.documents.payment_status import record_bill_payment_status
from zoneinfo import ZoneInfo


TEXT = 'Gas Demo\nBOLLETTA GAS\nFornitore: Gas Demo\nData emissione: 01/12/2026\nTotale da pagare: 96,00 EUR\nScadenza: 05/12/2026'


def create_document(db, tmp_path, account='A'):
    path = tmp_path / f'bill-{account}.pdf'
    path.write_bytes(b'%PDF synthetic')
    profile = db.get_account_info(account)['profile_id']
    with patch('penny.documents.ingestion.pipeline.extract_text', return_value=TEXT):
        proposal = DocumentPipeline(db, profile).propose(path, profile)
    return proposal, path


def test_pipeline_confirmation_is_durable_and_does_not_change_balance(db, tmp_path):
    before = db.get_balance('A')
    proposal, path = create_document(db, tmp_path)
    pipeline = DocumentPipeline(db, 'A')
    row = db.get_document(proposal['document_id'])
    assert row['status'] == 'pending_review'
    assert Path(row['file_path']) == path.resolve()
    assert row['amount_cents'] == 9600
    result = pipeline.confirm(row['document_id'], {'amount_cents': 9750})
    assert result['type'] == 'document_confirmed'
    assert db.get_document(row['document_id'])['amount_cents'] == 9750
    assert db.get_balance('A') == before
    assert pipeline.propose(path, 'A')['type'] == 'document_duplicate'
    with pytest.raises(ValueError):
        pipeline.confirm(row['document_id'], {})


def test_rejected_unconfirmed_or_cross_profile_cannot_be_confirmed(db, tmp_path):
    proposal, path = create_document(db, tmp_path)
    with pytest.raises(ValueError):
        DocumentPipeline(db, 'B').confirm(proposal['document_id'], {})
    with pytest.raises(ValueError):
        DocumentPipeline(db, 'A').confirm(proposal['document_id'], {'file_path': 'elsewhere'})
    review = DocumentReview(db, 'A')
    review.start(proposal['document_id'])
    assert 'cancelled' in review.handle('cancel')
    assert db.get_document(proposal['document_id'])['status'] == 'rejected'
    reopened = DocumentPipeline(db, 'A').propose(path, 'A')
    assert reopened['document_id'] == proposal['document_id']
    assert db.get_document(proposal['document_id'])['status'] == 'pending_review'


def test_document_tools_use_confirmed_documents_from_active_profile(db, tmp_path):
    a, _ = create_document(db, tmp_path, 'A')
    b, _ = create_document(db, tmp_path, 'B')
    DocumentPipeline(db, 'A').confirm(a['document_id'], {})
    DocumentPipeline(db, 'B').confirm(b['document_id'], {})
    tools = {item.name: item for item in document_tools(db, 'A', {'date': date(2026, 12, 1)})}
    result = asyncio.run(tools['get_document_info'].ainvoke({'service_type': 'gas', 'latest_only': True}))
    assert [row['document_id'] for row in result['documents']] == [a['document_id']]
    assert result['documents'][0]['amount_display'] == '96.00 EUR'
    due = asyncio.run(tools['get_upcoming_document_deadlines'].ainvoke({'days': 7}))
    assert [row['document_id'] for row in due['documents']] == [a['document_id']]


def test_agent_graph_calls_registered_document_tool(db, tmp_path):
    proposal, _ = create_document(db, tmp_path)
    DocumentPipeline(db, 'A').confirm(proposal['document_id'], {})
    tools = document_tools(db, 'A', {'date': date(2026, 12, 1)})
    model = FakeModel('get_document_info', {'service_type': 'gas', 'latest_only': True})
    graph = build_graph({}, tools, model=model, guard_model=FakeGuard())
    result = asyncio.run(Conversation(graph).ask('What is my latest gas bill?', date(2026, 12, 1)))
    assert result['tool_trace'][0]['name'] == 'get_document_info'
    assert json.loads(result['tool_trace'][1]['content'])['documents'][0]['amount_cents'] == 9600


def test_document_provider_is_registered_and_uses_its_own_category(db, tmp_path):
    proposal, _ = create_document(db, tmp_path)
    DocumentPipeline(db, 'A').confirm(proposal['document_id'], {})
    path = tmp_path / 'state.db'
    target = PennyDB(path)
    db.connection.backup(target.connection)
    provider = next(provider for provider in get_providers() if type(provider).__name__ == 'DocumentReminderProvider')
    events = asyncio.run(provider.collect(CheckContext('A', date(2026, 12, 1), path, True, None, True)))
    assert len(events) == 1
    assert events[0]['feature'] == 'documents'
    assert events[0]['facts']['amount_display'] == '96.00 EUR'


def test_document_deadline_sends_at_seven_three_and_one_days(db, tmp_path):
    proposal, _ = create_document(db, tmp_path)
    DocumentPipeline(db, 'A').confirm(proposal['document_id'], {})
    with db.connection:
        db.connection.execute(
            'UPDATE documents SET due_date=? WHERE document_id=?',
            ('2026-12-08', proposal['document_id']),
        )
    path = tmp_path / 'state.db'
    target = PennyDB(path)
    db.connection.backup(target.connection)
    target.close()

    class SelectDeadline:
        async def choose(self, candidates, day, stale, last_sync):
            return {'status': 'ready', 'event_id': candidates[0]['event_id'],
                    'message': 'Synthetic bill deadline'}

    now = datetime(2026, 12, 1, 9, tzinfo=ZoneInfo('Europe/Rome'))
    providers = [DocumentReminderProvider()]
    engine = CentralProactive(db, 'A', path, SelectDeadline(), providers=providers)
    first = asyncio.run(engine.wake(now))
    assert first['decision'] == 'ready'
    assert first['candidates'][0]['facts']['due_date'] == '2026-12-08'
    assert first['candidates'][0]['facts']['reminder_stage_days'] == 7
    assert first['selected_ids'] == [first['candidate_ids'][0]]
    repeated = asyncio.run(engine.wake(now.replace(hour=10)))
    assert first['outbox_id']
    assert repeated['outbox_id'] is None
    assert repeated['candidate_ids'] == []

    messages = []
    async def send(message):
        messages.append(message)
    assert asyncio.run(engine.deliver(now, send))[0]['status'] == 'sent'

    resumed = CentralProactive(db, 'A', path, SelectDeadline(), providers=providers)
    after_restart = asyncio.run(resumed.wake(now.replace(hour=11)))
    assert after_restart['outbox_id'] is None
    assert asyncio.run(resumed.deliver(now.replace(hour=11), send)) == []
    assert messages == ['Synthetic bill deadline']

    missed_repeat = asyncio.run(resumed.wake(now.replace(day=2)))
    assert missed_repeat['candidate_ids'] == []
    three_days_before = asyncio.run(resumed.wake(now.replace(day=5)))
    assert three_days_before['decision'] == 'ready'
    assert three_days_before['candidates'][0]['facts']['reminder_stage_days'] == 3
    assert three_days_before['candidate_ids'][0] != first['candidate_ids'][0]
    assert asyncio.run(resumed.deliver(now.replace(day=5), send))[0]['status'] == 'sent'

    missed_repeat = asyncio.run(resumed.wake(now.replace(day=6)))
    assert missed_repeat['candidate_ids'] == []
    one_day_before = asyncio.run(resumed.wake(now.replace(day=7)))
    assert one_day_before['decision'] == 'ready'
    assert one_day_before['candidates'][0]['facts']['reminder_stage_days'] == 1
    assert one_day_before['candidate_ids'][0] != three_days_before['candidate_ids'][0]
    assert asyncio.run(resumed.deliver(now.replace(day=7), send))[0]['status'] == 'sent'
    assert messages == [
        'Synthetic bill deadline',
        'Synthetic bill deadline',
        'Synthetic bill deadline',
    ]


def test_legacy_daily_delivery_counts_as_seven_day_stage(db, tmp_path):
    proposal, _ = create_document(db, tmp_path)
    DocumentPipeline(db, 'A').confirm(proposal['document_id'], {})
    due_date = '2026-12-12'
    with db.connection:
        db.connection.execute(
            'UPDATE documents SET due_date=? WHERE document_id=?',
            (due_date, proposal['document_id']),
        )
    path = tmp_path / 'state.db'
    target = PennyDB(path)
    db.connection.backup(target.connection)
    target.close()

    class SelectDeadline:
        async def choose(self, candidates, day, stale, last_sync):
            return {'status': 'ready', 'event_id': candidates[0]['event_id'],
                    'message': 'Synthetic bill deadline'}

    engine_db = PennyDB(path)
    try:
        engine = CentralProactive(
            engine_db, 'A', path, SelectDeadline(),
            providers=[DocumentReminderProvider()],
        )
        legacy_event = (
            f'documents:deadline:{proposal["document_id"]}:{due_date}:2026-12-06'
        )
        with engine_db.connection:
            engine_db.connection.execute(
                'INSERT INTO central_handled(account_id,event_id,status) VALUES (?,?,?)',
                ('A', legacy_event, 'sent'),
            )

        after_legacy_delivery = asyncio.run(engine.wake(
            datetime(2026, 12, 7, 9, tzinfo=ZoneInfo('Europe/Rome'))
        ))
        assert after_legacy_delivery['candidate_ids'] == []

        three_day_stage = asyncio.run(engine.wake(
            datetime(2026, 12, 9, 9, tzinfo=ZoneInfo('Europe/Rome'))
        ))
        assert three_day_stage['decision'] == 'ready'
        assert three_day_stage['candidates'][0]['facts']['reminder_stage_days'] == 3
    finally:
        engine_db.close()


def test_paid_before_delivery_suppresses_alert_and_requeues_other_items(db, tmp_path):
    proposal, _ = create_document(db, tmp_path)
    DocumentPipeline(db, 'A').confirm(proposal['document_id'], {})
    path = tmp_path / 'state.db'
    target = PennyDB(path)
    db.connection.backup(target.connection)

    class SelectCombined:
        async def choose(self, candidates, day, stale, last_sync):
            ids = [item['event_id'] for item in candidates]
            has_document = any(item.get('feature') == 'documents' for item in candidates)
            has_budget = any(item.get('feature') == 'budget' for item in candidates)
            if has_document and has_budget:
                message = 'Bill deadline and budget update.'
            elif has_document:
                message = 'Bill deadline update.'
            else:
                message = 'Budget update.'
            return {'status': 'ready', 'event_ids': ids, 'message': message}

    now = datetime(2026, 12, 1, 9, tzinfo=ZoneInfo('Europe/Rome'))
    engine_db = target
    try:
        engine = CentralProactive(engine_db, 'A', path, SelectCombined(), providers=[DocumentReminderProvider()])
        reminder = engine.store.add_reminder('Review monthly budget', '2026-12-01')
        budget = {'source': 'finance', 'event_id': 'budget-1', 'feature': 'budget',
                  'facts': {'verified': ['Budget review is due']}}
        queued = asyncio.run(engine.wake(now, manual_candidates=[budget]))
        document_event = next(ident for ident in queued['selected_ids'] if ident.startswith('documents:deadline:'))

        record_bill_payment_status(engine_db, 'A', proposal['document_id'], 'paid')

        messages = []
        async def send(message):
            messages.append(message)

        cancelled = asyncio.run(engine.deliver(now, send))
        assert cancelled[0]['status'] == 'cancelled'
        assert cancelled[0]['reason'] == 'document_paid'
        assert cancelled[0]['suppressed_event_ids'] == [document_event]
        assert messages == []
        assert not engine.known('finance:budget-1')
        assert not engine.known('reminder:' + reminder['id'])
        assert engine.store.reminders()

        engine_db.close()
        engine_db = PennyDB(path)
        resumed = CentralProactive(engine_db, 'A', path, SelectCombined(), providers=[DocumentReminderProvider()])
        resumed.store.update(enabled=0)
        assert asyncio.run(resumed.wake(now.replace(hour=10), manual_candidates=[budget]))['status'] == 'paused'
        resumed.store.update(enabled=1)

        second = asyncio.run(resumed.wake(now.replace(hour=10), manual_candidates=[budget]))
        assert not any(ident.startswith('documents:deadline:') for ident in second['candidate_ids'])
        assert asyncio.run(resumed.deliver(now.replace(hour=10), send))[0]['status'] == 'sent'
        assert 'Budget update.' in messages[0]
        assert 'Review monthly budget' in messages[0]
        assert 'Bill deadline' not in messages[0]

        record_bill_payment_status(engine_db, 'A', proposal['document_id'], 'unpaid')
        restored = asyncio.run(resumed.wake(now.replace(hour=11)))
        assert any(ident.startswith('documents:deadline:') for ident in restored['candidate_ids'])
        assert restored['candidates'][0]['facts']['payment_status'] == 'unpaid'
    finally:
        engine_db.close()


def test_document_alert_configuration_is_independent(db):
    preferences = Preferences(db, 'A')
    from penny.proactive.memory import Autonomy
    assert '/proactive' in preferences.handle('/menu')
    assert 'not recognized' in preferences.handle('/documents')
    preferences.handle('/proactive')
    preferences.handle('pause')
    assert not Autonomy(db, 'A').state()['enabled']


def test_telegram_upload_review_and_reopen_without_real_telegram(tmp_path):
    session = TelegramSession.open(tmp_path / 'output', None, 'A')
    db = PennyDB(session.database)
    profile = {'profile': {'profile_id': 'A', 'name': 'A', 'employment_type': 'test', 'expected_monthly_income_cents': None}}
    account = {'account_id': 'A', 'profile_id': 'A', 'opening_balance_cents': 0, 'currency': 'EUR'}
    db.create_profile(profile, account)
    db.close()
    (session.path / 'wizard.json').write_text('{"step":"done","source":"csv"}', encoding='utf-8')
    handler = TelegramHandlers(session, 'A', '42', {'mode': 'normal'})
    async def download(custom_path): Path(custom_path).write_bytes(b'%PDF mock')
    message = SimpleNamespace(document=SimpleNamespace(file_name='bill.pdf', file_id='file'), reply_text=AsyncMock())
    update = SimpleNamespace(effective_chat=SimpleNamespace(id=42, type='private'), effective_message=message)
    context = SimpleNamespace(bot=SimpleNamespace(get_file=AsyncMock(return_value=SimpleNamespace(download_to_drive=download))))
    with patch('penny.documents.ingestion.pipeline.extract_text', return_value=TEXT):
        asyncio.run(handler.file(update, context))
    assert 'Document proposal' in message.reply_text.await_args.args[0]
    for text in ('amount_cents=97.50', 'confirm'):
        message = SimpleNamespace(text=text, reply_text=AsyncMock())
        update = SimpleNamespace(effective_chat=SimpleNamespace(id=42, type='private'), effective_message=message)
        asyncio.run(handler.message(update, None))
    assert 'confirmed' in message.reply_text.await_args.args[0]
    db = PennyDB(session.database)
    try:
        row = dict(db.connection.execute('SELECT * FROM documents').fetchone())
        assert (row['status'], row['amount_cents']) == ('confirmed', 9750)
    finally:
        db.close()


def test_telegram_photo_uses_image_extraction_without_ocr(tmp_path):
    session = TelegramSession.open(tmp_path / 'output', None, 'A')
    db = PennyDB(session.database)
    profile = {'profile': {'profile_id': 'A', 'name': 'A', 'employment_type': 'test', 'expected_monthly_income_cents': None}}
    account = {'account_id': 'A', 'profile_id': 'A', 'opening_balance_cents': 0, 'currency': 'EUR'}
    db.create_profile(profile, account)
    db.close()
    (session.path / 'wizard.json').write_text('{"step":"done","source":"csv"}', encoding='utf-8')
    handler = TelegramHandlers(session, 'A', '42', {'mode': 'normal'})
    async def download(custom_path): Path(custom_path).write_bytes(b'photo mock')
    message = SimpleNamespace(photo=[SimpleNamespace(file_id='photo')], reply_text=AsyncMock())
    update = SimpleNamespace(effective_chat=SimpleNamespace(id=42, type='private'), effective_message=message)
    context = SimpleNamespace(bot=SimpleNamespace(get_file=AsyncMock(return_value=SimpleNamespace(download_to_drive=download))))
    with patch('penny.documents.ingestion.pipeline.extract_text_from_image', return_value=TEXT) as extract:
        asyncio.run(handler.file(update, context))
    extract.assert_called_once()
    assert 'Document proposal' in message.reply_text.await_args.args[0]


def test_simulation_uses_real_document_pipeline_and_deadline_provider(tmp_path):
    root = Path(__file__).resolve().parents[1]
    doc = tmp_path / 'bill.pdf'
    doc.write_bytes(b'%PDF synthetic')
    labels = tmp_path / 'labels.json'
    labels.write_text(json.dumps({'document_type': 'bill', 'vendor': 'Gas Demo',
                                  'amount_cents': 9600, 'issue_date': '2026-12-01',
                                  'due_date': '2026-12-05', 'service_type': 'gas',
                                  'category': 'utilities'}), encoding='utf-8')
    scenario = {'profile': 'A', 'profile_file': str(root / 'simulation/datasets/profile_A_config.json'),
                'history_file': str(root / 'simulation/datasets/profile_A.json'),
                'events': [{'day': 1, 'type': 'upload_document', 'file': str(doc),
                            'expected': str(labels), 'review': True}]}
    scenario_path = tmp_path / 'scenario.yml'
    scenario_path.write_text(yaml.safe_dump(scenario), encoding='utf-8')
    config = yaml.safe_load((root / 'config/simulation_finance_A.yml').read_text(encoding='utf-8'))
    config['simulation']['scenario'] = str(scenario_path)
    config['simulation']['duration_days'] = 1
    config['paths']['output'] = str(tmp_path / 'runs')
    config_path = tmp_path / 'config.yml'
    config_path.write_text(yaml.safe_dump(config), encoding='utf-8')
    class Decider:
        async def choose(self, candidates, day, stale, last_sync):
            return {'status': 'ready', 'event_id': candidates[0]['event_id'], 'message': 'Synthetic reminder'}
    registered = []
    with patch('penny.documents.ingestion.pipeline.extract_text', return_value=TEXT):
        output = run(config_path, agent_factory=lambda config, tools: registered.extend(tool.name for tool in tools),
                     decider_factory=lambda *_: Decider())
    events = json.loads((output / 'events.json').read_text(encoding='utf-8'))
    upload = next(event for event in events if event['type'] == 'upload_document')
    assert upload['document_evaluation']['extraction_passed']
    assert upload['document_evaluation']['final_matches_labels']
    assert {'get_document_info', 'get_upcoming_document_deadlines',
            'set_bill_payment_status'} <= set(registered)
    reminder = next(event for event in events if event['type'] == 'proactive_wake' and any(item.get('feature') == 'documents' for item in event['response']['candidates']))
    assert reminder['response']['status'] == 'checked'
    assert reminder['response']['selected_ids']
    assert reminder['delivery'][0]['status'] == 'sent'
    assert reminder['messages'] == ['Synthetic reminder']


def test_simulation_records_bill_payment_updates_with_shared_agent(tmp_path):
    root = Path(__file__).resolve().parents[1]
    doc = tmp_path / 'bill.pdf'
    doc.write_bytes(b'%PDF synthetic payment status')
    labels = tmp_path / 'labels.json'
    labels.write_text(json.dumps({
        'document_type': 'bill',
        'vendor': 'Gas Demo',
        'amount_cents': 9600,
        'issue_date': '2026-12-01',
        'due_date': '2026-12-05',
        'service_type': 'gas',
        'category': 'utilities',
    }), encoding='utf-8')
    scenario = {
        'profile': 'A',
        'profile_file': str(root / 'simulation/datasets/profile_A_config.json'),
        'history_file': str(root / 'simulation/datasets/profile_A.json'),
        'events': [
            {'day': 1, 'type': 'upload_document', 'file': str(doc),
             'expected': str(labels), 'review': True},
            {'day': 1, 'type': 'message',
             'text': 'What is the payment status of my latest gas bill?'},
            {'day': 1, 'type': 'message', 'text': 'I paid the gas bill.'},
            {'day': 1, 'type': 'message',
             'text': 'What is the payment status of my latest gas bill?'},
        ],
    }
    scenario_path = tmp_path / 'scenario.yml'
    scenario_path.write_text(yaml.safe_dump(scenario), encoding='utf-8')
    config = yaml.safe_load(
        (root / 'config/simulation_finance_A.yml').read_text(encoding='utf-8')
    )
    config['simulation']['scenario'] = str(scenario_path)
    config['simulation']['duration_days'] = 1
    config['paths']['output'] = str(tmp_path / 'runs')
    config_path = tmp_path / 'config.yml'
    config_path.write_text(yaml.safe_dump(config), encoding='utf-8')

    class QuietDecider:
        async def choose(self, candidates, day, stale, last_sync):
            return {'status': 'skipped', 'reason': 'test'}

    with patch('penny.documents.ingestion.pipeline.extract_text', return_value=TEXT):
        output = run(
            config_path,
            agent_factory=lambda model_config, tools: Conversation(build_graph(
                model_config,
                tools,
                model=FakeModel('get_document_info', {
                    'service_type': 'gas',
                    'latest_only': True,
                }),
                guard_model=FakeGuard(),
            )),
            decider_factory=lambda *_: QuietDecider(),
        )

    events = json.loads((output / 'events.json').read_text(encoding='utf-8'))
    messages = [event for event in events if event['type'] == 'message']
    first_read = next(item for item in messages[0]['response']['tool_trace']
                      if item['type'] == 'tool_result')
    write_call = next(item for item in messages[1]['response']['tool_trace']
                      if item['type'] == 'tool_call')
    final_read = next(item for item in messages[2]['response']['tool_trace']
                      if item['type'] == 'tool_result')
    assert json.loads(first_read['content'])['documents'][0]['payment_status'] == 'unknown'
    assert write_call['name'] == 'set_bill_payment_status'
    assert write_call['arguments']['payment_status'] == 'paid'
    assert json.loads(final_read['content'])['documents'][0]['payment_status'] == 'paid'

    persisted = PennyDB(output / 'state.db')
    try:
        row = persisted.connection.execute(
            "SELECT payment_status FROM documents WHERE status='confirmed'"
        ).fetchone()
        assert row['payment_status'] == 'paid'
    finally:
        persisted.close()
