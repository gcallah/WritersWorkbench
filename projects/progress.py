"""Read-only receipt summaries using the project's current author links.

Every author owes a submission plus the selected supporting materials.
Receipt is not editorial approval. Optional items and referees do not count.
"""
from projects import people, person_project as pp

REQUIRED_BY = {
    'bio': 'requires_bio',
    'permission': 'requires_permission',
    'address': 'requires_address',
    'abstract': 'requires_abstract',
    'keywords': 'requires_keywords',
}


def required_pieces(project):
    """Return piece types in their usual display order."""
    return [piece for piece in pp.PIECES
            if piece == 'submission' or project.get(REQUIRED_BY.get(piece))]


def summarize(code):
    """Calculate fresh totals; never store a second copy of receipt flags."""
    project = pp.require_volume(code)
    required = required_pieces(project)
    authors = []
    for person in pp.fetch_authors(code):
        status = pp.fetch_author_status(code, person[people.ID])
        pieces = [{'type': piece,
                   'received': bool(status[pp.PIECES[piece][1]])}
                  for piece in required]
        received = sum(piece['received'] for piece in pieces)
        authors.append({'person': person, 'pieces': pieces,
                        'received': received, 'total': len(required),
                        'complete': received == len(required)})
    received = sum(author['received'] for author in authors)
    total = len(authors) * len(required)
    return {'authors': authors, 'required': required,
            'received': received, 'total': total,
            'percent': received * 100 // total if total else 0,
            'author_count': len(authors),
            'complete_authors': sum(author['complete'] for author in authors)}
