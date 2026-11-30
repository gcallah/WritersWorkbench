"""Project contributors and receipt flags, stored through BackEndCore."""
from dataclasses import dataclass
from uuid import uuid4

from backendcore.data.caching import get_cache, needs_cache

from projects import query
from projects.person_project import PIECES


COLLECT = 'ProjectContributors'
ID = 'id'
PROJECT = 'project_code'
NAME = 'name'
HAS_REFEREE = 'HasReferee'
# Set when the record was made from a person on the /web/ screens.
PERSON_ID = 'person_id'
# PIECES (imported above) now lives in person_project, where author rows
# keep the same received flags. contributors.PIECES still works until
# this module is removed (issue #34).


@dataclass
class CompletionStatus:
    """Piece completion stats for a contributor."""

    contributor_id: str
    name: str
    received: int
    total: int
    percent: int

    def to_dict(self):
        """Return as dict for API responses."""
        return {
            'contributor_id': self.contributor_id,
            'name': self.name,
            'received': self.received,
            'total': self.total,
            'percent': self.percent,
            'display': f"{self.received}/{self.total} pieces "
                       f"received ({self.percent}%)"
        }


def needs_contributors(fn):
    return needs_cache(fn, COLLECT, query.DB, COLLECT, key_fld=ID)


def _validate_contributor_name(name):
    if not isinstance(name, str) or not name.strip() or len(name) > 200:
        raise ValueError('Enter a contributor name of 1 to 200 characters.')
    return name.strip()


def _validate_person_id(person_id):
    if person_id is not None and (not isinstance(person_id, str)
                                  or not person_id):
        raise ValueError('A person id must be a non-empty string.')
    return person_id


def _validate_boolean(value, field_name):
    """Validate that value is boolean; raise ValueError if not."""
    if type(value) is not bool:
        raise ValueError(f'{field_name} must be true or false.')


def _initialize_record(project_code, name, person_id):
    record = {ID: uuid4().hex, PROJECT: project_code, NAME: name}
    record.update({flag: False for _, flag in PIECES.values()})
    record[HAS_REFEREE] = None
    record[PERSON_ID] = person_id
    return record


def _with_defaults(record):
    result = dict(record)
    result.setdefault(HAS_REFEREE, None)
    result.setdefault(PERSON_ID, None)
    return result


def _name_sort_key(record):
    """Sort key for contributor records by name (case-insensitive)."""
    return record[NAME].casefold()


def _status_sort_key(status):
    """Sort key for completion status by name (case-insensitive)."""
    return status.name.casefold()


def _require_in_project(record, project_code):
    """Verify record belongs to project; raise KeyError if not."""
    if record is None or record[PROJECT] != project_code:
        raise KeyError('Contributor not found in this project.')


def _update_cache_or_fail(contributor_id, updates, error_msg):
    """Update cache; raise OSError with message if update fails."""
    if not get_cache(COLLECT).update(contributor_id, updates):
        raise OSError(error_msg)


def _build_piece_flags(record):
    """Extract piece flags from record, defaulting missing to False."""
    return {flag: record.get(flag, False) for _, flag in PIECES.values()}


def require_volume(project_code):
    project = query.fetch_by_key(project_code)
    if project is None:
        raise KeyError('Project not found.')
    if not query.is_multi_author(project[query.TYPE]):
        raise ValueError('Contributors need a multi-author project.')
    return project


@needs_contributors
def add(project_code, name, person_id=None):
    """Register a contributor in one edited volume; return their record.

    person_id links the record to a person from the People table."""
    require_volume(project_code)
    name = _validate_contributor_name(name)
    person_id = _validate_person_id(person_id)
    record = _initialize_record(project_code, name, person_id)
    get_cache(COLLECT).add(dict(record))
    return record


@needs_contributors
def fetch_list(project_code):
    """Return only contributors belonging to this edited volume."""
    require_volume(project_code)
    records = get_cache(COLLECT).fetch_by_fld_val(PROJECT, project_code)
    return sorted((_with_defaults(record) for record in records.values()),
                  key=_name_sort_key)


@needs_contributors
def fetch(project_code, contributor_id):
    require_volume(project_code)
    record = get_cache(COLLECT).fetch_by_key(contributor_id)
    _require_in_project(record, project_code)
    return _with_defaults(record)


@needs_contributors
def set_referee(project_code, contributor_id, has_referee):
    """Save whether a paper has a referee, scoped to its project."""
    _validate_boolean(has_referee, 'Referee answer')
    fetch(project_code, contributor_id)
    _update_cache_or_fail(contributor_id, {HAS_REFEREE: has_referee},
                          'Could not update referee answer.')
    return fetch(project_code, contributor_id)


@needs_contributors
def mark_received(project_code, contributor_id, piece_type):
    """Called by storage only after the corresponding file is saved."""
    fetch(project_code, contributor_id)
    if piece_type not in PIECES:
        raise ValueError('Unknown piece type.')
    flag = PIECES[piece_type][1]
    _update_cache_or_fail(contributor_id, {flag: True},
                          'Could not update receipt status.')
    return fetch(project_code, contributor_id)


def fetch_by_person(project_code):
    """Map person id to contributor record, for people linked in this book."""
    return {record[PERSON_ID]: record for record in fetch_list(project_code)
            if record.get(PERSON_ID)}


def fetch_for_person(project_code, person_id):
    """Return the contributor record linked to this person, or None."""
    return fetch_by_person(project_code).get(person_id)


def ensure_for_person(project_code, person_id, name):
    """Return this person's contributor record, creating it the first time."""
    record = fetch_for_person(project_code, person_id)
    if record is None:
        record = add(project_code, name, person_id)
    return record


@needs_contributors
def delete(project_code, contributor_id):
    """Remove a contributor from a project.

    Returns:
        dict: The deleted contributor record.
    Raises:
        KeyError: If contributor not found in this project.
    """
    record = fetch(project_code, contributor_id)
    if not get_cache(COLLECT).delete(contributor_id):
        raise OSError('Could not delete contributor.')
    return record


@needs_contributors
def get_completion_status(project_code, contributor_id):
    """Return piece completion stats for a contributor.

    Returns:
        CompletionStatus: Dataclass with completion metrics and display.
    """
    record = fetch(project_code, contributor_id)
    piece_flags = _build_piece_flags(record)
    received = sum(1 for received_flag in piece_flags.values()
                   if received_flag)
    total = len(piece_flags)
    percent = (received * 100) // total if total > 0 else 0

    return CompletionStatus(
        contributor_id=contributor_id,
        name=record[NAME],
        received=received,
        total=total,
        percent=percent
    )


@needs_contributors
def fetch_all_completion_status(project_code):
    """Return completion stats for all contributors in a project.

    Returns:
        list: Sorted by name, each CompletionStatus object.
    """
    contributors = fetch_list(project_code)
    return sorted(
        (get_completion_status(project_code, c[ID]) for c in contributors),
        key=_status_sort_key
    )
