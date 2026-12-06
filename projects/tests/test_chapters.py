"""Chapter uploads preserve originals and produce real Git history."""
from unittest.mock import patch

import pytest
from projects import chapters, materials, people, query, storage
import projects.person_project as pp


@pytest.fixture(params=query.MULTI_AUTHOR_TYPES)
def author(request, tmp_path, monkeypatch):
    monkeypatch.setenv('WRITERS_PROJECTS_DIR', str(tmp_path))
    code = query.add({**query.TEST_SAMPLE, query.TYPE: request.param})
    person = people.add('Chapter Writer', [people.AUTHOR])
    pp.link(person, code, people.AUTHOR)
    yield code, person
    people.delete(person)
    query.delete(code)


def test_originals_history_and_editor_text(author):
    code, person = author
    root = storage.project_directory(code) / 'chapters'
    for data in (b'# First\r\nText', b'# Revised\nText'):
        chapters.save_upload(code, person, data, '.md')
    history = root / 'history'
    assert chapters._git(history, 'rev-list', '--count', 'HEAD').strip() == '2'
    first = chapters._git(history, 'show', f'HEAD~1:{person}.md')
    assert first == '# First\nText'
    assert set(p.read_bytes() for p in (root / 'originals' / person).iterdir()
               ) == {b'# First\r\nText', b'# Revised\nText'}
    assert chapters._git(history, 'ls-files').strip() == person + '.md'
    assert materials.read_text(code, person, 'submission') == '# Revised\nText'
    assert pp.fetch_author_status(code, person)['Submission'] is True


@pytest.mark.parametrize(('data', 'extension'), [
    (b'bad docx', '.docx'), (b'PDF', '.pdf'), (b'', '.txt'),
    (b'\xff', '.md'), (b'\x00', '.txt'),
])
def test_invalid_upload_leaves_no_receipt(author, data, extension):
    code, person = author
    with pytest.raises(ValueError):
        chapters.save_upload(code, person, data, extension)
    assert not pp.fetch_author_status(code, person)['Submission']


def test_failed_commit_preserves_previous_version(author):
    code, person = author
    chapters.save_upload(code, person, b'First', '.txt')
    real_git = chapters._git

    def fail_commit(directory, *args):
        if args[0] == 'commit':
            raise OSError('Git failed')
        return real_git(directory, *args)

    with patch.object(chapters, '_git', side_effect=fail_commit):
        with pytest.raises(OSError):
            chapters.save_upload(code, person, b'Second', '.txt')
    history = storage.project_directory(code) / 'chapters' / 'history'
    assert (history / (person + '.md')).read_text() == 'First'
    assert not real_git(history, 'status', '--porcelain').strip()
    assert materials.read_text(code, person, 'submission') == 'First'


def test_nonmember_cannot_upload(author):
    code, _ = author
    with pytest.raises(KeyError):
        chapters.save_upload(code, '0' * 32, b'Text', '.md')


def test_journal_upload_integrates_with_manuscript_tracking(author):
    from projects import manuscript

    code, person = author
    if query.fetch_by_key(code)[query.TYPE] != query.JOURNAL_ISSUE:
        return
    chapters.save_upload(code, person, b'First manuscript', '.md')
    assert manuscript.fetch(code, person)['state'] == manuscript.SUBMITTED
    manuscript.act(code, person, 'assign_referee', referee_name='Reviewer')
    chapters.save_upload(code, person, b'Revised manuscript', '.md')
    assert manuscript.fetch(code, person)['state'] == manuscript.REVIEW
    assert manuscript.fetch(code, person)['referees'][0]['name'] == 'Reviewer'
