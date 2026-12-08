# Files Organise

A local web app for indexing a chosen folder, reviewing file organisation suggestions, staging changes, and applying approved moves. It includes safeguards for hidden metadata, likely software projects, filename collisions, and rollback of completed moves. Optional local AI suggestions use an Ollama server running on the same computer.

## Project structure

- `server.py` defines the FastAPI endpoints and coordinates indexing, suggestions, review, and execution.
- `indexer.py` scans the selected source tree and creates the in-memory index.
- `extractor.py` reads supported document content within configured limits.
- `ai_engine.py` talks to the configured local Ollama service and supplies fallback behavior.
- `organizer.py` stages and applies reviewed file operations.
- `rollback.py` restores moves recorded in the local rollback log.
- `config.py` contains limits, file type rules, model settings, and runtime state paths.
- `static/` contains the browser interface.

## Requirements

Python 3.10 or newer. Install dependencies with:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

On Windows, activate with `.venv\\Scripts\\activate`.

## Run

From this folder, start the API server:

```bash
uvicorn server:app --host 127.0.0.1 --port 8000
```

Then open <http://127.0.0.1:8000>. Ollama is optional for AI suggestions. By default, the app uses a local Ollama service at `http://localhost:11434`; set `OLLAMA_BASE_URL`, `OLLAMA_MODEL`, or `OLLAMA_FALLBACK_MODEL` to configure it. The app sends selected filenames and extracted text to that endpoint, so use a trusted local service when working with private files.

## Safety notes

The app can move files in folders you select. Review the staged plan before executing it, and keep a separate backup of important files. The app's state, structure guide, and rollback log are stored locally and may include file names or full paths. Do not publish those generated JSON files or scan data. Keep the AI endpoint local when processing private files.

## Credits

Designed by Shravan Sundar, who created the system architecture. AI assisted with coding.
