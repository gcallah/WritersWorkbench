"""
A simple web interface for the Writer's Workbench (issue #4).

Before this, projects could only be managed through the JSON API or by
running Python code. These pages let someone do the same things from a
browser: see all projects, create one, rename it or edit its authors, and
delete it.

The pages live under /web so they don't collide with the API's Swagger
page, which already uses "/".
"""
from secrets import compare_digest

from flask import (Blueprint, abort, current_app, flash, redirect,
                   render_template, request, session, url_for)

from projects import chapters, manuscript, progress
from projects import materials, toc
import projects.person_project as pp
import projects.people as people
import projects.query as pqry
import users.query as uqry

# The edit form's box where the editor types one author per line.
AUTHORS_FIELD = 'authors'

# What the fill-in screens call each piece an author can provide.
PIECE_LABELS = {
    'bio': 'Biography',
    'submission': 'Submission (chapter text)',
    'abstract': 'Abstract',
    'address': 'Address',
    'keywords': 'Keywords',
    'permission': 'Permission to publish',
    'referee_report': 'Referee report',
}
# The project requirement, if any, that asks authors for each piece.
REQUIRED_BY = progress.REQUIRED_BY


# A "blueprint" is a group of related pages. endpoints.py plugs it into
# the main Flask app with app.register_blueprint(web).
web = Blueprint('web', __name__, url_prefix='/web',
                template_folder='templates')


# The session cookie remembers who logged in under these keys.
SESSION_USER = 'user'
# "editor" for the shared editor login, "author" for an author's own login.
SESSION_ROLE = 'role'
# For authors only: their login's id and their id in the People table.
SESSION_USER_ID = 'user_id'
SESSION_PERSON = 'person_id'

EDITOR_ROLE = 'editor'
AUTHOR_ROLE = 'author'

# The only pages an author may open. Everything else is for the editor.
AUTHOR_PAGES = {
    'web.home', 'web.login', 'web.logout', 'web.my_work',
    'web.change_password', 'web.author_piece', 'web.author_piece_save',
    'web.chapter_upload',
}

# New passwords must be at least this long.
MIN_PASSWORD_LENGTH = 8


def is_editor():
    """True if whoever is logged in used the shared editor login."""
    return session.get(SESSION_ROLE) == EDITOR_ROLE


def is_author():
    """True if whoever is logged in is an author using their own login."""
    return session.get(SESSION_ROLE) == AUTHOR_ROLE


def _home_for_role():
    """Where to send someone: authors to My work, the editor to Projects."""
    if is_author():
        return url_for('web.my_work')
    return url_for('web.project_list')


@web.before_request
def require_login():
    """
    Runs before every page in this file. Anyone who hasn't logged in is
    sent to the login page (issue #54).

    For now the login page checks the same shared login as the contributor
    editor (WRITERS_EDITOR_USERNAME / WRITERS_EDITOR_PASSWORD). Real
    per-user login can replace that later.
    """
    # If no password was set up, lock the pages instead of leaving them
    # open to anyone.
    if not current_app.config.get('EDITOR_PASSWORD'):
        return 'Web interface login is not configured.', 503

    # For form submissions, only accept ones that came from our own site,
    # so another website can't trick a logged-in browser into deleting
    # projects (or logging in or out).
    if request.method == 'POST' and not same_site_request():
        return 'Cross-site form submissions are not allowed.', 403

    if request.endpoint == 'web.login':
        return None
    if SESSION_USER not in session:
        return redirect(url_for('web.login', next=request.full_path))
    if is_editor():
        # The editor can open every page.
        return None
    return _author_gate()


def _author_gate():
    """
    Decides what a logged-in author may open. Authors can only see their
    own "My work" page and their own pieces, never the editor's pages or
    other authors' pieces.
    """
    # Look the login up again every time, so a deleted login, or one
    # that doesn't match its person anymore, is logged out right away.
    # (Sessions from before roles existed have no role and end up here
    # too, so they're just asked to log in again.)
    user_id = session.get(SESSION_USER_ID)
    user = uqry.fetch_by_key(user_id) if user_id else None
    if (not is_author() or user is None
            or user.get(uqry.PERSON_ID) != session.get(SESSION_PERSON)):
        session.clear()
        flash('Please log in again.', 'error')
        return redirect(url_for('web.login'))

    # Someone still on their temporary password must choose a new one
    # before doing anything else.
    if (user.get(uqry.MUST_CHANGE_PASSWORD)
            and request.endpoint not in ('web.change_password',
                                         'web.logout')):
        return redirect(url_for('web.change_password'))

    if request.endpoint not in AUTHOR_PAGES:
        flash('That page is only for editors.', 'error')
        return redirect(url_for('web.my_work'))

    # Pages about one author's pieces have that author's id in the
    # address. Authors may only open their own.
    person_id = (request.view_args or {}).get('person_id')
    if person_id is not None and person_id != session[SESSION_PERSON]:
        flash('You can only open your own pieces.', 'error')
        return redirect(url_for('web.my_work'))
    return None


def _check_login(username, password):
    """
    Whether these match the shared login. compare_digest checks the text
    in a way that doesn't leak hints about how close a wrong guess was.
    """
    return (compare_digest(username.encode(),
                           current_app.config['EDITOR_USERNAME'].encode())
            and compare_digest(password.encode(),
                               current_app.config['EDITOR_PASSWORD'].encode()))


def _safe_next():
    """
    Where to go after logging in. Only pages on this site are allowed, so
    a link can't use our login page to send someone to another website.
    """
    target = request.args.get('next', '')
    if target.startswith('/web/') and not target.startswith('//'):
        return target
    return url_for('web.home')


@web.route('/login', methods=['GET', 'POST'])
def login():
    """Show the login form, and log in when it is submitted."""
    if request.method == 'POST':
        username = request.form.get('username', '')
        password = request.form.get('password', '')
        if _check_login(username, password):
            # Start a fresh session so nothing from before login carries over.
            session.clear()
            session[SESSION_USER] = username
            session[SESSION_ROLE] = EDITOR_ROLE
            return redirect(_safe_next())
        # Not the editor, so maybe an author with their own login.
        user = uqry.check_login(username, password)
        if user is not None and user.get(uqry.PERSON_ID):
            session.clear()
            session[SESSION_USER] = user[uqry.USERNAME]
            session[SESSION_ROLE] = AUTHOR_ROLE
            session[SESSION_USER_ID] = user[uqry.ID]
            session[SESSION_PERSON] = user[uqry.PERSON_ID]
            if user.get(uqry.MUST_CHANGE_PASSWORD):
                flash('Welcome! Please choose your own password to replace '
                      'the temporary one.', 'success')
                return redirect(url_for('web.change_password'))
            return redirect(url_for('web.my_work'))
        flash('Wrong username or password.', 'error')
        return render_template('web/login.html', username=username), 401
    if SESSION_USER in session:
        return redirect(_safe_next())
    return render_template('web/login.html')


@web.post('/logout')
def logout():
    """Forget the login and go back to the login page."""
    session.clear()
    flash('You have been logged out.', 'success')
    return redirect(url_for('web.login'))


def same_site_request():
    """
    Checks whether a submitted form came from one of our own pages.

    Modern browsers label every request with a Sec-Fetch-Site header:
    "same-origin" means it came from our own page, "cross-site" means
    another website sent it. Other websites can't fake this label, and
    proxies (like GitHub Codespaces) pass it along unchanged, so it works
    even when the browser and server see different addresses.
    """
    fetch_site = request.headers.get('Sec-Fetch-Site')
    if fetch_site is not None:
        # "none" means the person typed the address themselves.
        return fetch_site in ('same-origin', 'none')
    # Older browsers don't send that label, so fall back to comparing
    # the address the form came from with our own address.
    origin = request.headers.get('Origin')
    return not origin or origin == request.host_url.rstrip('/')


@web.after_request
def no_caching(response):
    """Tell the browser not to save copies of these private pages."""
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    return response


def _current_user():
    """The name projects get saved under: the shared login name for now."""
    return current_app.config['EDITOR_USERNAME']


def _project_or_none(code):
    """Look up one project by its code. Gives back None if it isn't there."""
    return pqry.fetch_by_key(code)


@web.get('/')
def home():
    """The landing page, with a link to the projects page."""
    if is_author():
        return redirect(url_for('web.my_work'))
    return render_template('web/home.html')


@web.get('/projects')
def project_list():
    """Show every project, plus a form for creating a new one."""
    # Sort by name, ignoring upper/lower case, so the list is easy to scan.
    all_projects = sorted(pqry.fetch_list(),
                          key=lambda proj: proj[pqry.NAME].casefold())
    # Each project's author names, so the list can show who is on it.
    authors_by_code = {
        proj[pqry.CODE]: [author[people.NAME]
                          for author in pp.fetch_authors(proj[pqry.CODE])]
        for proj in all_projects
    }
    return render_template('web/projects.html',
                           projects=all_projects,
                           multi_author_types=pqry.MULTI_AUTHOR_TYPES,
                           components=pqry.AUTHOR_COMPONENTS,
                           authors_by_code=authors_by_code,
                           type_choices=pqry.get_type_choices())


@web.post('/projects')
def project_create():
    """Handle the "Create project" form."""
    # request.form holds what the person typed into the form.
    new_project = {
        pqry.NAME: request.form.get(pqry.NAME, '').strip(),
        pqry.TYPE: request.form.get(pqry.TYPE, ''),
        pqry.USER: _current_user(),
    }
    if pqry.is_multi_author(new_project[pqry.TYPE]):
        new_project.update({field: field in request.form
                            for field in pqry.REQUIREMENT_FIELDS})
    try:
        code = pqry.add(new_project)
    except ValueError as err:
        # add() raises ValueError for a blank name or unknown type.
        flash(str(err), 'error')
        # Back to the list so a page refresh doesn't submit the form again.
        return redirect(url_for('web.project_list'))
    # Adding authors is the next step, so go straight to that part of
    # the new project's page.
    flash(f'Created "{new_project[pqry.NAME]}". Now add its authors.',
          'success')
    return redirect(url_for('web.project_edit', code=code,
                            _anchor=AUTHORS_FIELD))


@web.get('/projects/<code>/edit')
def project_edit(code):
    """Show the form for renaming a project and editing its authors."""
    project = _project_or_none(code)
    if project is None:
        flash('That project no longer exists.', 'error')
        return redirect(url_for('web.project_list'))
    author_names = [author[people.NAME]
                    for author in pp.fetch_authors(code)]
    return render_template('web/project_edit.html', project=project,
                           type_choices=pqry.get_type_choices(),
                           multi_author_types=pqry.MULTI_AUTHOR_TYPES,
                           author_names=author_names)


def _author_names_from_form():
    """
    Turn the authors box into a list of names: one per line, with blank
    lines skipped.
    """
    text = request.form.get(AUTHORS_FIELD, '')
    return [line.strip() for line in text.splitlines() if line.strip()]


@web.post('/projects/<code>/edit')
def project_update(code):
    """Save changes from the edit form, including the list of authors."""
    if _project_or_none(code) is None:
        flash('That project no longer exists.', 'error')
        return redirect(url_for('web.project_list'))
    changes = {pqry.NAME: request.form.get(pqry.NAME, '').strip()}
    if pqry.TYPE in request.form:
        changes[pqry.TYPE] = request.form[pqry.TYPE]
    author_names = _author_names_from_form()
    try:
        # Check the author names first, so a bad name saves nothing.
        for name in author_names:
            people.check_name(name)
        pqry.update(code, changes)
        pp.set_authors(code, author_names)
        # Every author gets a login with a temporary password (#50).
        new_logins = pp.create_author_logins(code)
    except ValueError as err:
        # Stay on the edit page so the person can fix the problem.
        flash(str(err), 'error')
        return redirect(url_for('web.project_edit', code=code))
    if new_logins:
        # Show the new logins right here instead of redirecting, so the
        # temporary passwords never get stored in a cookie or a link.
        # This is the only time they can be seen.
        return render_template('web/new_logins.html',
                               project_name=changes[pqry.NAME],
                               logins=new_logins)
    flash(f'Saved "{changes[pqry.NAME]}".', 'success')
    return redirect(url_for('web.project_list'))


@web.get('/projects/<code>/contributors')
def project_contributors(code):
    """
    Show a project's contributors and their materials (bios, submissions,
    and so on). This replaces the old standalone contributor editor:
    contributors now live inside their project (issue #22).
    """
    project = _project_or_none(code)
    if project is None:
        flash('That project no longer exists.', 'error')
        return redirect(url_for('web.project_list'))
    # Only edited volumes and journal issues have contributors.
    if not pqry.is_multi_author(project[pqry.TYPE]):
        flash('Only edited volumes and journal issues have contributors.',
              'error')
        return redirect(url_for('web.project_list'))
    # The contributor workspace is the same page the old editor used,
    # now locked to this one project.
    return render_template('editor.html', project=project,
                           components=pqry.AUTHOR_COMPONENTS)


@web.post('/projects/<code>/delete')
def project_delete(code):
    """
    Delete a project's record. The project's files on disk are kept,
    same as the API's delete, so nobody's manuscripts are lost.
    """
    project = _project_or_none(code)
    if project is None:
        flash('That project was already deleted.', 'error')
    else:
        pqry.delete(code)
        flash(f'Deleted "{project[pqry.NAME]}".', 'success')
    return redirect(url_for('web.project_list'))


# --- Screens for filling in a volume's table of contents and each
# --- author's bio, address and other pieces

def _form_text(field):
    """Browsers send line breaks as CRLF; we keep plain newlines."""
    text = request.form.get(field, '')
    return text.replace('\r\n', '\n').replace('\r', '\n')


def _multi_author_project(code):
    """
    Returns the project if it exists and supports author materials. Otherwise
    flashes why and returns None, so the caller can redirect.
    """
    project = _project_or_none(code)
    if project is None:
        flash('That project no longer exists.', 'error')
        return None
    if not pqry.is_multi_author(project[pqry.TYPE]):
        flash('Materials screens are only for edited volumes '
              'and journal issues.', 'error')
        return None
    return project


def _author_or_none(code, person_id):
    """The author on this project with this id, or None."""
    for person in pp.fetch_authors(code):
        if person[people.ID] == person_id:
            return person
    return None


def _piece_rows(project, record):
    """One row per piece: its label, whether it is required and received."""
    rows = []
    for piece, (_, flag) in pp.PIECES.items():
        field = REQUIRED_BY.get(piece)
        rows.append({'type': piece,
                     'label': PIECE_LABELS.get(piece, piece),
                     'received': bool(record.get(flag)),
                     'required': piece == 'submission' or bool(
                         field and project.get(field))})
    return rows


@web.get('/projects/<code>/materials')
def project_materials(code):
    """The table of contents, and what each author has provided so far."""
    project = _multi_author_project(code)
    if project is None:
        return redirect(url_for('web.project_list'))
    authors = [{'person': person,
                'pieces': _piece_rows(project, pp.fetch_author_status(
                    code, person[people.ID]))}
               for person in pp.fetch_authors(code)]
    return render_template('web/project_materials.html', project=project,
                           toc_text=toc.read(code), authors=authors,
                           max_toc=toc.MAX_LENGTH)


@web.post('/projects/<code>/toc')
def project_toc_save(code):
    """Save an uploaded .md or .docx file as the table of contents."""
    if _multi_author_project(code) is None:
        return redirect(url_for('web.project_list'))
    here = url_for('web.project_materials', code=code)
    uploaded = request.files.get('file')
    if uploaded is None or not uploaded.filename:
        flash('Choose a markdown (.md) or Word (.docx) file.', 'error')
        return redirect(here)
    try:
        toc.save_upload(code, uploaded.filename,
                        uploaded.stream.read(toc.MAX_UPLOAD_BYTES + 1))
    except ValueError as err:
        flash(str(err), 'error')
        return redirect(here)
    except (KeyError, OSError) as err:
        current_app.logger.error('Could not save table of contents: %s', err)
        flash('Could not save the table of contents. Please try again.',
              'error')
        return redirect(here)
    flash('Saved the table of contents.', 'success')
    return redirect(here)


def _fill_in_target(code, person_id, piece):
    """
    Checks the project, author and piece named in a fill-in URL.
    Returns (project, person, None) when all are fine, or
    (None, None, response) with a redirect after flashing the problem.
    """
    if piece not in pp.PIECES:
        abort(404)
    project = _multi_author_project(code)
    if project is None:
        return None, None, redirect(_home_for_role())
    person = _author_or_none(code, person_id)
    if person is None:
        flash('That person is not an author on this project.', 'error')
        return None, None, redirect(_after_piece_url(code))
    return project, person, None


def _after_piece_url(code):
    """
    Where to go after an author's piece is saved: back to My work for
    the author, or the project's Materials page for the editor.
    """
    if is_author():
        return url_for('web.my_work')
    return url_for('web.project_materials', code=code)


def _render_piece(project, person, piece, text, status=200):
    return render_template('web/author_piece.html', project=project,
                           person=person, piece=piece,
                           back_url=_after_piece_url(project[pqry.CODE]),
                           label=PIECE_LABELS.get(piece, piece), text=text,
                           max_text=materials.MAX_TEXT_LENGTH), status


@web.get('/projects/<code>/authors/<person_id>/<piece>')
def author_piece(code, person_id, piece):
    """A text box for one piece (bio, address...) from one author."""
    project, person, problem = _fill_in_target(code, person_id, piece)
    if problem is not None:
        return problem
    text = materials.read_text(code, person_id, piece)
    return _render_piece(project, person, piece, text)


@web.post('/projects/<code>/authors/<person_id>/<piece>')
def author_piece_save(code, person_id, piece):
    """Save the piece. Whatever was typed stays in the box after an error."""
    project, person, problem = _fill_in_target(code, person_id, piece)
    if problem is not None:
        return problem
    text = _form_text('text')
    try:
        materials.save_text(code, person_id, piece, text)
    except ValueError as err:
        flash(str(err), 'error')
        return _render_piece(project, person, piece, text, 400)
    except (KeyError, OSError) as err:
        current_app.logger.error('Could not save %s: %s', piece, err)
        flash('Could not save. Please try again.', 'error')
        return _render_piece(project, person, piece, text, 500)
    label = PIECE_LABELS.get(piece, piece).lower()
    flash(f'Saved {label} for {person[people.NAME]}.', 'success')
    return redirect(_after_piece_url(code))


@web.get('/projects/<code>/progress')
def project_progress(code):
    """Show required receipts, with an optional missing-items-only view."""
    project = _multi_author_project(code)
    if project is None:
        return redirect(url_for('web.project_list'))
    summary = progress.summarize(code)
    missing_only = request.args.get('missing') == '1'
    authors = [row for row in summary['authors']
               if not missing_only or not row['complete']]
    return render_template('web/project_progress.html', project=project,
                           summary=summary, authors=authors,
                           missing_only=missing_only, labels=PIECE_LABELS)


@web.get('/projects/<code>/manuscripts')
def project_manuscripts(code):
    """Show manuscript workflow status for a journal issue."""
    project = _multi_author_project(code)
    if project is None:
        return redirect(url_for('web.project_list'))
    if project[pqry.TYPE] != pqry.JOURNAL_ISSUE:
        abort(404)
    authors = []
    for person in pp.fetch_authors(code):
        status = pp.fetch_author_status(code, person[people.ID])
        tracking = (manuscript.fetch(code, person[people.ID])
                    if status[pp.PIECES['submission'][1]] else None)
        authors.append({'person': person, 'tracking': tracking})
    return render_template('web/project_manuscripts.html', project=project,
                           authors=authors, states=manuscript.STATES,
                           submitted=manuscript.SUBMITTED,
                           review=manuscript.REVIEW,
                           transitions=manuscript.TRANSITIONS)


@web.post('/projects/<code>/authors/<person_id>/manuscript')
def project_manuscript_action(code, person_id):
    """Apply a manuscript workflow action from the shared editor account."""
    try:
        manuscript.act(code, person_id, request.form.get('action', ''),
                       request.form.get('referee', ''),
                       request.form.get('target', ''))
    except (ValueError, KeyError) as err:
        flash(str(err), 'error')
    except OSError as err:
        current_app.logger.error('Could not update manuscript: %s', err)
        flash('Could not update manuscript tracking. Please try again.',
              'error')
    else:
        flash('Manuscript tracking updated.', 'success')
    return redirect(url_for('web.project_manuscripts', code=code))


@web.post('/projects/<code>/authors/<person_id>/submission/upload')
def chapter_upload(code, person_id):
    """Upload an original chapter and keep its Markdown history."""
    from pathlib import Path

    project, person, problem = _fill_in_target(code, person_id, 'submission')
    if problem is not None:
        return problem
    here = url_for('web.author_piece', code=code,
                   person_id=person_id, piece='submission')
    uploaded = request.files.get('file')
    try:
        if uploaded is None or not uploaded.filename:
            raise ValueError('Choose a chapter file.')
        chapters.save_upload(
            code, person_id,
            uploaded.stream.read(materials.MAX_FILE_BYTES + 1),
            Path(uploaded.filename).suffix.lower())
    except ValueError as err:
        flash(str(err), 'error')
    except (KeyError, OSError) as err:
        current_app.logger.error('Chapter upload failed: %s', err)
        flash('Could not save the chapter. Please try again.', 'error')
    else:
        flash('Chapter uploaded. Original preserved and Markdown versioned.',
              'success')
    return redirect(here)


# --- Author logins (issue: connect author accounts to the login page) ---

@web.get('/my-work')
def my_work():
    """
    An author's own page: every project they're an author on, and which
    of their pieces (bio, submission...) have been received so far.
    """
    if not is_author():
        # The editor has the full Projects page instead.
        return redirect(url_for('web.project_list'))
    person_id = session[SESSION_PERSON]
    person = people.fetch_by_key(person_id)
    my_projects = []
    for code in pp.fetch_projects(person_id, people.AUTHOR):
        project = pqry.fetch_by_key(code)
        # Only edited volumes and journal issues collect authors' pieces.
        if project is None or not pqry.is_multi_author(project[pqry.TYPE]):
            continue
        my_projects.append({
            'project': project,
            'pieces': _piece_rows(project,
                                  pp.fetch_author_status(code, person_id)),
        })
    my_projects.sort(key=lambda item: item['project'][pqry.NAME].casefold())
    return render_template('web/my_work.html', person=person,
                           projects=my_projects)


def _password_problem(user_id, current, new, again):
    """
    Checks a password change. Returns what's wrong, or None if it's fine.
    """
    if not uqry.check_password(user_id, current):
        return 'Your current password is wrong.'
    if new != again:
        return "The two new passwords don't match."
    if len(new) < MIN_PASSWORD_LENGTH:
        return (f'Your new password must be at least {MIN_PASSWORD_LENGTH} '
                'characters.')
    if new == current:
        return 'Choose a password different from your current one.'
    return None


@web.route('/change-password', methods=['GET', 'POST'])
def change_password():
    """
    Lets an author replace their password. Authors on a temporary
    password are sent here right after logging in.
    """
    if not is_author():
        # The shared editor password comes from WRITERS_EDITOR_PASSWORD.
        flash('The editor password is set when the server starts.', 'error')
        return redirect(url_for('web.home'))
    user_id = session[SESSION_USER_ID]
    must_change = bool(uqry.fetch_by_key(user_id).get(
        uqry.MUST_CHANGE_PASSWORD))
    if request.method == 'POST':
        new = request.form.get('new_password', '')
        problem = _password_problem(
            user_id, request.form.get('current_password', ''), new,
            request.form.get('new_password_again', ''))
        if problem is not None:
            flash(problem, 'error')
            return render_template('web/change_password.html',
                                   must_change=must_change,
                                   min_length=MIN_PASSWORD_LENGTH), 400
        # update() also clears the "must change" flag.
        uqry.update(user_id, {uqry.PASSWORD: new})
        flash('Your password has been changed.', 'success')
        return redirect(url_for('web.my_work'))
    return render_template('web/change_password.html',
                           must_change=must_change,
                           min_length=MIN_PASSWORD_LENGTH)
