"""Preserve chapter originals and version their Markdown in local Git."""
import subprocess
from threading import RLock
from uuid import uuid4

from filelock import FileLock

from projects import materials, storage, toc
import projects.person_project as pp

EXTENSIONS = {'.docx', '.md', '.txt'}
_LOCK = RLock()


def _markdown(data, extension):
    if extension not in EXTENSIONS:
        raise ValueError('Chapters must be Word (.docx), Markdown, or text. '
                         'Export PDF chapters to Word or text first.')
    if not isinstance(data, bytes) or not data:
        raise ValueError('Choose a nonempty chapter file.')
    if len(data) > materials.MAX_FILE_BYTES:
        raise ValueError('Chapters must be at most 10 MB.')
    if extension == '.docx':
        text = toc.word_to_markdown(data)
    else:
        try:
            text = data.decode('utf-8-sig')
        except UnicodeDecodeError:
            raise ValueError('Text chapters must use UTF-8.') from None
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    if not text.strip() or '\x00' in text:
        raise ValueError('The chapter must contain readable text.')
    if len(text) > materials.MAX_TEXT_LENGTH:
        raise ValueError('Converted chapters must be at most '
                         '100,000 characters.')
    return text


def _git(directory, *args):
    try:
        return subprocess.run(
            ['git', '-c', 'user.name=Writer\'s Workbench',
             '-c', 'user.email=workbench@localhost',
             '-c', 'commit.gpgsign=false', '-C', str(directory), *args],
            check=True, capture_output=True, text=True, timeout=30).stdout
    except (subprocess.SubprocessError, OSError) as err:
        raise OSError('Could not record chapter history.') from err


def save_upload(code, person_id, data, extension):
    """Keep every original; commit Markdown before marking receipt.

    History is private local data, not the application's source repository.
    A failed conversion or commit never marks a chapter as received.
    """
    pp.require_volume(code)
    pp.fetch_author_status(code, person_id)
    text = _markdown(data, extension)
    chapter_dir = storage.project_directory(code) / 'chapters'
    chapter_dir.mkdir(parents=True, exist_ok=True)
    with _LOCK, FileLock(str(chapter_dir / '.upload.lock'), timeout=30):
        history = chapter_dir / 'history'
        history.mkdir(parents=True, exist_ok=True)
        if not (history / '.git').exists():
            _git(history, 'init')
        # Generated identifiers only, never the uploaded filename.
        upload_id = uuid4().hex
        original = chapter_dir / 'originals' / person_id
        original.mkdir(parents=True, exist_ok=True)
        original = original / (upload_id + extension)
        markdown = history / (person_id + '.md')
        previous = markdown.read_bytes() if markdown.exists() else None
        materials._write(original, data)
        try:
            materials._write(markdown, text.encode('utf-8'))
            _git(history, 'add', '--', markdown.name)
            _git(history, 'commit', '--allow-empty', '-m',
                 f'Submit chapter for {person_id}; original {upload_id}'
                 f'{extension}')
        except OSError:
            if previous is None:
                markdown.unlink(missing_ok=True)
            else:
                materials._write(markdown, previous)
            # Retain the original for recovery, but undo staging this attempt.
            _git(history, 'reset')
            raise
        # Keep the existing text editor compatible with converted uploads.
        materials.save_text(code, person_id, 'submission', text)
    return text
