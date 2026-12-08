"""Journal manuscript workflow, stored on each project's author link."""
from threading import RLock

from backendcore.data.caching import get_cache

from projects import person_project as pp, query

STATE = 'manuscript_state'
REFEREES = 'manuscript_referees'
SUBMITTED = 'Submitted'
REVIEW = 'Referee Review'
REVISIONS = 'Author Revisions'
EDITOR_REVIEW = 'Editor Review'
COPY_EDIT = 'Copy Edit'
AUTHOR_REVIEW = 'Author Review'
FORMATTING = 'Formatting'
PUBLISHED = 'Published'
REJECTED = 'Rejected'
WITHDRAWN = 'Withdrawn'
STATES = (SUBMITTED, REVIEW, REVISIONS, EDITOR_REVIEW, COPY_EDIT,
          AUTHOR_REVIEW, FORMATTING, PUBLISHED, REJECTED, WITHDRAWN)

TRANSITIONS = {
    (SUBMITTED, 'reject'): REJECTED,
    (REVIEW, 'reject'): REJECTED,
    (REVIEW, 'accept'): COPY_EDIT,
    (REVIEW, 'accept_revisions'): REVISIONS,
    (REVISIONS, 'done'): EDITOR_REVIEW,
    (EDITOR_REVIEW, 'accept'): COPY_EDIT,
    (COPY_EDIT, 'done'): AUTHOR_REVIEW,
    (AUTHOR_REVIEW, 'done'): FORMATTING,
    (FORMATTING, 'done'): PUBLISHED,
}
_LOCK = RLock()


def _record(project_code, person_id):
    project = pp.require_volume(project_code)
    if project[query.TYPE] != query.JOURNAL_ISSUE:
        raise ValueError('Manuscript tracking is only for journal issues.')
    row_id, row = pp._author_row(project_code, person_id)
    if not row.get(pp.PIECES['submission'][1]):
        raise ValueError('Save a submission before tracking its manuscript.')
    state = row.get(STATE) or SUBMITTED
    referees = row.get(REFEREES) or []
    if state not in STATES or not isinstance(referees, list):
        raise ValueError('Invalid stored manuscript tracking data.')
    return row_id, state, referees


def fetch(project_code, person_id):
    """Return state and named referees for a received submission."""
    with _LOCK:
        _, state, referees = _record(project_code, person_id)
        return {'state': state, 'referees': [dict(ref) for ref in referees]}


@pp.needs_person_project_cache
def act(project_code, person_id, action, referee_name='', target=''):
    """Apply one diagram action, rejecting invalid state changes."""
    with _LOCK:
        row_id, state, existing = _record(project_code, person_id)
        referees = [dict(ref) for ref in existing]
        if action in ('assign_referee', 'remove_referee', 'submit_review'):
            if not isinstance(referee_name, str) or not referee_name.strip():
                raise ValueError('Enter a referee name.')
            name = referee_name.strip()
            if len(name) > 200:
                raise ValueError('Referee names must be at most 200 '
                                 'characters.')
            matching = next((ref for ref in referees
                             if ref['name'].casefold() == name.casefold()),
                            None)
            if action == 'assign_referee':
                if state not in (SUBMITTED, REVIEW):
                    raise ValueError('Referees can only be assigned before '
                                     'or during review.')
                if matching is not None:
                    raise ValueError('This referee is already assigned.')
                referees.append({'name': name, 'review_submitted': False})
                state = REVIEW
            else:
                if state != REVIEW or matching is None:
                    raise ValueError('That referee is not assigned to a '
                                     'manuscript in review.')
                if action == 'remove_referee':
                    referees.remove(matching)
                    if not referees:
                        state = SUBMITTED
                else:
                    if matching['review_submitted']:
                        raise ValueError('This referee has already submitted '
                                         'a review.')
                    matching['review_submitted'] = True
        elif action == 'withdraw':
            state = WITHDRAWN
        elif action == 'editor_move':
            if target not in STATES:
                raise ValueError('Choose a valid manuscript state.')
            state = target
        else:
            next_state = TRANSITIONS.get((state, action))
            if next_state is None:
                raise ValueError('This action is not available in the '
                                 'current state.')
            state = next_state

        if not get_cache(pp.COLLECT).update(
                row_id, {STATE: state, REFEREES: referees}):
            raise OSError('Could not update manuscript tracking.')
        return {'state': state, 'referees': referees}
