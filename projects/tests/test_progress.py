"""Progress follows author links and current project requirements."""
import pytest
from projects import people, query, progress, person_project as pp


@pytest.fixture(params=query.MULTI_AUTHOR_TYPES)
def volume(request):
    code = query.add({**query.TEST_SAMPLE, query.TYPE: request.param,
                      'requires_bio': True, 'requires_abstract': True})
    ids = [people.add(name, [people.AUTHOR]) for name in ('Ada', 'Zed')]
    for person_id in ids:
        pp.link(person_id, code, people.AUTHOR)
    yield code, ids
    query.delete(code)
    for person_id in ids:
        people.delete(person_id)


def test_required_receipts_and_optional_items(volume):
    code, (ada, zed) = volume
    for piece in ('bio', 'submission', 'abstract',
                  'keywords', 'referee_report'):
        pp.mark_received(code, ada, piece)
    pp.mark_received(code, zed, 'abstract')
    result = progress.summarize(code)
    assert (result['received'], result['total']) == (4, 6)
    assert result['percent'] == 66
    assert result['complete_authors'] == 1
    assert result['required'] == ['bio', 'submission', 'abstract']
    assert [row['person']['id'] for row in result['authors']] == [ada, zed]


def test_changes_and_project_isolation(volume):
    code, (ada, zed) = volume
    other = query.add({**query.TEST_SAMPLE, query.TYPE: query.COLLECTION})
    try:
        pp.link(ada, other, people.AUTHOR)
        pp.mark_received(other, ada, 'submission')
        assert progress.summarize(code)['received'] == 0
        query.update(code, {'requires_bio': False, 'requires_abstract': False})
        assert progress.summarize(code)['total'] == 2
        pp.unlink(zed, code, people.AUTHOR)
        assert progress.summarize(code)['total'] == 1
        pp.unlink(ada, code, people.AUTHOR)
        result = progress.summarize(code)
        assert result['authors'] == []
        assert result['total'] == result['percent'] == 0
    finally:
        query.delete(other)


def test_rejects_missing_and_single_author_projects():
    with pytest.raises(KeyError):
        progress.summarize('missing')
    code = query.add(dict(query.TEST_SAMPLE))
    try:
        with pytest.raises(ValueError):
            progress.summarize(code)
    finally:
        query.delete(code)
