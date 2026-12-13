import json
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
import yaml

from penny.storage.db import PennyDB
from penny.core.dialogs.preferences import Preferences
from penny.finance.repository import FinancialRepository
from tests.test_finance_repository import db
from simulation.runtime.runner import run


def configure(prefs, feature, **values):
    with prefs.db.connection:
        prefs.set_state(feature, **values)


def test_independent_configuration_and_approval(db):
    prefs = Preferences(db, 'A')
    assert '/proactive' in prefs.handle('/menu')
    assert 'not recognized' in prefs.handle('/checkin')
    assert 'not recognized' in prefs.handle('/report')
    from penny.proactive.memory import Autonomy
    original = Autonomy(db, 'A').state()['report_days']
    assert 'report every' not in prefs.handle('/proactive')
    assert 'Choose wakes' in prefs.handle('report')
    assert Autonomy(db, 'A').state()['report_days'] == original
    assert prefs.state('budget')['enabled'] == 0
    prefs.handle('/budget')
    prefs.handle('configure')
    assert 'Proposed' in prefs.handle('housing=500', date(2026, 11, 30))
    assert db.connection.execute('SELECT COUNT(*) FROM recurring_budget_versions').fetchone()[0] == 0
    prefs.handle('groceries=100,transport=50', date(2026, 11, 30))
    prefs.handle('confirm', date(2026, 11, 30))
    prefs.handle('default', date(2026, 11, 30))
    assert prefs.state('budget')['enabled'] == 1
    repo = FinancialRepository(db, 'A')
    assert {x['category']: x['limit_cents'] for x in repo.get_budgets('2026-12')} == {'groceries': 10000, 'transport': 5000}
    assert repo.get_budgets('2026-10') != repo.get_budgets('2026-12')
    prefs.handle('/proactive'); prefs.handle('pause')
    assert not Autonomy(db, 'A').state()['enabled']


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


@pytest.mark.parametrize('profile', ['A', 'B'])
def test_full_simulation_preloads_categories_and_records_events(tmp_path, profile):
    root = Path(__file__).resolve().parents[1]

    expected = json.loads(
        (root / 'simulation/datasets/references/expected_results.json')
        .read_text(encoding='utf-8')
    )

    thresholds = expected['profiles'][profile]['timeline']['threshold_events']

    first_day = min(
        event['first_candidate_day'] for event in thresholds
    )

    expected_ids = {
        'finance:' + event['event_key']
        for event in thresholds
        if event['first_candidate_day'] == first_day
    }

    scenario = yaml.safe_load(
        (root / f'simulation/scenarios/profile_{profile}.yml')
        .read_text(encoding='utf-8')
    )

    scenario['events'] = [
        event for event in scenario['events']
        if event['type'] == 'bank_transaction'
        and event['day'] <= first_day
    ]

    scenario_path = tmp_path / 'scenario.yml'
    scenario_path.write_text(
        yaml.safe_dump(scenario),
        encoding='utf-8'
    )

    config = yaml.safe_load(
        (root / f'config/simulation_profile_{profile}.yml')
        .read_text(encoding='utf-8')
    )

    config['simulation'].update(
        scenario=str(scenario_path),
        duration_days=first_day
    )

    config['paths']['output'] = str(tmp_path / 'runs')

    config_path = tmp_path / 'config.yml'
    config_path.write_text(
        yaml.safe_dump(config),
        encoding='utf-8'
    )

    class Decider:
        async def choose(self, candidates, day, stale, last_sync):
            return {
                'status': 'ready',
                'event_id': candidates[0]['event_id'],
                'message': 'Synthetic notification'
            }

    result = run(
        config_path,
        agent_factory=lambda *_: None,
        decider_factory=lambda *_: Decider()
    )

    events = json.loads(
        (result / 'events.json').read_text(encoding='utf-8')
    )

    recorded = [
        item for item in events
        if item['type'] == 'proactive_wake'
        and item['delivery']
    ]

    identities = [
        item['response']['selected']
        for item in recorded
    ]

    assert not any(':report:' in ident for ident in identities)
    assert any(ident in expected_ids for ident in identities)
    assert len(identities) == len(set(identities))
