"""Project-author endpoints."""
import werkzeug.exceptions as wz
from flask import request
from flask_restx import Resource, fields

import projects.person_project as pp

from server.apis.common import check_access
from server.apis.projects import (
    PROJECTS,
    fetch_project,
    proj_parser,
    projects,
)

AUTHORS = 'authors'
# Logins made for authors who didn't have one yet (issue #50).
NEW_LOGINS = 'new_logins'
PROJ_AUTHORS_W_NS = f'/{PROJECTS}/{AUTHORS}'

AUTHOR_LIST_FLDS = projects.model('AuthorList', {
    AUTHORS: fields.List(fields.String),
})


@projects.route(f'/{AUTHORS}/<code>')
@projects.expect(proj_parser)
class ProjectAuthors(Resource):
    def get(self, code):
        """Returns the project's authors, sorted by name."""
        check_access(request)
        fetch_project(code)
        return {AUTHORS: pp.fetch_authors(code)}

    @projects.expect(AUTHOR_LIST_FLDS)
    def put(self, code):
        """
        Makes the project's authors exactly this list of names. New
        authors get a login; new_logins lists each one's username and
        temporary password. They are only ever sent this once.
        """
        check_access(request)
        fetch_project(code)
        names = (request.json or {}).get(AUTHORS)
        try:
            authors = pp.set_authors(code, names)
        except ValueError as err:
            raise wz.NotAcceptable(str(err))
        return {AUTHORS: authors,
                NEW_LOGINS: pp.create_author_logins(code)}
