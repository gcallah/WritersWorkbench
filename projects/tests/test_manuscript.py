"""Journal manuscript state and referee tracking."""
import pytest
from backendcore.data.caching import get_cache

from projects import manuscript, materials, people, query
import projects.person_project as pp


@pytest.fixture
def submission():
    code = query.add({**query.TEST_SAMPLE, query.TYPE: query.JOURNAL_ISSUE})
    person = people.add('Journal Author', [people.AUTHOR])
    pp.link(person, code, people.AUTHOR)
    yield code, person
    people.delete(person)
    query.delete(code)


def test_submission_and_review_lifecycle(submission):
    with pytest.raises(ValueError, match='Save a submission'):
        manuscript.fetch(*submission)
    materials.save_text(*submission, 'submission', 'Manuscript')
    assert manuscript.fetch(*submission)['state'] == manuscript.SUBMITTED
    manuscript.act(*submission, 'assign_referee', 'First Referee')
    manuscript.act(*submission, 'assign_referee', 'Second Referee')
    manuscript.act(*submission, 'submit_review', 'First Referee')
    manuscript.act(*submission, 'remove_referee', 'Second Referee')
    get_cache(pp.COLLECT).clear_cache()
    tracking = manuscript.fetch(*submission)
    assert tracking == {'state': manuscript.REVIEW,
                        'referees': [{'name': 'First Referee',
                                      'review_submitted': True}]}
    for action, expected in [
        ('accept_revisions', manuscript.REVISIONS),
        ('done', manuscript.EDITOR_REVIEW),
        ('accept', manuscript.COPY_EDIT),
        ('done', manuscript.AUTHOR_REVIEW),
        ('done', manuscript.FORMATTING),
        ('done', manuscript.PUBLISHED),
        ('withdraw', manuscript.WITHDRAWN),
    ]:
        assert manuscript.act(*submission, action)['state'] == expected


def test_invalid_actions_and_last_referee_removal(submission):
    materials.save_text(*submission, 'submission', 'Manuscript')
    with pytest.raises(ValueError):
        manuscript.act(*submission, 'accept')
    manuscript.act(*submission, 'assign_referee', 'Reviewer')
    with pytest.raises(ValueError):
        manuscript.act(*submission, 'assign_referee', 'reviewer')
    assert manuscript.act(*submission, 'remove_referee', 'Reviewer')[
        'state'] == manuscript.SUBMITTED
    with pytest.raises(ValueError):
        manuscript.act(*submission, 'submit_review', 'Reviewer')
    with pytest.raises(ValueError):
        manuscript.act(*submission, 'editor_move', target='unknown')
    result = manuscript.act(*submission, 'editor_move',
                            target=manuscript.REJECTED)
    assert result['state'] == manuscript.REJECTED


def test_tracking_is_per_project_and_survives_resaving(submission):
    code, person = submission
    other = query.add({**query.TEST_SAMPLE, query.TYPE: query.JOURNAL_ISSUE})
    try:
        pp.link(person, other, people.AUTHOR)
        materials.save_text(code, person, 'submission', 'First issue')
        materials.save_text(other, person, 'submission', 'Second issue')
        manuscript.act(code, person, 'reject')
        materials.save_text(code, person, 'submission', 'Updated text')
        assert manuscript.fetch(code, person)['state'] == manuscript.REJECTED
        assert manuscript.fetch(other, person)['state'] == manuscript.SUBMITTED
    finally:
        query.delete(other)


@pytest.mark.parametrize('action,expected', [
    ('accept', manuscript.COPY_EDIT),
    ('reject', manuscript.REJECTED),
])
def test_review_decisions(submission, action, expected):
    materials.save_text(*submission, 'submission', 'Manuscript')
    manuscript.act(*submission, 'assign_referee', 'Reviewer')
    assert manuscript.act(*submission, action)['state'] == expected


def test_tracking_rejects_non_journal_and_non_author(submission):
    code, person = submission
    materials.save_text(code, person, 'submission', 'Manuscript')
    with pytest.raises(KeyError):
        manuscript.fetch(code, 'missing')
    other = query.add({**query.TEST_SAMPLE, query.TYPE: query.COLLECTION})
    try:
        pp.link(person, other, people.AUTHOR)
        materials.save_text(other, person, 'submission', 'Chapter')
        with pytest.raises(ValueError, match='journal issues'):
            manuscript.fetch(other, person)
    finally:
        query.delete(other)
