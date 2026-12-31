# Kurskatalog – import and review

Import course PDFs, review proposed courses and sessions, and stage the
three JSON files used by [hvkurs](https://github.com/aviborg/hvkurs).
See [How the importer works](IMPLEMENTATION.md) for storage, review examples
and [troubleshooting](IMPLEMENTATION.md#troubleshooting).

## Set up once

Keep the two checkouts side by side as `hvkurs` and `hvkurs-import`.
Use the website revision that includes `hvkurs_public`. The requirements
install that package in editable mode from `../hvkurs` so reviews use the
same models and display rules as the site. Run these commands in PowerShell
from `hvkurs-import` with Python 3.12.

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

By default, the importer keeps private work under this repository and reads
the published catalog and preview assets from `../hvkurs`. Starting the server
with a new workspace creates a new local database from published facts only.

To use a sibling workspace, add the following line to `hvkurs-import/.env`.
The directory should contain `.review`, `reports` and any original PDFs in `input`.

```dotenv
HVKURS_WORKSPACE=../hvkurs-cache
```

This selects the existing workspace, including drafts and staged exports.
Normal startup can synchronize published changes. Keep a private backup and
use only one review server per workspace. The importer loads `.env` from
the importer project, independently of the workspace.

For a different website location set `HVKURS_SITE` to its root and replace
`../hvkurs` in the installation and preview instructions with that path.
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

Follow the [website instructions](https://github.com/aviborg/hvkurs#build-and-preview)
in the website checkout. The review server also serves a local preview using
the website assets and the private review database.

## Audit and publish

Check the completed local reviews. Stop the [audit server](http://127.0.0.1:8766/)
with Ctrl+C before continuing.

```powershell
python -m scripts.validate --reviewed
python -m scripts.catalog audit --serve
```

Stage all three files and [preview the proposed publication](http://127.0.0.1:8000/).

```powershell
$export = python -m scripts.catalog export | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or !$export.directory) { throw "Export failed" }
$staged = $export.directory
Push-Location ../hvkurs
python -m scripts.build_site --data-dir $staged --output "$staged/site"
Pop-Location
python -m http.server 8000 --bind 127.0.0.1 --directory "$staged/site"
```

After reviewing the staged preview, stop the server. Check that the local
website checkout is on the intended branch. Only the following explicit
publish command replaces the local website catalog with the staged files.

```powershell
python -m scripts.catalog publish
python -m scripts.validate
git -C ../hvkurs diff --stat -- data
```

Review the changes to all three JSON files together. Commit them in the
website repository and open a pull request there. Publication does not
commit, push or create a pull request. Never commit PDFs, private workspace
files, reports or credentials.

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
