"""Tests for the projects web interface (issue #4)."""
from base64 import b64encode
from io import BytesIO
import zipfile
from uuid import uuid4
from unittest.mock import Mock

import pytest

from projects import materials, toc
import projects.person_project as pp
import projects.people as people
import projects.query as pqry
from server.endpoints import app

USERNAME = 'editor'
PASSWORD = 'test-password'


@pytest.mark.parametrize('prompt', [False, True])
def test_command_line_startup(monkeypatch, tmp_path, prompt):
    from server import __main__ as cli

    for name in ('DATABASE', 'OUR_NAME', 'WRITERS_EDITOR_USERNAME',
                 'WRITERS_EDITOR_PASSWORD', 'PORT'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv('SQLITE_LOC', str(tmp_path / 'database'))
    if not prompt:
        monkeypatch.setenv('WRITERS_EDITOR_PASSWORD', PASSWORD)
    password_prompt = Mock(return_value=PASSWORD)
    run = Mock()
    monkeypatch.setattr(cli, 'getpass', password_prompt)
    monkeypatch.setattr(app, 'run', run)
    monkeypatch.setitem(app.config, 'EDITOR_USERNAME', USERNAME)
    monkeypatch.setitem(app.config, 'EDITOR_PASSWORD', PASSWORD)

    cli.main(['--host', '127.0.0.1', '--port', '8123'] if prompt else [])

    run.assert_called_once_with(host='127.0.0.1',
                                port=8123 if prompt else 8002)
    assert cli.os.environ['DATABASE'] == 'sqlite'
    assert (tmp_path / 'database').is_dir()
    assert app.config['EDITOR_PASSWORD'] == PASSWORD
    assert app.config['EDITOR_USERNAME'] == USERNAME
    if prompt:
        password_prompt.assert_called_once()
    else:
        password_prompt.assert_not_called()


def test_command_line_rejects_empty_password(monkeypatch):
    from server import __main__ as cli

    monkeypatch.delenv('WRITERS_EDITOR_PASSWORD', raising=False)
    monkeypatch.setattr(cli, 'getpass', Mock(return_value='  '))
    with pytest.raises(SystemExit) as error:
        cli.main([])
    assert error.value.code == 2


@pytest.mark.parametrize('port', ['0', '65536', 'not-a-port'])
def test_command_line_rejects_invalid_port(port):
    from server import __main__ as cli

    with pytest.raises(SystemExit) as error:
        cli.main(['--port', port])
    assert error.value.code == 2


def _basic_auth(username=USERNAME, password=PASSWORD):
    """The header the contributor editor's API (still Basic Auth) needs."""
    token = b64encode(f'{username}:{password}'.encode()).decode()
    return f'Basic {token}'


@pytest.fixture
def anon():
    """A fake browser that hasn't logged in."""
    app.config.update(TESTING=True, EDITOR_USERNAME=USERNAME,
                      EDITOR_PASSWORD=PASSWORD)
    return app.test_client()


@pytest.fixture
def client(anon):
    """A separate fake browser that has logged in through the login page."""
    test_client = app.test_client()
    test_client.environ_base['HTTP_AUTHORIZATION'] = _basic_auth()
    response = test_client.post('/web/login', data={'username': USERNAME,
                                                    'password': PASSWORD})
    assert response.status_code == 302
    return test_client


def _codes_named(name):
    """Find the codes of every project with this name."""
    return [proj[pqry.CODE] for proj in pqry.fetch_list()
            if proj[pqry.NAME] == name]


def test_home_needs_login(anon):
    response = anon.get('/web/projects')
    assert response.status_code == 302
    assert response.headers['Location'].startswith('/web/login?next=')


def test_login_page_loads(anon):
    response = anon.get('/web/login')
    assert response.status_code == 200
    assert b'name="password"' in response.data
    assert b'Forgot password?' in response.data
    assert b'Register' in response.data
    assert b'Log out' not in response.data


def test_wrong_password_rejected(anon):
    response = anon.post('/web/login', data={'username': USERNAME,
                                             'password': 'nope'})
    assert response.status_code == 401
    assert b'Wrong username or password' in response.data
    assert anon.get('/web/').status_code == 302


def test_login_goes_back_to_requested_page(anon):
    login_url = anon.get('/web/projects').headers['Location']
    response = anon.post(login_url, data={'username': USERNAME,
                                          'password': PASSWORD})
    assert response.headers['Location'].startswith('/web/projects')


@pytest.mark.parametrize('target', ['https://evil.example/',
                                    '//evil.example/web/', '/api/'])
def test_login_ignores_other_sites(anon, target):
    response = anon.post('/web/login', query_string={'next': target},
                         data={'username': USERNAME, 'password': PASSWORD})
    assert response.headers['Location'] == '/web/'


def test_logout(client):
    assert b'Log out' in client.get('/web/').data
    response = client.post('/web/logout', follow_redirects=True)
    assert b'logged out' in response.data
    assert client.get('/web/').status_code == 302


def test_cross_site_login_rejected(anon):
    response = anon.post('/web/login',
                         headers={'Sec-Fetch-Site': 'cross-site'},
                         data={'username': USERNAME, 'password': PASSWORD})
    assert response.status_code == 403


def test_locked_when_no_password_configured(client):
    app.config['EDITOR_PASSWORD'] = None
    response = client.get('/web/')
    assert response.status_code == 503


def test_home_page_loads(client):
    response = client.get('/web/')
    assert response.status_code == 200
    assert b'Projects' in response.data
    assert response.headers['Cache-Control'] == 'no-store'


def test_create_list_edit_delete(client):
    name = 'Web Test Volume'
    # Create.
    response = client.post('/web/projects',
                           data={'name': name, 'type': pqry.COLLECTION},
                           follow_redirects=True)
    assert response.status_code == 200
    assert name.encode() in response.data
    codes = _codes_named(name)
    assert len(codes) == 1
    code = codes[0]
    assert pqry.fetch_by_key(code)[pqry.USER] == USERNAME

    # Edit page shows the current name.
    response = client.get(f'/web/projects/{code}/edit')
    assert name.encode() in response.data

    assert b'name="type"' not in response.data
    assert b'Edited volume (multi-author)' in response.data

    # A crafted request must not change the type, name, or author list.
    response = client.post(f'/web/projects/{code}/edit', follow_redirects=True,
                           data={'name': 'Unexpected rename',
                                 'type': pqry.ESSAY, 'authors': 'Someone'})
    assert b'type cannot change' in response.data
    assert pqry.fetch_by_key(code)[pqry.NAME] == name
    assert not pp.fetch_authors(code)

    new_name = 'Renamed Volume'
    client.post(f'/web/projects/{code}/edit',
                data={'name': new_name})
    project = pqry.fetch_by_key(code)
    assert project[pqry.NAME] == new_name
    assert project[pqry.TYPE] == pqry.COLLECTION

    # Delete.
    client.post(f'/web/projects/{code}/delete')
    assert pqry.fetch_by_key(code) is None


def test_blank_name_shows_error(client):
    response = client.post('/web/projects',
                           data={'name': '   ', 'type': pqry.ESSAY},
                           follow_redirects=True)
    assert b'non-empty' in response.data


def test_bad_type_shows_error(client):
    response = client.post('/web/projects',
                           data={'name': 'Bad Type', 'type': 'novel'},
                           follow_redirects=True)
    assert b'Invalid project type' in response.data
    assert _codes_named('Bad Type') == []


def test_missing_project_redirects(client):
    response = client.get('/web/projects/doesnotexist/edit',
                          follow_redirects=True)
    assert b'no longer exists' in response.data


def test_cross_site_post_blocked(client):
    headers = {}
    headers['Origin'] = 'https://evil.example'
    response = client.post('/web/projects', headers=headers,
                           data={'name': 'Sneaky', 'type': pqry.ESSAY})
    assert response.status_code == 403
    assert _codes_named('Sneaky') == []


def test_same_origin_label_allowed_behind_proxy(client):
    # In Codespaces the browser's address differs from the server's,
    # but the browser still labels the form as same-origin.
    headers = {}
    headers['Origin'] = 'https://studious-robot-8002.app.github.dev'
    headers['Sec-Fetch-Site'] = 'same-origin'
    response = client.post('/web/projects', headers=headers,
                           data={'name': 'Proxy Book', 'type': pqry.ESSAY})
    assert response.status_code == 302
    codes = _codes_named('Proxy Book')
    assert len(codes) == 1
    pqry.delete(codes[0])


def test_cross_site_label_blocked(client):
    headers = {}
    headers['Sec-Fetch-Site'] = 'cross-site'
    response = client.post('/web/projects', headers=headers,
                           data={'name': 'Sneaky Two', 'type': pqry.ESSAY})
    assert response.status_code == 403
    assert _codes_named('Sneaky Two') == []


def test_create_journal_issue(client):
    response = client.post('/web/projects',
                           data={'name': 'Spring Issue',
                                 'type': pqry.JOURNAL_ISSUE},
                           follow_redirects=True)
    assert b'Journal Issue' in response.data
    codes = _codes_named('Spring Issue')
    assert len(codes) == 1
    assert pqry.fetch_by_key(codes[0])[pqry.TYPE] == pqry.JOURNAL_ISSUE
    pqry.delete(codes[0])

    
def _delete_authors(names):
    for name in names:
        for author_id in people.fetch_by_name(name):
            people.delete(author_id)


@pytest.fixture
def project_code():
    code = pqry.add(dict(pqry.TEST_SAMPLE))
    yield code
    if pqry.is_valid(code):
        pqry.delete(code)


def _edit_form(code, author_text):
    project = pqry.fetch_by_key(code)
    return {'name': project[pqry.NAME], 'type': project[pqry.TYPE],
            'authors': author_text}


def test_edit_saves_author_list(client, project_code):
    zed, ada = f'Zed {uuid4().hex[:8]}', f'Ada {uuid4().hex[:8]}'
    try:
        # Blank lines and extra spaces are ignored.
        client.post(f'/web/projects/{project_code}/edit',
                    data=_edit_form(project_code, f'  {zed}\n\n{ada}\n'))
        found = [author[people.NAME]
                 for author in pp.fetch_authors(project_code)]
        assert found == [ada, zed]

        # The edit page shows the saved authors, one per line.
        response = client.get(f'/web/projects/{project_code}/edit')
        assert f'{ada}\n{zed}'.encode() in response.data
    finally:
        _delete_authors([zed, ada])


def test_edit_replaces_author_list(client, project_code):
    keep, drop = f'Keep {uuid4().hex[:8]}', f'Drop {uuid4().hex[:8]}'
    try:
        pp.set_authors(project_code, [keep, drop])
        client.post(f'/web/projects/{project_code}/edit',
                    data=_edit_form(project_code, keep))
        found = [author[people.NAME]
                 for author in pp.fetch_authors(project_code)]
        assert found == [keep]
    finally:
        _delete_authors([keep, drop])


def test_edit_bad_author_saves_nothing(client, project_code):
    old_name = pqry.fetch_by_key(project_code)[pqry.NAME]
    data = _edit_form(project_code, 'x' * (people.MAX_NAME_LEN + 1))
    data['name'] = 'Should Not Save'
    response = client.post(f'/web/projects/{project_code}/edit', data=data,
                           follow_redirects=True)
    assert b'Person name must be' in response.data
    assert pqry.fetch_by_key(project_code)[pqry.NAME] == old_name
    assert pp.fetch_authors(project_code) == []


def test_create_goes_to_authors(client):
    name = f'Next Step {uuid4().hex[:8]}'
    response = client.post('/web/projects',
                           data={'name': name, 'type': pqry.ESSAY})
    code = _codes_named(name)[0]
    try:
        # After creating, the next step is adding authors.
        assert response.headers['Location'].endswith(
            f'/web/projects/{code}/edit#authors')
    finally:
        pqry.delete(code)


def test_list_shows_authors(client, project_code):
    name = f'Shown {uuid4().hex[:8]}'
    response = client.get('/web/projects')
    assert b'No authors yet.' in response.data
    try:
        pp.set_authors(project_code, [name])
        response = client.get('/web/projects')
        assert f'<li>{name}</li>'.encode() in response.data
    finally:
        _delete_authors([name])




def _new_project(name, proj_type):
    """Create a project directly and give back its code."""
    return pqry.add({pqry.NAME: name, pqry.TYPE: proj_type,
                     pqry.USER: USERNAME})


@pytest.mark.parametrize('proj_type', [pqry.COLLECTION, pqry.JOURNAL_ISSUE])
def test_contributors_page_for_multi_author_projects(client, proj_type):
    code = _new_project('Contributor Book', proj_type)
    try:
        # The projects list links to the project's Contributors page.
        listing = client.get('/web/projects')
        url = f'/web/projects/{code}/contributors'
        assert url.encode() in listing.data
        page = client.get(url)
        assert page.status_code == 200
        assert b'Contributor Book' in page.data
        assert f'data-project="{code}"'.encode() in page.data
    finally:
        pqry.delete(code)


def test_no_contributors_page_for_solo_book(client):
    code = _new_project('Just Me', pqry.SOLO_BOOK)
    try:
        url = f'/web/projects/{code}/contributors'
        listing = client.get('/web/projects')
        assert url.encode() not in listing.data
        page = client.get(url,
                          follow_redirects=True)
        assert b'Only edited volumes and journal issues' in page.data
    finally:
        pqry.delete(code)


def test_contributors_page_missing_project(client):
    page = client.get('/web/projects/doesnotexist/contributors',
                      follow_redirects=True)
    assert b'no longer exists' in page.data
@pytest.mark.parametrize('proj_type', pqry.MULTI_AUTHOR_TYPES)
def test_create_volume_with_selected_components(client, proj_type):
    from projects.storage import project_directory
    headers = {}
    form = client.get('/web/projects', headers=headers)
    for field in pqry.REQUIREMENT_FIELDS:
        assert f'name="{field}"'.encode() in form.data
    name = 'Volume with abstracts and keywords'
    client.post('/web/projects', headers=headers, data={
        'name': name, 'type': proj_type,
        'requires_abstract': 'on', 'requires_keywords': 'on'})
    code, = _codes_named(name)
    try:
        project = pqry.fetch_by_key(code)
        assert project['requires_abstract'] and project['requires_keywords']
        assert not project['requires_bio']
        folders = {p.name for p in project_directory(code).iterdir()}
        assert folders == {'chapters', 'drafts', 'Proposal',
                           'abstracts', 'keywords'}
    finally:
        pqry.delete(code)


# --- Screens for filling in the table of contents and authors' pieces

@pytest.fixture(params=pqry.MULTI_AUTHOR_TYPES)
def volume(request):
    """A multi-author project with two authors, cleaned up afterwards."""
    code = pqry.add({**pqry.TEST_SAMPLE, pqry.TYPE: request.param})
    names = [f'Fill {uuid4().hex[:8]}', f'Other {uuid4().hex[:8]}']
    pp.set_authors(code, names)
    ids = {author[people.NAME]: author[people.ID]
           for author in pp.fetch_authors(code)}
    yield code, names, ids
    _delete_authors(names)
    if pqry.is_valid(code):
        pqry.delete(code)


def _materials_url(code):
    return f'/web/projects/{code}/materials'


def _toc_url(code):
    return f'/web/projects/{code}/toc'


def _piece_url(code, person_id, piece):
    return f'/web/projects/{code}/authors/{person_id}/{piece}'


def test_journal_manuscript_tracking(client, anon):
    code = pqry.add({**pqry.TEST_SAMPLE, pqry.TYPE: pqry.JOURNAL_ISSUE})
    person = people.add('Journal Writer', [people.AUTHOR])
    pp.link(person, code, people.AUTHOR)
    page = f'/web/projects/{code}/manuscripts'
    action = f'/web/projects/{code}/authors/{person}/manuscript'
    headers = {}
    try:
        assert anon.get(page).status_code == 302
        assert b'Save a submission' in client.get(page, headers=headers).data
        materials.save_text(code, person, 'submission', 'A submission')
        assert b'Submitted' in client.get(page, headers=headers).data
        response = client.post(action, headers=headers, data={
            'action': 'assign_referee', 'referee': 'A Referee'},
            follow_redirects=True)
        assert b'Referee Review' in response.data
        assert b'A Referee' in response.data
        response = client.post(action, headers=headers, data={
            'action': 'done'}, follow_redirects=True)
        assert b'not available' in response.data
        assert b'Referee Review' in response.data
    finally:
        people.delete(person)
        pqry.delete(code)


def test_materials_page_lists_authors_as_pending(client, volume):
    code, names, _ = volume
    response = client.get(_materials_url(code))
    assert response.status_code == 200
    for name in names:
        assert name.encode() in response.data
    assert b'Biography' in response.data
    assert b'Pending' in response.data
    assert b'Received' not in response.data


def _toc_upload(content, name='toc.md'):
    return {'file': (BytesIO(content), name)}


def test_toc_is_shared_with_the_contributor_editor(client, volume):
    code, _, _ = volume
    response = client.post(_toc_url(code),
                           data=_toc_upload(b'# Contents\r\n\r\n1. Intro'),
                           content_type='multipart/form-data',
                           follow_redirects=True)
    assert response.status_code == 200
    assert b'Saved the table of contents' in response.data
    expected = '# Contents\n\n1. Intro'
    assert toc.read(code) == expected
    # It is a markdown file in the project folder, not a project field.
    assert 'toc' not in pqry.fetch_by_key(code)
    editor_view = client.get(f'/api/editor/projects/{code}/toc')
    assert editor_view.json == {'text': expected}
    page = client.get(_materials_url(code))
    assert b'1. Intro' in page.data


def _word_file(*paragraphs):
    """The bytes of a tiny but real .docx file with these paragraphs."""
    body = ''.join(f'<w:p><w:r><w:t>{text}</w:t></w:r></w:p>'
                   for text in paragraphs)
    ns = 'http://schemas.openxmlformats.org/'
    parts = {
        '[Content_Types].xml':
            '<Types xmlns="' + ns + 'package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.'
            'openxmlformats-package.relationships+xml"/>'
            '<Override PartName="/word/document.xml" ContentType="'
            'application/vnd.openxmlformats-officedocument.'
            'wordprocessingml.document.main+xml"/></Types>',
        '_rels/.rels':
            '<Relationships xmlns="' + ns + 'package/2006/relationships">'
            '<Relationship Id="rId1" Type="' + ns + 'officeDocument/2006/'
            'relationships/officeDocument" Target="word/document.xml"/>'
            '</Relationships>',
        'word/document.xml':
            '<w:document xmlns:w="' + ns + 'wordprocessingml/2006/main">'
            '<w:body>' + body + '</w:body></w:document>',
    }
    data = BytesIO()
    with zipfile.ZipFile(data, 'w') as archive:
        for name, content in parts.items():
            archive.writestr(name, content)
    return data.getvalue()


def test_toc_word_file_is_converted_to_markdown(client, volume):
    code, _, _ = volume
    word = _word_file('Introduction', 'Chapter one')
    response = client.post(_toc_url(code),
                           data=_toc_upload(word, 'Contents.DOCX'),
                           content_type='multipart/form-data',
                           follow_redirects=True)
    assert b'Saved the table of contents' in response.data
    saved = toc.read(code)
    assert 'Introduction' in saved and 'Chapter one' in saved
    # What is stored is a markdown text file, not the Word file.
    assert not saved.startswith('PK')
    editor_view = client.get(f'/api/editor/projects/{code}/toc')
    assert editor_view.json == {'text': saved}
    # The contributor editor's endpoint takes Word files too.
    response = client.post(f'/api/editor/projects/{code}/toc',
                           data=_toc_upload(_word_file('Second'), 'b.docx'),
                           content_type='multipart/form-data')
    assert response.status_code == 200
    assert 'Second' in toc.read(code)


def test_toc_bad_word_files_are_rejected(client, volume):
    code, _, _ = volume
    client.post(_toc_url(code),
                data=_toc_upload(b'Keep'), content_type='multipart/form-data')
    url = f'/api/editor/projects/{code}/toc'
    bad = [b'this is not a zip file', _word_file(''), b'']
    for content in bad:
        response = client.post(url,
                               data=_toc_upload(content, 'bad.docx'),
                               content_type='multipart/form-data')
        assert response.status_code == 400
        assert toc.read(code) == 'Keep'
    # The old binary .doc format is not accepted.
    response = client.post(url,
                           data=_toc_upload(_word_file('x'), 'old.doc'),
                           content_type='multipart/form-data')
    assert response.status_code == 400
    assert toc.read(code) == 'Keep'


def test_toc_bad_uploads_are_rejected(client, volume):
    code, _, _ = volume
    client.post(_toc_url(code),
                data=_toc_upload(b'Keep'), content_type='multipart/form-data')
    bad = [(b'a' * 100_001, 'big.md', b'at most 100,000 characters'),
           (b'text', 'notes.txt', b'Choose a .md, .markdown or .docx'),
           (b'', 'empty.md', b'not empty'),
           (b'\xff\xfe\x00bad', 'bad.md', b'UTF-8')]
    for content, name, message in bad:
        response = client.post(_toc_url(code),
                               data=_toc_upload(content, name),
                               content_type='multipart/form-data',
                               follow_redirects=True)
        assert message in response.data
        assert toc.read(code) == 'Keep'
    # No file at all, and a plain form field instead of a file.
    for data in ({}, {'toc': 'typed text'}):
        response = client.post(_toc_url(code),
                               data=data, follow_redirects=True)
        assert b'Choose a markdown' in response.data
        assert toc.read(code) == 'Keep'


def test_editor_toc_upload_never_returns_500(client, volume):
    code, _, _ = volume
    url = f'/api/editor/projects/{code}/toc'
    headers = {}
    # JSON bodies, including a non-string "text", are refused cleanly.
    for body in ({'text': 5}, {'text': ['a']}, {'text': None}):
        response = client.post(url, headers=headers, json=body)
        assert response.status_code == 415
    response = client.post(url, headers=headers,
                           data=_toc_upload(b'# Editor upload'),
                           content_type='multipart/form-data')
    assert response.status_code == 200
    assert toc.read(code) == '# Editor upload'
    response = client.post(url, headers=headers,
                           data=_toc_upload(b'x', 'x.exe'),
                           content_type='multipart/form-data')
    assert response.status_code == 400


def test_fill_in_and_edit_a_piece(client, volume):
    code, names, ids = volume
    person = ids[names[0]]
    url = _piece_url(code, person, 'bio')
    assert client.get(url).status_code == 200
    # Only saving marks the piece received, not just looking.
    assert pp.fetch_author_status(code, person)['Bio'] is False

    response = client.post(url,
                           data={'text': 'Ada writes.\r\nSecond line.'},
                           follow_redirects=True)
    assert b'Saved biography' in response.data
    assert pp.fetch_author_status(code, person)['Bio'] is True
    assert (materials.read_text(code, person, 'bio')
            == 'Ada writes.\nSecond line.')
    assert b'Ada writes.' in client.get(url).data

    # Saving again replaces the text.
    client.post(url, data={'text': 'New bio'})
    assert materials.read_text(code, person, 'bio') == 'New bio'
    overview = client.get(_materials_url(code))
    assert b'Received' in overview.data


def test_authors_have_separate_materials(client, volume):
    code, names, ids = volume
    texts = ['First address', 'Second address']
    for name, text in zip(names, texts):
        client.post(_piece_url(code, ids[name], 'address'),
                    data={'text': text})
    for name, text in zip(names, texts):
        assert materials.read_text(code, ids[name], 'address') == text


def test_blank_text_is_rejected(client, volume):
    code, names, ids = volume
    person = ids[names[0]]
    response = client.post(_piece_url(code, person, 'bio'),
                           data={'text': '   '})
    assert response.status_code == 400
    assert b'Enter some text' in response.data
    assert pp.fetch_author_status(code, person)['Bio'] is False


def test_storage_failure_keeps_what_was_typed(client, volume, monkeypatch):
    code, names, ids = volume

    def fail(*args):
        raise OSError('Disk full')

    monkeypatch.setattr(materials, '_write', fail)
    response = client.post(_piece_url(code, ids[names[0]], 'bio'),
                           data={'text': 'Typed bio'})
    assert response.status_code == 500
    assert b'Could not save' in response.data
    assert b'Typed bio' in response.data


def test_unknown_piece_and_non_author(client, volume):
    code, names, ids = volume
    response = client.get(_piece_url(code, ids[names[0]], 'nonsense'))
    assert response.status_code == 404
    response = client.get(_piece_url(code, 'f' * 32, 'bio'),
                          follow_redirects=True)
    assert b'not an author' in response.data


def test_materials_only_for_edited_volumes(client, project_code):
    response = client.get(_materials_url(project_code), follow_redirects=True)
    assert b'only for edited volumes' in response.data


def test_materials_for_missing_project(client):
    response = client.get(_materials_url('doesnotexist'),
                          follow_redirects=True)
    assert b'no longer exists' in response.data


def test_materials_need_login_and_same_site_posts(client, anon, volume):
    code, names, ids = volume
    assert anon.get(_materials_url(code)).status_code == 302
    headers = {}
    headers['Sec-Fetch-Site'] = 'cross-site'
    response = client.post(_toc_url(code), headers=headers,
                           data=_toc_upload(b'Sneaky'),
                           content_type='multipart/form-data')
    assert response.status_code == 403
    assert toc.read(code) == ''
    response = client.post(_piece_url(code, ids[names[0]], 'bio'),
                           headers=headers, data={'text': 'Sneaky'})
    assert response.status_code == 403
    assert pp.fetch_author_status(code, ids[names[0]])['Bio'] is False


def test_list_links_to_materials_for_volumes_only(client, volume,
                                                  project_code):
    code, _, _ = volume
    response = client.get('/web/projects')
    assert _materials_url(code).encode() in response.data
    assert _materials_url(project_code).encode() not in response.data


def test_edit_links_to_materials_for_multi_author_projects(client, volume):
    code, _, _ = volume
    response = client.get(f'/web/projects/{code}/edit')
    assert _materials_url(code).encode() in response.data


def test_fixed_type_note_is_a_pop_up(client, project_code):
    # The note is in a tooltip on the project type, not a line of its own.
    response = client.get(f'/web/projects/{project_code}/edit')
    assert response.status_code == 200
    page = response.data.decode()
    assert 'role="tooltip">The type is fixed.' in page
    assert 'aria-describedby="type-tip"' in page
    assert 'class="hint">The type is fixed.' not in page


def test_progress_filters_and_links(client, volume):
    code, names, ids = volume
    url = f'/web/projects/{code}/progress'
    pqry.update(code, {'requires_bio': True})
    for piece in ('bio', 'submission'):
        pp.mark_received(code, ids[names[0]], piece)
    response = client.get(url)
    assert response.status_code == 200
    assert b'2 of 4 required items received' in response.data
    assert b'1 of 2 authors' in response.data
    assert _piece_url(code, ids[names[1]], 'submission').encode() in response.data
    assert _piece_url(code, ids[names[1]], 'abstract').encode() not in response.data
    filtered = client.get(url + '?missing=1')
    assert names[0].encode() not in filtered.data
    assert names[1].encode() in filtered.data
    assert b'2 of 4 required items received' in filtered.data
    for piece in ('bio', 'submission'):
        pp.mark_received(code, ids[names[1]], piece)
    assert b'No missing required items' in client.get(
        url + '?missing=1').data
    for page in ('/web/projects', f'/web/projects/{code}/edit',
                 _materials_url(code)):
        assert url.encode() in client.get(page).data


def test_progress_access_and_empty_state(client, anon, volume,
                                         project_code):
    code, _, _ = volume
    url = f'/web/projects/{code}/progress'
    assert anon.get(url).status_code == 302
    assert client.get('/web/projects/missing/progress').status_code == 302
    assert client.get(f'/web/projects/{project_code}/progress').status_code == 302
    pp.set_authors(code, [])
    response = client.get(url)
    assert b'No authors yet' in response.data
    assert b'0 of 0 required items received' in response.data


# --- Author logins with temporary passwords (issue #50) ---

def _delete_logins(names):
    """Remove the logins made for these authors, plus the authors."""
    import users.query as uqry
    for name in names:
        for person_id in people.fetch_by_name(name):
            login = uqry.fetch_by_person(person_id)
            if login is not None:
                uqry.delete(login[uqry.ID])
    _delete_authors(names)


def test_saving_authors_shows_new_logins_once(client, project_code):
    import users.query as uqry
    ada, sam = f'Ada {uuid4().hex[:8]}', f'Sam {uuid4().hex[:8]}'
    try:
        response = client.post(f'/web/projects/{project_code}/edit',
                               data=_edit_form(project_code,
                                               f'{ada}\n{sam}'))
        # The page lists both new logins with working temp passwords.
        assert response.status_code == 200
        assert b'New author logins' in response.data
        for name in (ada, sam):
            assert name.encode() in response.data
            person_id = next(iter(people.fetch_by_name(name)))
            login = uqry.fetch_by_person(person_id)
            assert login[uqry.MUST_CHANGE_PASSWORD] is True
            assert login[uqry.USERNAME].encode() in response.data

        # Saving again makes no new logins, so nothing is shown again.
        response = client.post(f'/web/projects/{project_code}/edit',
                               data=_edit_form(project_code,
                                               f'{ada}\n{sam}'))
        assert response.status_code == 302
    finally:
        _delete_logins([ada, sam])


def test_author_on_two_projects_gets_one_login(client, project_code):
    import users.query as uqry
    name = f'Both {uuid4().hex[:8]}'
    other = pqry.add(dict(pqry.TEST_SAMPLE))
    try:
        first = pp.set_authors(project_code, [name]) and \
            pp.create_author_logins(project_code)
        second = pp.set_authors(other, [name]) and \
            pp.create_author_logins(other)
        assert len(first) == 1
        assert second == []
        person_id = next(iter(people.fetch_by_name(name)))
        assert uqry.fetch_by_person(person_id) is not None
    finally:
        _delete_logins([name])
        pqry.delete(other)


def test_authors_api_returns_new_logins(client, project_code):
    from backendcore.common.constants import AUTH_KEY
    from server.apis.project_authors import PROJ_AUTHORS_W_NS
    name = f'Api {uuid4().hex[:8]}'
    url = f'{PROJ_AUTHORS_W_NS}/{project_code}'
    params = {pqry.USER: pqry.TEST_USER}
    headers = {AUTH_KEY: 'test-key'}
    try:
        response = client.put(url, json={'authors': [name]},
                              headers=headers, query_string=params)
        assert response.status_code == 200
        new_logins = response.json['new_logins']
        assert [login['name'] for login in new_logins] == [name]
        assert new_logins[0]['temp_password']
        # The same authors again: no new logins this time.
        response = client.put(url, json={'authors': [name]},
                              headers=headers, query_string=params)
        assert response.json['new_logins'] == []
    finally:
        _delete_logins([name])


def test_web_login_also_opens_editor_api(anon):
    """The contributor page's scripts work without the Basic Auth popup."""
    assert anon.get('/api/contributors').status_code == 401
    anon.post('/web/login', data={'username': USERNAME, 'password': PASSWORD})
    assert anon.get('/api/contributors').status_code == 200


def test_chapter_upload_and_history(client, anon, volume):
    from projects import chapters, materials, storage

    code, names, ids = volume
    person = ids[names[0]]
    url = f'/web/projects/{code}/authors/{person}/submission/upload'
    # Exercise Eric's session login without the legacy Basic Auth header.
    client.environ_base.pop('HTTP_AUTHORIZATION', None)
    assert anon.post(url).status_code == 302
    response = client.post(
        url,
        data={'file': (BytesIO(_word_file('My chapter')), '../chapter.docx')},
        follow_redirects=True)
    assert response.status_code == 200
    assert b'Original preserved and Markdown versioned' in response.data
    assert 'My chapter' in materials.read_text(code, person, 'submission')
    history = storage.project_directory(code) / 'chapters' / 'history'
    assert 'My chapter' in chapters._git(history, 'show', f'HEAD:{person}.md')
    # The existing contributor editor uses the same upload workflow.
    response = client.post(
        f'/api/contributors/{person}/pieces/submission/document?project={code}',
        data={'file': (BytesIO(b'# Revised chapter'), 'chapter.md')})
    assert response.status_code == 200
    assert chapters._git(history, 'rev-list', '--count', 'HEAD').strip() == '2'
    assert materials.read_text(code, person, 'submission') == '# Revised chapter'


# --- Authors logging in with their own accounts ---

NEW_PASSWORD = 'my-own-password-1'


@pytest.fixture
def author_logins(anon):
    """
    An edited volume with two authors who each have a login. Gives back
    (code, [(name, person_id, login), ...]); each login dict has the
    username and temporary password.
    """
    import users.query as uqry
    code = pqry.add({**pqry.TEST_SAMPLE, pqry.TYPE: pqry.COLLECTION})
    names = [f'Writer {uuid4().hex[:8]}', f'Other {uuid4().hex[:8]}']
    pp.set_authors(code, names)
    logins = {login[uqry.NAME]: login
              for login in pp.create_author_logins(code)}
    authors = [(name, next(iter(people.fetch_by_name(name))), logins[name])
               for name in names]
    yield code, authors
    _delete_logins(names)
    if pqry.is_valid(code):
        pqry.delete(code)


def _log_in(username, password):
    """A fresh fake browser that logs in. Gives back (browser, response)."""
    browser = app.test_client()
    response = browser.post('/web/login', data={'username': username,
                                                'password': password})
    return browser, response


def _author_browser(login):
    """A browser logged in as this author, past the password change."""
    browser, _ = _log_in(login['username'], login['temp_password'])
    response = browser.post('/web/change-password', data={
        'current_password': login['temp_password'],
        'new_password': NEW_PASSWORD,
        'new_password_again': NEW_PASSWORD})
    assert response.status_code == 302
    return browser


def test_author_first_login_must_change_password(author_logins):
    _, authors = author_logins
    login = authors[0][2]
    browser, response = _log_in(login['username'], login['temp_password'])
    assert response.headers['Location'].endswith('/web/change-password')
    # Every other page sends them back until they choose a password.
    response = browser.get('/web/my-work')
    assert response.headers['Location'].endswith('/web/change-password')
    page = browser.get('/web/change-password')
    assert b'temporary password' in page.data


def test_author_changes_password_then_sees_my_work(author_logins):
    import users.query as uqry
    code, authors = author_logins
    name, _, login = authors[0]
    browser = _author_browser(login)
    page = browser.get('/web/my-work')
    assert page.status_code == 200
    assert name.encode() in page.data
    assert pqry.fetch_by_key(code)[pqry.NAME].encode() in page.data
    assert b'Biography' in page.data
    # The flag is cleared, the new password works, the temp one doesn't.
    assert uqry.fetch_by_key(login['id'])[uqry.MUST_CHANGE_PASSWORD] is False
    assert _log_in(login['username'], NEW_PASSWORD)[1].status_code == 302
    assert _log_in(login['username'],
                   login['temp_password'])[1].status_code == 401


@pytest.mark.parametrize('current, new, again, message', [
    ('wrong-password', NEW_PASSWORD, NEW_PASSWORD, b'current password is'),
    (None, NEW_PASSWORD, 'something-else', b"don&#39;t match"),
    (None, 'short', 'short', b'at least 8 characters'),
    (None, None, None, b'different from your current'),
])
def test_bad_password_changes_are_rejected(author_logins, current, new,
                                           again, message):
    import users.query as uqry
    _, authors = author_logins
    login = authors[0][2]
    temp = login['temp_password']
    browser, _ = _log_in(login['username'], temp)
    response = browser.post('/web/change-password', data={
        'current_password': current or temp,
        'new_password': new or temp,
        'new_password_again': again or temp})
    assert response.status_code == 400
    assert message in response.data
    # Nothing changed: still on the temporary password.
    assert uqry.fetch_by_key(login['id'])[uqry.MUST_CHANGE_PASSWORD] is True
    assert uqry.check_password(login['id'], temp)


def test_author_can_save_their_own_piece(author_logins):
    code, authors = author_logins
    _, person_id, login = authors[0]
    browser = _author_browser(login)
    url = _piece_url(code, person_id, 'bio')
    assert browser.get(url).status_code == 200
    response = browser.post(url, data={'text': 'I write things.'})
    # Back to My work, not the editor's Materials page.
    assert response.headers['Location'].endswith('/web/my-work')
    assert materials.read_text(code, person_id, 'bio') == 'I write things.'
    assert b'Received' in browser.get('/web/my-work').data


def test_author_cannot_open_another_authors_piece(author_logins):
    code, authors = author_logins
    login = authors[0][2]
    other_id = authors[1][1]
    browser = _author_browser(login)
    url = _piece_url(code, other_id, 'bio')
    response = browser.get(url)
    assert response.headers['Location'].endswith('/web/my-work')
    response = browser.post(url, data={'text': 'Sneaky'})
    assert response.headers['Location'].endswith('/web/my-work')
    assert materials.read_text(code, other_id, 'bio') == ''


@pytest.mark.parametrize('page', [
    '/web/projects', '/web/projects/{code}/edit',
    '/web/projects/{code}/materials', '/web/projects/{code}/progress',
    '/web/projects/{code}/contributors',
])
def test_author_cannot_open_editor_pages(author_logins, page):
    code, authors = author_logins
    browser = _author_browser(authors[0][2])
    response = browser.get(page.format(code=code))
    assert response.status_code == 302
    assert response.headers['Location'].endswith('/web/my-work')


def test_author_cannot_delete_or_edit_projects(author_logins):
    code, authors = author_logins
    browser = _author_browser(authors[0][2])
    name = pqry.fetch_by_key(code)[pqry.NAME]
    browser.post(f'/web/projects/{code}/delete')
    browser.post(f'/web/projects/{code}/edit', data={'name': 'Hijacked',
                                                     'authors': ''})
    assert pqry.fetch_by_key(code)[pqry.NAME] == name
    assert len(pp.fetch_authors(code)) == 2


def test_author_cannot_use_editor_apis(author_logins):
    code, authors = author_logins
    browser = _author_browser(authors[0][2])
    response = browser.get('/api/contributors', query_string={'project': code})
    assert response.status_code == 401
    response = browser.get(f'/Projects/requirements/{code}')
    assert response.status_code == 401


def test_deleted_login_is_logged_out(author_logins):
    import users.query as uqry
    _, authors = author_logins
    login = authors[0][2]
    browser = _author_browser(login)
    uqry.delete(login['id'])
    response = browser.get('/web/my-work')
    assert response.headers['Location'].endswith('/web/login')


def test_wrong_author_password_is_rejected(author_logins):
    _, authors = author_logins
    login = authors[0][2]
    browser, response = _log_in(login['username'], 'not-the-password')
    assert response.status_code == 401
    assert browser.get('/web/my-work').status_code == 302


def test_editor_still_sees_everything(client, author_logins):
    code, _ = author_logins
    assert client.get('/web/projects').status_code == 200
    assert client.get(f'/web/projects/{code}/materials').status_code == 200
    # My work and Change password are only for authors.
    assert client.get('/web/my-work').headers['Location'].endswith(
        '/web/projects')
    assert client.get('/web/change-password').status_code == 302
