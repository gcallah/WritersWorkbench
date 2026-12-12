"""Keep API-created test projects separate from real manuscripts."""
import pytest


@pytest.fixture(autouse=True)
def project_files(tmp_path, monkeypatch):
    monkeypatch.setenv('WRITERS_PROJECTS_DIR', str(tmp_path / 'projects'))
    from server.endpoints import app
    monkeypatch.setitem(app.config, 'EDITOR_PASSWORD_FILE',
                        str(tmp_path / 'editor_password_hash'))
