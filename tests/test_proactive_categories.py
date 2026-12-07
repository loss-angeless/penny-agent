import asyncio
import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
import yaml

from penny.core.db import PennyDB
from penny.core.preferences import Preferences, SimulationCategory
from penny.core.proactive import ProactiveStore
from penny.finance.repository import FinancialRepository
from tests.test_finance_repository import db
from simulation.runner import run


def configure(prefs, feature, **values):
    with prefs.db.connection:
        prefs.set_state(feature, **values)


def test_independent_configuration_and_approval(db):
    prefs = Preferences(db, 'A')
    assert '/report' in prefs.handle('/menu')
    assert 'not recognized' in prefs.handle('/checkin')
    prefs.handle('/report')
    prefs.handle('configure')
    prefs.handle('default')
    prefs.handle('2')
    assert prefs.state('report')['enabled'] == 1
    assert prefs.state('budget')['enabled'] == 0
    prefs.handle('/budget')
    prefs.handle('configure')
    assert 'Proposed' in prefs.handle('housing=500', date(2026, 11, 30))
    assert db.connection.execute('SELECT COUNT(*) FROM recurring_budget_versions').fetchone()[0] == 0
    prefs.handle('groceries=100,transport=50', date(2026, 11, 30))
    prefs.handle('confirm', date(2026, 11, 30))
    prefs.handle('default', date(2026, 11, 30))
    prefs.handle('3', date(2026, 11, 30))
    assert prefs.state('budget')['enabled'] == 1
    repo = FinancialRepository(db, 'A')
    assert {x['category']: x['limit_cents'] for x in repo.get_budgets('2026-12')} == {'groceries': 10000, 'transport': 5000}
    assert repo.get_budgets('2026-10') != repo.get_budgets('2026-12')
    prefs.handle('/budget'); prefs.handle('pause')
    assert not prefs.state('budget')['enabled'] and prefs.state('report')['enabled']


def test_independent_quotas_and_dedup(db):
    prefs = Preferences(db, 'A')
    configure(prefs, 'report', enabled=1, weekly_limit=1)
    configure(prefs, 'budget', enabled=1, weekly_limit=1)
    day = date(2026, 11, 30)
    report, budget = ProactiveStore(db, 'A', 'report'), ProactiveStore(db, 'A', 'budget')
    assert report.reserve(day, 'finance:report:1', 'Report')
    assert not report.quota(day)
    assert budget.quota(day)
    assert budget.reserve(day, 'finance:budget:1', 'Budget')
    assert not budget.reserve(day, 'finance:budget:1', 'Duplicate')
    assert not ProactiveStore(db, 'A', 'budget').quota(day)


def test_missing_income_is_saved_only_after_approval(db):
    with db.connection:
        db.connection.execute("UPDATE profiles SET expected_monthly_income_cents=NULL WHERE profile_id='A'")
    prefs = Preferences(db, 'A')
    prefs.handle('/budget'); prefs.handle('configure')
    assert 'fixed' in prefs.handle('2000').lower()
    prefs.handle('none', date(2026, 11, 30))
    assert db.connection.execute("SELECT expected_monthly_income_cents FROM profiles WHERE profile_id='A'").fetchone()[0] is None
    prefs.handle('groceries=100', date(2026, 11, 30))
    prefs.handle('confirm'); prefs.handle('default'); prefs.handle('2')
    assert db.connection.execute("SELECT expected_monthly_income_cents FROM profiles WHERE profile_id='A'").fetchone()[0] == 200000


def test_old_settings_and_pending_are_retired(db):
    db.connection.executescript("""
        CREATE TABLE checkin_settings(account_id TEXT PRIMARY KEY, enabled INTEGER, weekly_limit INTEGER, wizard_step TEXT);
        INSERT INTO checkin_settings VALUES ('A',1,5,NULL);
        CREATE TABLE proactive_outbox(account_id TEXT,feature TEXT,event_id TEXT,message TEXT,slot_date TEXT,status TEXT,attempts INTEGER DEFAULT 0,next_attempt_at TEXT,last_error TEXT,possibly_sent INTEGER DEFAULT 0,PRIMARY KEY(account_id,feature,event_id));
        INSERT INTO proactive_outbox VALUES ('A','financial_checkin','old','old','2026-11-30','pending',0,NULL,NULL,0);
        INSERT INTO proactive_outbox VALUES ('A','financial_checkin','sent','sent','2026-11-30','sent',1,NULL,NULL,0);
    """)
    prefs = Preferences(db, 'A')
    assert not prefs.state('report')['enabled'] and not prefs.state('budget')['enabled']
    assert db.connection.execute('SELECT COUNT(*) FROM checkin_settings').fetchone()[0] == 0
    assert [r[0] for r in db.connection.execute('SELECT status FROM proactive_outbox ORDER BY event_id')] == ['cancelled', 'sent']


def test_simulation_limits_are_independent(db):
    prefs = Preferences(db, 'A')
    for feature in ('report', 'budget'): configure(prefs, feature, enabled=1, weekly_limit=1)
    day = date(2026, 11, 30)
    report, budget = SimulationCategory(prefs, 'report'), SimulationCategory(prefs, 'budget')
    assert asyncio.run(report.record(day, 'report-1', 'message'))
    assert report.eligibility(day, 'report-2') == 'limit_reached'
    assert budget.eligibility(day, 'budget-1') == 'eligible'


@pytest.mark.parametrize('profile', ['A', 'B'])
def test_full_simulation_preloads_categories_and_records_events(tmp_path, profile):
    root = Path(__file__).resolve().parents[1]
    scenario = yaml.safe_load((root / f'simulation/scenarios/profile_{profile}.yml').read_text(encoding='utf-8'))
    scenario['events'] = [event for event in scenario['events'] if event['type'] == 'bank_transaction' and event['day'] <= 7]
    scenario_path = tmp_path / 'scenario.yml'
    scenario_path.write_text(yaml.safe_dump(scenario), encoding='utf-8')
    config = yaml.safe_load((root / f'config/simulation_finance_{profile}.yml').read_text(encoding='utf-8'))
    config['simulation'].update(scenario=str(scenario_path), duration_days=8)
    config['paths']['output'] = str(tmp_path / 'runs')
    config_path = tmp_path / 'config.yml'
    config_path.write_text(yaml.safe_dump(config), encoding='utf-8')

    class Decider:
        async def choose(self, candidates, day, stale, last_sync):
            return {'status': 'ready', 'event_id': candidates[0]['event_id'], 'message': 'Synthetic notification'}

    result = run(config_path, agent_factory=lambda *_: None, decider_factory=lambda *_: Decider())
    events = json.loads((result / 'events.json').read_text(encoding='utf-8'))
    recorded = [item for item in events if item['type'] == 'checkin' and item['response']['status'] == 'recorded']
    assert {item['feature'] for item in recorded} == {'report', 'budget'}
    identities = [(item['feature'], item['response']['event_id']) for item in recorded]
    assert len(identities) == len(set(identities))
