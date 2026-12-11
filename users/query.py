"""User CRUD. New users require a password; old records remain readable."""
import re
import secrets
from uuid import uuid4

from werkzeug.security import generate_password_hash, check_password_hash
from backendcore.data.caching import needs_cache, get_cache

DB = 'usersDB'
# SQLite table names are case-insensitive; BackEndCore already uses users.
COLLECT = 'WorkbenchUsers'

ID = 'id'
NAME = 'name'
AUTH_KEY = 'auth_key'
PASSWORD = 'password'
PASSWORD_HASH = 'password_hash'
# Author logins (issue #50):
USERNAME = 'username'
# Which person (in the People table) this login belongs to.
PERSON_ID = 'person_id'
# True until the author replaces their temporary password.
MUST_CHANGE_PASSWORD = 'must_change_password'

REQUIRED_FLDS = [NAME, AUTH_KEY, PASSWORD]


def needs_users_cache(fn):
    """Decorate any function that uses datacollection methods."""
    return needs_cache(fn, COLLECT, DB, COLLECT, key_fld=ID)


def _check_fld(fld_nm, val):
    if not isinstance(val, str) or not val.strip():
        raise ValueError(f'User {fld_nm} must be a non-empty string.')


def _prepare(fields):
    """Copy input and replace a supplied password with its salted hash."""
    if PASSWORD_HASH in fields:
        raise ValueError('Supply password, not password_hash.')
    result = dict(fields)
    if PASSWORD in result:
        result[PASSWORD_HASH] = generate_password_hash(result.pop(PASSWORD))
    return result


def _without_password(user):
    """Return a copy without password fields, never modify the cache."""
    if user is None:
        return None
    return {key: value for key, value in user.items()
            if key not in (PASSWORD, PASSWORD_HASH)}


def is_valid(user_id):
    return fetch_by_key(user_id) is not None


@needs_users_cache
def add(user: dict):
    """Create a user with name, auth_key and password; return its new id."""
    for fld_nm in REQUIRED_FLDS:
        _check_fld(fld_nm, user.get(fld_nm))
    user = _prepare(user)
    user_id = uuid4().hex
    user[ID] = user_id
    get_cache(COLLECT).add(user)
    return user_id


@needs_users_cache
def fetch_by_key(user_id):
    """Return a user without password fields, or None when absent."""
    return _without_password(get_cache(COLLECT).fetch_by_key(user_id))


@needs_users_cache
def fetch_list():
    """Return all users without password fields."""
    return [_without_password(user)
            for user in get_cache(COLLECT).fetch_list()]


@needs_users_cache
def fetch_dict():
    """Return users keyed by id, without password fields."""
    return {key: _without_password(user)
            for key, user in get_cache(COLLECT).fetch_dict().items()}


@needs_users_cache
def update(user_id, update_dict: dict):
    """Update supplied fields. Password is required only when changing it."""
    if ID in update_dict:
        raise ValueError(f'User {ID} can not be updated.')
    for fld_nm in REQUIRED_FLDS:
        if fld_nm in update_dict:
            _check_fld(fld_nm, update_dict[fld_nm])
    if fetch_by_key(user_id) is None:
        raise ValueError(f'No user with id {user_id}')
    changes = _prepare(update_dict)
    # Once someone picks their own password, the temporary one is gone,
    # so they no longer need to change it.
    if PASSWORD_HASH in changes:
        changes[MUST_CHANGE_PASSWORD] = False
    return get_cache(COLLECT).update(user_id, changes)


@needs_users_cache
def check_password(user_id, password):
    """Check a password. Missing users or legacy hashes never authenticate."""
    if not isinstance(password, str) or not password.strip():
        return False
    user = get_cache(COLLECT).fetch_by_key(user_id)
    if user is None:
        return False
    stored_hash = user.get(PASSWORD_HASH)
    if not isinstance(stored_hash, str) or not stored_hash:
        return False
    try:
        return check_password_hash(stored_hash, password)
    except (ValueError, TypeError):
        return False


@needs_users_cache
def has_password(user_id):
    """Return True when the user exists and has a password hash."""
    user = get_cache(COLLECT).fetch_by_key(user_id)
    return bool(user and user.get(PASSWORD_HASH))


@needs_users_cache
def delete(user_id):
    if fetch_by_key(user_id) is None:
        raise ValueError(f'No user with id {user_id}')
    return get_cache(COLLECT).delete(user_id)


# --- Author logins with temporary passwords (issue #50) ---

# 9 random bytes become a 12-character password of letters, digits,
# "-" and "_", which is hard to guess but easy to copy into an email.
TEMP_PASSWORD_BYTES = 9


def make_temp_password():
    """Make a random temporary password."""
    return secrets.token_urlsafe(TEMP_PASSWORD_BYTES)


@needs_users_cache
def fetch_by_person(person_id):
    """Return the login that belongs to this person, or None."""
    found = get_cache(COLLECT).fetch_by_fld_val(PERSON_ID, person_id)
    for user in found.values():
        return _without_password(user)
    return None


@needs_users_cache
def username_taken(username):
    """True if some login already uses this username."""
    return bool(get_cache(COLLECT).fetch_by_fld_val(USERNAME, username))


def _base_username(name):
    """
    Turn a name into a simple username: "Ada Lovelace" becomes
    "ada.lovelace". Anything that isn't a plain letter or digit is
    dropped, so the username is easy to type.
    """
    words = re.findall(r'[a-z0-9]+', name.lower())
    return '.'.join(words) or 'author'


def make_username(name):
    """
    A username for this name that nobody else has: "ada.lovelace",
    or "ada.lovelace2", "ada.lovelace3"... if it is taken.
    """
    base = _base_username(name)
    username = base
    number = 2
    while username_taken(username):
        username = f'{base}{number}'
        number += 1
    return username


@needs_users_cache
def fetch_by_username(username):
    """Return the login with this username (no password fields), or None."""
    if not isinstance(username, str) or not username.strip():
        return None
    found = get_cache(COLLECT).fetch_by_fld_val(USERNAME, username.strip())
    for user in found.values():
        return _without_password(user)
    return None


def check_login(username, password):
    """
    Used by the login page: returns the user (without password fields)
    if this username and password match an account, otherwise None.
    """
    user = fetch_by_username(username)
    if user is None or not check_password(user[ID], password):
        return None
    return user


def create_author_login(person_id, name):
    """
    Give this person (an author) a login with a temporary password, if
    they don't have one yet.

    Returns a dict with the new login's id, username and temporary
    password, so it can be shown to the editor ONCE to pass on. Only a
    salted hash of the password is stored. Returns None if the person
    already had a login.
    """
    if fetch_by_person(person_id) is not None:
        return None
    temp_password = make_temp_password()
    username = make_username(name)
    user_id = add({
        NAME: name,
        USERNAME: username,
        PERSON_ID: person_id,
        # A random key, like the one every other user has.
        AUTH_KEY: secrets.token_hex(16),
        PASSWORD: temp_password,
        MUST_CHANGE_PASSWORD: True,
    })
    return {ID: user_id, NAME: name, USERNAME: username,
            'temp_password': temp_password}


TEST_SAMPLE = {
    NAME: 'Test User',
    AUTH_KEY: 'test-auth-key',
    PASSWORD: 'test-only-password',
}
