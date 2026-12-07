from copy import deepcopy

import pytest

import users.query as qry


def get_sample():
    return deepcopy(qry.TEST_SAMPLE)


@pytest.fixture(scope='function')
def temp_user():
    user_id = qry.add(get_sample())
    yield user_id
    if qry.is_valid(user_id):
        qry.delete(user_id)


def test_add(temp_user):
    assert isinstance(temp_user, str)
    user = qry.fetch_by_key(temp_user)
    assert user[qry.NAME] == qry.TEST_SAMPLE[qry.NAME]
    assert user[qry.AUTH_KEY] == qry.TEST_SAMPLE[qry.AUTH_KEY]
    assert user[qry.ID] == temp_user


def test_add_does_not_change_arg():
    sample = get_sample()
    user_id = qry.add(sample)
    assert qry.ID not in sample
    qry.delete(user_id)


def test_add_same_name_twice_gets_unique_ids():
    id1 = qry.add(get_sample())
    id2 = qry.add(get_sample())
    assert id1 != id2
    qry.delete(id1)
    qry.delete(id2)


@pytest.mark.parametrize('fld_nm', qry.REQUIRED_FLDS)
def test_add_missing_fld(fld_nm):
    sample = get_sample()
    del sample[fld_nm]
    with pytest.raises(ValueError):
        qry.add(sample)


@pytest.mark.parametrize('fld_nm', qry.REQUIRED_FLDS)
def test_add_blank_fld(fld_nm):
    sample = get_sample()
    sample[fld_nm] = '  '
    with pytest.raises(ValueError):
        qry.add(sample)


def test_fetch_by_key_not_there():
    assert qry.fetch_by_key('A Very Unlikely Id') is None


def test_fetch_list(temp_user):
    users = qry.fetch_list()
    assert isinstance(users, list)
    assert len(users) > 0


def test_fetch_dict(temp_user):
    users = qry.fetch_dict()
    assert isinstance(users, dict)
    assert temp_user in users


def test_update(temp_user):
    qry.update(temp_user, {qry.NAME: 'New Name', qry.AUTH_KEY: 'new-key'})
    user = qry.fetch_by_key(temp_user)
    assert user[qry.NAME] == 'New Name'
    assert user[qry.AUTH_KEY] == 'new-key'


def test_update_not_there():
    with pytest.raises(ValueError):
        qry.update('not an existing id', {qry.NAME: 'something'})


def test_update_blank_name(temp_user):
    with pytest.raises(ValueError):
        qry.update(temp_user, {qry.NAME: ''})


def test_update_id(temp_user):
    with pytest.raises(ValueError):
        qry.update(temp_user, {qry.ID: 'new id'})


def test_delete(temp_user):
    qry.delete(temp_user)
    assert qry.fetch_by_key(temp_user) is None


def test_delete_not_there():
    with pytest.raises(ValueError):
        qry.delete('not an existing id')


def test_password_is_hashed_and_verified(temp_user):
    stored = qry.get_cache(qry.COLLECT).fetch_by_key(temp_user)
    assert qry.PASSWORD not in stored
    assert stored[qry.PASSWORD_HASH] != qry.TEST_SAMPLE[qry.PASSWORD]
    assert qry.check_password(temp_user, qry.TEST_SAMPLE[qry.PASSWORD])
    assert not qry.check_password(temp_user, 'wrong-password')


def test_reads_hide_passwords_without_changing_storage(temp_user):
    before = qry.get_cache(qry.COLLECT).fetch_by_key(temp_user)
    records = [qry.fetch_by_key(temp_user),
               qry.fetch_dict()[temp_user]] + qry.fetch_list()
    for record in records:
        assert qry.PASSWORD not in record
        assert qry.PASSWORD_HASH not in record
    assert qry.get_cache(qry.COLLECT).fetch_by_key(temp_user) == before


def test_password_change_preserves_input(temp_user):
    changes = {qry.PASSWORD: 'new-test-password'}
    original = dict(changes)
    qry.update(temp_user, changes)
    assert changes == original
    assert qry.check_password(temp_user, 'new-test-password')
    assert not qry.check_password(temp_user, qry.TEST_SAMPLE[qry.PASSWORD])


def test_name_change_preserves_password(temp_user):
    qry.update(temp_user, {qry.NAME: 'Another Name'})
    assert qry.check_password(temp_user, qry.TEST_SAMPLE[qry.PASSWORD])


@pytest.mark.parametrize('password', [None, '', '   ', 123, [], {}])
def test_invalid_password_update_preserves_existing(temp_user, password):
    with pytest.raises(ValueError):
        qry.update(temp_user, {qry.PASSWORD: password})
    assert qry.check_password(temp_user, qry.TEST_SAMPLE[qry.PASSWORD])


@pytest.mark.parametrize('password', [None, '', '   ', 123, [], {}])
def test_invalid_password_create(password):
    sample = get_sample()
    sample[qry.PASSWORD] = password
    with pytest.raises(ValueError):
        qry.add(sample)


def test_cannot_supply_hash_directly(temp_user):
    with pytest.raises(ValueError):
        qry.update(temp_user, {qry.PASSWORD_HASH: 'injected-hash'})
    sample = get_sample()
    sample[qry.PASSWORD_HASH] = 'injected-hash'
    with pytest.raises(ValueError):
        qry.add(sample)
    assert qry.check_password(temp_user, qry.TEST_SAMPLE[qry.PASSWORD])


@pytest.mark.parametrize('password', [None, '', '   ', 123])
def test_invalid_password_check(temp_user, password):
    assert not qry.check_password(temp_user, password)


def test_missing_user_cannot_authenticate():
    assert not qry.check_password('missing-user', 'some-password')


@pytest.fixture
def legacy_user():
    from uuid import uuid4
    user_id = uuid4().hex
    # Insert the old record shape directly, as it predates password support.
    qry.fetch_list()
    qry.get_cache(qry.COLLECT).add({
        qry.ID: user_id, qry.NAME: 'Legacy User', qry.AUTH_KEY: 'old-key',
    })
    yield user_id
    if qry.is_valid(user_id):
        qry.delete(user_id)


def test_legacy_user_remains_usable(legacy_user):
    assert qry.fetch_by_key(legacy_user)[qry.NAME] == 'Legacy User'
    assert not qry.check_password(legacy_user, 'any-password')
    qry.update(legacy_user, {qry.NAME: 'Updated Legacy User'})
    assert qry.fetch_by_key(legacy_user)[qry.NAME] == 'Updated Legacy User'
    assert not qry.check_password(legacy_user, 'any-password')
    qry.update(legacy_user, {qry.PASSWORD: 'first-password'})
    assert qry.check_password(legacy_user, 'first-password')
    qry.delete(legacy_user)
    assert qry.fetch_by_key(legacy_user) is None


def test_has_password(temp_user, legacy_user):
    assert qry.has_password(temp_user)
    assert not qry.has_password(legacy_user)
    assert not qry.has_password('no such user')


def test_same_password_has_different_salts(temp_user):
    other_id = qry.add(get_sample())
    try:
        cache = qry.get_cache(qry.COLLECT)
        assert (cache.fetch_by_key(temp_user)[qry.PASSWORD_HASH]
                != cache.fetch_by_key(other_id)[qry.PASSWORD_HASH])
    finally:
        qry.delete(other_id)


def test_add_preserves_password_input():
    sample = get_sample()
    original = deepcopy(sample)
    user_id = qry.add(sample)
    try:
        assert sample == original
    finally:
        qry.delete(user_id)


def test_legacy_import_preserves_ids_and_does_not_overwrite(monkeypatch):
    from uuid import uuid4
    from users import migrate_legacy
    user_id = uuid4().hex
    old = {qry.ID: user_id, qry.NAME: 'Old App User', qry.AUTH_KEY: 'key'}
    # Simulate both an old application record and an unrelated login record.
    original_fetch = migrate_legacy.dbc.fetch_all

    def legacy_source(db, collection, **kwargs):
        if collection in ('Users', 'users'):
            return [dict(old), {'email': 'old@x'}]
        return original_fetch(db, collection, **kwargs)

    monkeypatch.setattr(migrate_legacy.dbc, 'fetch_all', legacy_source)
    try:
        assert migrate_legacy.migrate() == 1
        assert qry.fetch_by_key(user_id)[qry.NAME] == 'Old App User'
        assert not qry.check_password(user_id, 'anything')
        qry.update(user_id, {qry.NAME: 'Changed'})
        assert migrate_legacy.migrate() == 0
        assert qry.fetch_by_key(user_id)[qry.NAME] == 'Changed'
    finally:
        if qry.is_valid(user_id):
            qry.delete(user_id)


# --- Author logins with temporary passwords (issue #50) ---

def _new_person_id():
    """A made-up person id, so each test gets its own person."""
    from uuid import uuid4
    return uuid4().hex


def test_create_author_login():
    person_id = _new_person_id()
    login = qry.create_author_login(person_id, 'Ada Lovelace')
    try:
        user = qry.fetch_by_key(login[qry.ID])
        assert user[qry.PERSON_ID] == person_id
        assert user[qry.MUST_CHANGE_PASSWORD] is True
        assert login[qry.USERNAME].startswith('ada.lovelace')
        # The temporary password works, but isn't stored as plain text.
        assert qry.check_password(login[qry.ID], login['temp_password'])
        assert login['temp_password'] not in str(user)
    finally:
        qry.delete(login[qry.ID])


def test_one_login_per_person():
    person_id = _new_person_id()
    login = qry.create_author_login(person_id, 'Grace Hopper')
    try:
        assert qry.create_author_login(person_id, 'Grace Hopper') is None
        assert qry.fetch_by_person(person_id)[qry.ID] == login[qry.ID]
    finally:
        qry.delete(login[qry.ID])


def test_usernames_are_unique():
    first = qry.create_author_login(_new_person_id(), 'Sam Lee')
    second = qry.create_author_login(_new_person_id(), 'Sam Lee')
    try:
        assert first[qry.USERNAME] != second[qry.USERNAME]
        assert second[qry.USERNAME].startswith(first[qry.USERNAME])
    finally:
        qry.delete(first[qry.ID])
        qry.delete(second[qry.ID])


def test_temp_passwords_differ():
    assert qry.make_temp_password() != qry.make_temp_password()
    assert len(qry.make_temp_password()) >= 12


def test_username_from_unusual_name():
    assert qry.make_username('  José   O\'Brien-Smith ').startswith(
        'jos.o.brien.smith')
    assert qry.make_username('!!!').startswith('author')


def test_new_password_clears_must_change():
    login = qry.create_author_login(_new_person_id(), 'Temp Author')
    try:
        qry.update(login[qry.ID], {qry.PASSWORD: 'my-own-password'})
        user = qry.fetch_by_key(login[qry.ID])
        assert user[qry.MUST_CHANGE_PASSWORD] is False
        assert qry.check_password(login[qry.ID], 'my-own-password')
        assert not qry.check_password(login[qry.ID], login['temp_password'])
    finally:
        qry.delete(login[qry.ID])
