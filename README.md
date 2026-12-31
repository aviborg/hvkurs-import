# Kurskatalog – import and review

Import course PDFs, review proposed courses and sessions, and stage the
three JSON files used by [hvkurs](https://github.com/aviborg/hvkurs).
See [How the importer works](IMPLEMENTATION.md) for storage, review examples
and [troubleshooting](IMPLEMENTATION.md#troubleshooting).

## Set up once

Clone only this repository. Run these commands in PowerShell from
`hvkurs-import` with Python 3.12. The requirements install `hvkurs_public`
from a pinned GitHub commit. To upgrade that package, update the commit
in [public-requirements.txt](scripts/public-requirements.txt) and reinstall.

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install -r scripts/requirements.txt
```

For PDF imports, set `OPENAI_API_KEY` in your environment or put this line
in a local `.env` file at the repository root, replacing the placeholder.

```dotenv
OPENAI_API_KEY=your-key-here
```

Keep the key private. PDF processing runs locally. The importer sends
extracted text and selected review examples to OpenAI, which can incur
charges. The first run may download local model weights.

## Workspace and website

Leave `HVKURS_SITE` unset for GitHub mode. The importer downloads the
three public JSON files and preview assets together from one commit on
[website main](https://github.com/aviborg/hvkurs/tree/main). It checks
for updates on startup and holds that snapshot for the running server.
Restart to pick up a newer publication. To test access before opening a review,
run these commands after configuring the workspace.

```powershell
python -m scripts.catalog fetch
python -m scripts.validate
```

By default, private files live under the importer root. A new workspace
starts with published facts only. Validated snapshots are cached under
`.cache/hvkurs/` in the workspace. A connectivity failure uses the previous
snapshot with a warning. Set `HVKURS_OFFLINE=1` to skip website requests
after the first fetch. PDF processing can still call OpenAI.

To use a sibling workspace, add the following line to `hvkurs-import/.env`.
The directory should contain `.review`, `reports` and any original PDFs in `input`.

```dotenv
HVKURS_WORKSPACE=../hvkurs-cache
```

This selects the existing workspace, including drafts and staged exports.
Normal startup can synchronize published changes. Keep a private backup and
use only one review server per workspace. The importer loads `.env` from
the importer project, independently of the workspace.

For local website development set `HVKURS_SITE=../hvkurs` in `.env` to
read that checkout directly. To use its Python code too, run
`python -m pip install -e ../hvkurs` after installing the requirements.
Relative paths resolve from the importer root. Shell variables take precedence
over `.env`. Restart the importer after editing the file.

## Import and review

In a new PowerShell window, activate the environment again with
`.\venv\Scripts\Activate.ps1`. **Run the review server to import a PDF.**

```powershell
python -m scripts.review_server
```

1. Open [the local review page](http://127.0.0.1:8765/) if it hasn't opened automatically.
2. Choose **Ladda upp PDF**. Review the courses first, then the sessions.
3. Check **Sparas vid godkännande** before approving. Choose **Slutför dokument**
   when the document is complete. Repeat for the next PDF.

**Granskad katalog** shows completed reviews. Stop the server with Ctrl+C.
Starting it again resumes your local workspace. A new checkout starts from
the three published files in `data/`.

For an existing PDF, **Granska igen** opens saved decisions. **Läs in på nytt**
runs the current extractor again and makes fresh AI requests.
[Compare the review options](IMPLEMENTATION.md#revisiting-a-decision).

## Preview the published site

Open the [public website](https://aviborg.github.io/hvkurs/). The review
server uses the website assets with the local database for its preview.

## Audit and publish

Check the completed local reviews. Stop the [audit server](http://127.0.0.1:8766/)
with Ctrl+C before continuing.

```powershell
python -m scripts.validate --reviewed
python -m scripts.catalog audit --serve
```

Stage all three files and [preview the proposed publication](http://127.0.0.1:8000/).

```powershell
python -m scripts.catalog export
python -m scripts.catalog preview
```

Stop the preview with Ctrl+C. Export and preview stay local. For a GitHub
submission, provide `GH_TOKEN` or `GITHUB_TOKEN` with Contents and Pull requests
write access on `aviborg/hvkurs`. Run the following only when ready to submit.

```powershell
python -m scripts.catalog pr
```

This checks the revision, file hashes and published baseline, then pushes
only the three staged JSON files to a new branch and opens a pull request.
Review and merge it on GitHub. Restart the review server after merge to
synchronize. If the catalog changed, resolve conflicts and export again.
Only use `pr --replace` for an intentional full replacement from an empty workspace.

In local checkout mode, use `python -m scripts.catalog publish` instead.
It replaces the three local website files after validation. Inspect the diff,
commit and open a pull request from that checkout yourself.

Keep PDFs, review files, staging reports and credentials private.

## Tests

```powershell
python -m unittest discover -s tests -v
```

The tests use temporary workspaces and synthetic fixtures. Node.js is used
for the website report compatibility test.

See [working on another computer](IMPLEMENTATION.md#continue-on-another-computer),
[backups](IMPLEMENTATION.md#backups-and-recovery) and
[historical evaluation](IMPLEMENTATION.md#historical-evaluation).

For earlier importer history see [hvkurs before the split](https://github.com/aviborg/hvkurs/tree/d22f2112dbf5972a66ae849a6ae6fc2eab3f0416).
