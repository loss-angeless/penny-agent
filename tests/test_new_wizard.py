from unittest.mock import patch

import pytest

from penny.storage.db import PennyDB
from penny.core.session import TelegramSession
from penny.core.dialogs.wizard import Wizard


def test_setup_confirms_detected_income(tmp_path):
    session = TelegramSession.open(tmp_path, None, 'A')
    wizard = Wizard(session, 'A', {})

    async def fake_bank():
        db = PennyDB(session.database)
        db.create_profile({'profile': {'profile_id': 'A', 'name': 'Ada', 'employment_type': 'employee', 'expected_monthly_income_cents': None}},
                          {'account_id': 'A', 'profile_id': 'A', 'opening_balance_cents': 0, 'currency': 'EUR'})
        db.close()
        wizard.data['detected_income'] = 200000

    async def run():
        await wizard.message('Ada')
        await wizard.message('employee')
        assert 'Connect Revoloot' in await wizard.message('csv')
        with patch.object(wizard, 'setup_revoloot', side_effect=fake_bank):
            assert '2000.00' in await wizard.message('revoloot')
        assert not wizard.done
        assert 'Setup complete' in await wizard.message('confirm')

    # This isolated path has no asynchronous I/O; no socket-based event loop
    # is needed in restricted Windows environments.
    with pytest.raises(StopIteration):
        run().send(None)
    db = PennyDB(session.database)
    assert db.connection.execute('SELECT expected_monthly_income_cents FROM profiles').fetchone()[0] == 200000
    db.close()
