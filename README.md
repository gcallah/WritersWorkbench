# The Writer's Workbench

Our intention here is to create a suite of tools for professional writers.

## Running Locally

With the Python environment activated and requirements installed, run this
command from the repository root:

```bash
python -m server
```

Open `http://127.0.0.1:8002/web/` and log in as `editor` with the password
you enter at the prompt. Set `WRITERS_EDITOR_PASSWORD` beforehand to skip
the prompt, and `WRITERS_EDITOR_USERNAME` to change the login name.
The command defaults to local SQLite storage and preserves existing database
environment settings. Use `python -m server --port 9000` to change the port;
`--host` defaults to `127.0.0.1`. This is a local development server, not a
production deployment.

Start the web interface with [web.sh](web.sh) in Bash or
[web.bat](web.bat) in Windows Command Prompt.

## Contributors

Contributors belong to a project. Open **Projects** at `/web/projects` and
select **Contributors** next to an edited volume or journal issue (the old
standalone `/editor` page has been removed). Add a contributor, select **Biography** or
**Submission**, enter the text, and select **Save changes**. Saving a biography
sets that contributor's `Bio` field to `true`; saving a submission sets
`Submission` to `true`. Existing text loads when selecting a contributor or tab.
Each contributor has one biography and one submission; saving edits replaces
that piece. Unsaved drafts prompt before switching contributors or tabs.

In the activated Python environment, configure these variables and start Flask:

```bash
export WRITERS_EDITOR_USERNAME=editor
read -rs -p 'Editor password: ' WRITERS_EDITOR_PASSWORD
echo
export WRITERS_EDITOR_PASSWORD
export OUR_NAME=WritersWorkbench
python -m flask --app server.endpoints run --host 127.0.0.1 --port 8001
```

Open `http://127.0.0.1:8001/web/projects` and enter the configured username and
password on the login page. Editor access is disabled without a configured
password or saved reset password. These credentials are separate from the
starter API's user accounts. Use HTTPS and a production WSGI server for any
non-local deployment; the Flask development server is only for local use.

### Editor password recovery

The login page's **Forgot password?** sends a one-hour, single-use reset link
to the shared editor's configured email address. Configure all of these
environment variables before starting the server:

- `WRITERS_SECRET_KEY`: a long, random, persistent Flask signing secret.
- `WRITERS_EDITOR_RESET_EMAIL`: the editor's recovery email address.
- `WRITERS_EDITOR_RESET_BASE_URL`: the public site origin, e.g.
  `https://workbench.example.com` (HTTP is allowed only for localhost).
- `SMTP_SERV_HOST`, `SMTP_USER_NAME`, `PW_RESET_SENDER_PW`, and
  `PW_RESET_SENDER`: SMTP host, login, password, and sender address. SMTP uses
  STARTTLS on port 587.

Recovery is disabled until all settings are present. After a reset, the new
password is stored as a hash in `instance/editor_password_hash`, overriding
`WRITERS_EDITOR_PASSWORD` on subsequent starts. Set
`WRITERS_EDITOR_PASSWORD_FILE` to put that file on persistent storage;
restrict access to it and back it up. To restore the environment-configured
password, stop the server and remove the saved hash file. Resetting the
password invalidates existing login sessions and reset links. Protect reset
links in email and access logs, and use HTTPS outside localhost. Recovery and
its email cooldown are intended for the existing single-process deployment.

Set `WRITERS_DATA_DIR` to a writable persistent directory if needed. By default,
data lives in Flask's ignored `instance/contributors` directory. Each contributor
gets a generated ID directory containing `contributor.json`, `bio.txt`, and
`submission.txt` (when received). Text is saved as UTF-8, up to 100,000 characters
per piece. Back up this directory; it is separate from MongoDB. The file-backed
editor is intended for a single server process, with in-process write locking.

Authenticated JSON endpoints are `GET/POST /api/contributors` and
`GET/POST /api/contributors/<id>/pieces/<type>`, where type is `bio` or
`submission`. Creation accepts `{"name": "Author name"}`; piece saving accepts
`{"text": "Piece text"}` and returns the updated contributor record. Browser
writes must be same-origin. Failed saves keep the browser draft available.
API clients may still send HTTP Basic credentials; unauthenticated API responses
do not request a browser login popup.

## Edited-volume projects (issue #5)

The existing `collection` type is displayed as **Edited volume (multi-author)**.
Creating a project through `projects.query.add` or `/Projects/create` creates
its directory. Other project types get an empty directory; edited volumes get
core folders `chapters`, `drafts` and `Proposal`, following
[JustifyingTheState](https://github.com/gcallah/JustifyingTheState).
An edited volume also gets folders for the author components selected at
creation. Saving an optional submission later creates just its folder.
Existing folders and manuscripts are kept when requirements change.

Project folders default to `instance/projects/<project-code>/`. Set
`WRITERS_PROJECTS_DIR` to change that root. Codes remain stable on rename.

### Contributors, files, and the existing editor

Select **Contributors** next to an edited volume or journal issue at
`/web/projects`, then use the Add contributor, Biography, and Submission
controls. Create projects on the same page or through the Projects API. The editor remains protected by the existing shared editor credentials.
The Submission tab asks whether each paper has a referee. This change does not
add per-user login or change the project's security model.

A book's contributors are its authors: people in the `People` collection,
linked to the project in `PersonProject` (issue #34 removed the separate
`ProjectContributors` collection). Each author's `PersonProject` row also holds
their received-item flags and the per-paper `HasReferee` answer, which is
`null` until answered, then `true` or `false`. These use BackEndCore with the
same database configuration as projects; the local scripts and makefile select
SQLite.
Actual materials live on disk, named by person id, for example:

- `instance/projects/<project-code>/bios/<person-id>.txt`
- `instance/projects/<project-code>/chapters/<person-id>.txt`

The editor's existing `submission` means chapter text for an edited volume.
The editor accepts plain text plus `.docx` and `.pdf` uploads for biography
and submission pieces. Uploaded documents are stored without conversion. The
existing `Bio` and `Submission` flag names are preserved. The database also tracks `Abstract`,
`Address`, `Keywords`, and `Permission`. A flag becomes true only after that
item is saved successfully. Empty template folders do not mark items received.

The editor also supports append-only comments on each contributor piece.
Comments are scoped to a project, contributor, and piece, and are stored
separately from manuscript files with an editor label and UTC timestamp.
Comments are available for the existing project piece types and are limited to
5,000 characters each.

The existing contributor endpoints accept `?project=<project-code>` to select
a book. A project's requirement settings are read and saved with
`GET` and `PUT /Projects/requirements/<code>`. The piece API also accepts `abstract`, `address`, `keywords`, and
`permission` as plain-text piece types for project-scoped requests.
`projects.materials.save_file` accepts bytes and one of `.txt`, `.md`, `.docx`,
or `.pdf` (up to 10 MB). The editor's document upload accepts `.docx` and
`.pdf` files up to 10 MB, and stores those bytes without converting or
executing them.

**Existing data:** select **Unassigned contributors (existing data)** to keep
using the original file-backed editor records. Requests without a project
parameter keep their previous behavior. No existing contributor is guessed into
a book, moved, or deleted. A future explicit migration can associate old data.

**Retention and failures:** project deletion removes the project record, but
retains its documents and contributor records for recovery. It does not delete
manuscripts automatically. The project type is fixed at creation. To switch types,
delete the project and create a new one; its files do not transfer. Back up the
database and the project files. File writes replace files atomically; database
and file writes are not a single transaction. If the file succeeds but the
receipt update fails, the request reports failure and can be retried. As with
the original editor, use a single server process for this initial version.

### Journal manuscript tracking

For journal issues, choose **Manuscripts** on the projects page. Each author
has one tracked manuscript once their submission is saved; existing received
submissions also start in **Submitted**. Assign named referees, mark reviews
submitted, and move through the manuscript states shown in the workflow.
Removing the last referee returns a manuscript in review to Submitted.
The editor can withdraw or move a manuscript to any state. Review contents
are not stored by this tracker, and named review assignments are separate
from the existing yes/no referee field. All actions use the shared editor login;
there are no separate author or referee accounts. Tracking is stored on the
author's project link, so removing that author removes its tracking record.

### Small local example

With the virtual environment active, from the repository root:

```bash
export PYTHONPATH="$PWD"
export DATABASE=sqlite
export SQLITE_LOC="$PWD/database"
python - <<'PYTHON'
from projects import query
code = query.add({
    "name": "My edited volume",
    "user": "umeraliabbasi",
    "type": query.COLLECTION,
})
print("Created project:", code)
PYTHON
```

Start the editor with the credentials shown above and `./local.sh`, then open
`http://127.0.0.1:8000/web/projects`. Open a book's **Contributors** page, add a
contributor, save a bio, and check another book to verify that their contributors stay separate. This example
creates a real development record, so run it only when you want a new book.

Run `make all_tests` with `PYTHONPATH` set and the virtual environment active.
The tests use temporary project folders, separate from real manuscripts.

## GitHub Actions

The active workflow is `.github/workflows/main.yml`. It runs on pushes and pull
requests targeting `master` or `main`, or manually from **Actions > Python CI >
Run workflow**. The workflow installs Python 3.13 and the development dependencies,
starts MongoDB, and runs the server lint checks and tests with `make all_tests`.
BackEndCore is installed over HTTPS from its public repository; no SSH secret or
deployment environment is required.

Commit and push the workflow and requirements changes, then open the run in the
Actions tab. A successful run has a green check; expand the first failed step to
see its error. The root `main.yml` is a sample, not the workflow GitHub executes.

## Local Tests In WSL

Run these commands in Ubuntu WSL, not PowerShell. Python 3, its `venv` module,
Git, Make, and `mongod` must be installed. The setup uses persistent directories
under your Linux home directory, rather than `/tmp`.

Set up Python 3.13 and the test dependencies once:

```bash
cd /mnt/c/Users/Owner/WritersWorkbench
mkdir -p "$HOME/.local/share/writersworkbench"
python3 -m venv "$HOME/.local/share/writersworkbench/bootstrap"
"$HOME/.local/share/writersworkbench/bootstrap/bin/python" -m pip install uv
"$HOME/.local/share/writersworkbench/bootstrap/bin/uv" venv --python 3.13 --managed-python "$HOME/.local/share/writersworkbench/venv"
"$HOME/.local/share/writersworkbench/bootstrap/bin/uv" pip install --python "$HOME/.local/share/writersworkbench/venv/bin/python" -r requirements-dev.txt
```

Run tests in a subshell that stops on errors and shuts down its test database:

```bash
(
	set -eu
	cd /mnt/c/Users/Owner/WritersWorkbench
	source "$HOME/.local/share/writersworkbench/venv/bin/activate"
	mkdir -p "$HOME/.local/share/writersworkbench/mongodb"
	mongod --dbpath "$HOME/.local/share/writersworkbench/mongodb" --bind_ip 127.0.0.1 --port 27017 --logpath "$HOME/.local/share/writersworkbench/mongodb/mongod.log" --fork
	trap 'mongod --shutdown --dbpath "$HOME/.local/share/writersworkbench/mongodb" >/dev/null 2>&1' EXIT
	export PYTHONPATH="$PWD"
	export LOCAL_MONGO=1 TEST_DB=1 OUR_NAME=WritersWorkbench
	make all_tests
)
```

Port 27017 must be free before starting this dedicated database. If MongoDB fails
to start, inspect `$HOME/.local/share/writersworkbench/mongodb/mongod.log`.

issue-4-web-interface
### Running on Windows

From the Command Prompt, in the repo folder, install the requirements once:

```
pip install -r requirements.txt
```

Then start the web interface with:

```
web.bat
```

It runs on port 8002. Open `http://127.0.0.1:8002/web/` and log in as `editor`
with the password it asks you to choose.


### Author requirements

On an edited volume's or journal issue's **Contributors** page, choose whether each author
must provide a biography, permission to publish, or an address. Click
Choose biography, permission to publish, address, abstract, or keywords when
creating an edited volume at `/web/projects`. To revise the choices in
`/editor`, select the volume and click
**Save requirements** to store the choices. These settings are separate from
whether an author has already submitted each item.
See [project requirement settings](docs/project_requirements.md) for API fields,
compatibility notes and integration instructions.
master

### Deploying to PA

In the future, remember that we have to do both SSH config and an eval if we use
a non-default key name.
Also you must set an API_TOKEN from the PA account interface and put it in your
.bashrc because ssh sessions don't pick it up otherwise.

### Submission progress dashboard

Open **Progress** next to an edited volume or journal issue, or visit
`/web/projects/<project-code>/progress` using the shared editor login.
The dashboard counts each author's main submission plus the supporting
materials currently selected in **Edit requirements**. Optional materials,
referee reports, and the project-level table of contents are excluded from
these per-author totals. Received means saved, not reviewed or approved.

**Show missing items only** hides authors who have submitted everything and
shows links for the outstanding items. The project summary always counts all
authors, even while filtered. Each item links to the existing material editor.
An empty project shows an invitation to add authors, not 100% completion.
Totals come from current `People` / `PersonProject` records and requirements;
there is no separate dashboard table or migration. Changing requirements or
author links changes the totals without deleting manuscripts.

### Chapter uploads (#46)

Open a project's **Materials**, then an author's **Submission** and choose
**Upload chapter**. The contributor editor's document upload uses the same
workflow. Chapters accept `.docx`, `.md`, and UTF-8 `.txt`, up to 10 MB and
100,000 converted characters. Export PDFs to Word or text first. Word conversion
uses the existing Mammoth dependency, also used for table-of-contents uploads.

Every original is preserved under
`instance/projects/<code>/chapters/originals/<person-id>/<upload-id>.<extension>`.
Converted Markdown is committed to a separate local Git repository at
`instance/projects/<code>/chapters/history`, named `<person-id>.md`. Commit
messages identify the corresponding original upload. Git must be installed;
no GitHub credentials or remote are needed. Manuscripts are not pushed into the
application's source repository. Back up this directory along with the database.
The existing text editor is populated with the converted text, and receipt is
marked only after saving. Plain-text edits continue to use the existing Save
behavior; Git revisions are recorded on document upload.

These screens retain the existing shared editor login. Per-author accounts and
permissions remain separate work (#50/#51); this feature does not create them.
