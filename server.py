import asyncio
import hashlib
import json
import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Dict, Any, List, Optional
from fastapi import FastAPI, HTTPException, BackgroundTasks, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

import config
from indexer import ContextAwareIndexer
from extractor import ContentExtractor
from ai_engine import LocalAIEngine
from organizer import FileOrganizer
from rollback import perform_rollback

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("server")

app = FastAPI(title="AI-Powered Local File Organizer", version="1.0.0")

# Mount static files
app.mount("/static", StaticFiles(directory=str(config.STATIC_DIR)), name="static")

# Shared singletons
organizer = FileOrganizer()
ai_engine = LocalAIEngine()
current_indexer: Optional[ContextAwareIndexer] = None
indexed_items: List[Dict[str, Any]] = []
indexed_tree: Dict[str, Any] = {}
structure_guide: Dict[str, List[str]] = {}

# In-memory duplicate map: hash -> list of item paths. Built in background after scan.
duplicate_map: Dict[str, List[str]] = {}  # sha256 -> [path1, path2, ...]
duplicate_scan_running: bool = False

# Load structure guide if exists
if config.STRUCTURE_FILE.exists():
    try:
        with open(config.STRUCTURE_FILE, "r", encoding="utf-8") as f:
            structure_guide = json.load(f)
    except Exception:
        pass


# ----------------- Request Models -----------------
class ScanRequest(BaseModel):
    root_dir: str
    target_dir: Optional[str] = None


class MacroSaveRequest(BaseModel):
    structure: Dict[str, List[str]]


class SubfolderSuggestRequest(BaseModel):
    category: str


class AnalyzeItemRequest(BaseModel):
    item_id: str


class StageItemRequest(BaseModel):
    item_id: str
    suggested_name: str
    suggested_folder: str
    keep_original_name: bool = False
    custom_reason: Optional[str] = None


class SkipItemRequest(BaseModel):
    item_id: str


class PreviewRequest(BaseModel):
    path: str


class InlinePreviewRequest(BaseModel):
    path: str


# ----------------- Endpoints -----------------

@app.get("/")
async def root():
    """Serves the 3-pane Dark Mode UI."""
    return FileResponse(config.STATIC_DIR / "index.html")


@app.get("/api/ollama/status")
async def get_ollama_status():
    """Checks local Ollama service connection and installed models."""
    return await ai_engine.check_health()


@app.post("/api/scan")
async def scan_drive(req: ScanRequest, background_tasks: BackgroundTasks):
    """
    Step 1: Context-Aware Indexer.
    Maps directory, quarantines hidden/AppleDouble files, detects TOP_LEVEL_PROJECTs.
    Also collects existing subdirectory names for context-aware AI suggestions,
    and kicks off a background duplicate-content scan.
    """
    global current_indexer, indexed_items, indexed_tree, duplicate_map, duplicate_scan_running

    path = Path(req.root_dir).expanduser().resolve()
    if not path.exists() or not path.is_dir():
        raise HTTPException(status_code=400, detail=f"Directory path does not exist: {req.root_dir}")

    target = Path(req.target_dir).expanduser().resolve() if req.target_dir else path

    # Collect existing top-level subdirectory names for AI context
    try:
        existing_dirs = [
            e for e in os.listdir(path)
            if (path / e).is_dir() and not e.startswith(".")
        ]
    except Exception:
        existing_dirs = []

    try:
        current_indexer = ContextAwareIndexer(str(path))
        current_indexer.existing_dirs = existing_dirs  # attach for use in macro suggest
        scan_data = current_indexer.scan()
        indexed_items = scan_data["items"]
        indexed_tree = scan_data["tree"]

        # Update organizer roots
        organizer.state["source_root"] = str(path)
        organizer.state["target_root"] = str(target)
        organizer.save_state()

        # Reset duplicate map and kick off background content-hash scan
        duplicate_map = {}
        duplicate_scan_running = True
        background_tasks.add_task(_run_duplicate_scan, indexed_items)

        return {
            "success": True,
            "root": str(path),
            "target": str(target),
            "total_items": len(indexed_items),
            "stats": scan_data["stats"],
            "tree": indexed_tree
        }
    except Exception as e:
        logger.error(f"Scan error: {e}")
        raise HTTPException(status_code=500, detail=f"Error indexing directory: {str(e)}")


@app.get("/api/items")
async def get_items():
    """Returns scanned items merged with current virtual staging state."""
    staged_items = organizer.state.get("staged_items", {})
    merged = []

    for it in indexed_items:
        it_copy = dict(it)
        if it["id"] in staged_items:
            it_copy["staged"] = staged_items[it["id"]]
        else:
            it_copy["staged"] = None
        merged.append(it_copy)

    return {
        "items": merged,
        "total": len(merged),
        "source_root": organizer.state.get("source_root", ""),
        "target_root": organizer.state.get("target_root", "")
    }


@app.post("/api/macro/suggest")
async def suggest_macro_categories():
    """
    Step 2.1: Asks local LLM to suggest top-level categories based on the indexed file tree,
    taking the existing directory names into account.
    """
    if not current_indexer or not indexed_items:
        raise HTTPException(status_code=400, detail="Drive has not been indexed yet. Run Step 1 Scan first.")

    summary = current_indexer.get_tree_summary()
    existing_dirs = getattr(current_indexer, "existing_dirs", [])
    categories = await ai_engine.suggest_macro_categories(summary, existing_dirs=existing_dirs)
    return {"categories": categories}


@app.post("/api/macro/subfolders")
async def suggest_subfolders(req: SubfolderSuggestRequest):
    """
    Step 2.3: Suggests subfolders for a specific top-level category based on indexed sample items.
    """
    samples = [item["name"] for item in indexed_items[:50]]
    subfolders = await ai_engine.suggest_subfolders(req.category, samples)
    return {"category": req.category, "subfolders": subfolders}


@app.post("/api/macro/save")
async def save_macro_structure(req: MacroSaveRequest):
    """
    Step 2.2 & 2.4: Saves user-reviewed and finalized macro/micro hierarchy.
    """
    global structure_guide
    structure_guide = req.structure

    try:
        with open(config.STRUCTURE_FILE, "w", encoding="utf-8") as f:
            json.dump(structure_guide, f, indent=2)
    except Exception as e:
        logger.error(f"Failed to save structure file: {e}")

    organizer.state["categories"] = structure_guide
    organizer.save_state()

    return {"success": True, "structure": structure_guide}


@app.get("/api/structure")
async def get_structure():
    """Returns the current macro/micro structure guide."""
    return {"structure": structure_guide}


@app.post("/api/item/analyze")
async def analyze_item(req: AnalyzeItemRequest):
    """
    Step 3: Extracts item content (with 50MB failsafe, image base64, or text token limit)
    and passes context to Ollama for proposed name and folder.
    """
    item = next((i for i in indexed_items if i["id"] == req.item_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found in current index.")

    # 1. Content Extraction
    extraction = ContentExtractor.extract(item)

    # 2. Local AI Suggestion
    ai_suggestion = await ai_engine.analyze_and_suggest_file(item, extraction, structure_guide)

    return {
        "item_id": req.item_id,
        "extraction": {
            "type": extraction.get("extraction_type"),
            "summary": extraction.get("summary"),
            "content_snippet": extraction.get("content_snippet", "")[:1000]  # preview snippet for UI
        },
        "suggestion": ai_suggestion
    }


@app.post("/api/item/stage")
async def stage_item(req: StageItemRequest):
    """
    Step 4: Approves or edits an item's proposed name & destination.
    Applies strict filename sanitization and collision resolution.
    Updates virtual_state.json with autosave.
    """
    item = next((i for i in indexed_items if i["id"] == req.item_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found in current index.")

    # Check "Keep Original Name" feature
    name_to_use = item["name"] if req.keep_original_name else req.suggested_name

    staged = organizer.stage_item(
        item=item,
        suggested_name=name_to_use,
        suggested_folder=req.suggested_folder,
        status="approved",
        custom_reason=req.custom_reason or ("Kept original name" if req.keep_original_name else "")
    )

    return {"success": True, "staged": staged}


@app.post("/api/item/skip")
async def skip_item(req: SkipItemRequest):
    """Skips item from being organized."""
    item = next((i for i in indexed_items if i["id"] == req.item_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found.")

    organizer.state.setdefault("staged_items", {})[req.item_id] = {
        "id": req.item_id,
        "original_path": item["path"],
        "status": "skipped",
        "updated_at": time.time()
    }
    organizer.save_state()
    return {"success": True, "status": "skipped"}


@app.delete("/api/item/unstage/{item_id:path}")
async def unstage_item(item_id: str):
    """
    Removes an item from the virtual staging plan entirely,
    returning it to 'pending' so the user can re-inspect and re-approve it.
    Does NOT touch the file on disk.
    """
    staged = organizer.state.get("staged_items", {})
    if item_id not in staged:
        raise HTTPException(status_code=404, detail="Item not found in staged plan.")
    del staged[item_id]
    organizer.save_state()
    return {"success": True, "unstaged_id": item_id}


@app.post("/api/preview")
async def preview_quicklook(req: PreviewRequest):
    """
    Step 4 Inspector: Triggers Apple Quick Look via native macOS `qlmanage -p <filepath>`.
    Runs asynchronously in background subprocess without blocking the backend.
    Only works when accessing from the same machine as the server (localhost).
    """
    target_path = Path(req.path).resolve()
    if not target_path.exists():
        raise HTTPException(status_code=404, detail=f"File not found: {req.path}")

    try:
        # Launch qlmanage -p non-blocking
        subprocess.Popen(
            ["qlmanage", "-p", str(target_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL
        )
        return {"success": True, "message": f"Quick Look launched for {target_path.name}"}
    except Exception as e:
        logger.error(f"Failed to invoke qlmanage: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to launch Apple Quick Look: {str(e)}")


@app.post("/api/preview/inline")
async def inline_preview(req: InlinePreviewRequest):
    """
    Returns an inline preview of a file for display inside the browser.
    - Images: returned as base64 data-URL
    - PDFs: returned as base64 data-URL (browser renders natively)
    - Text/code: returned as plain text
    Max preview size: 8MB to avoid blocking the browser.
    """
    import base64
    import mimetypes

    target_path = Path(req.path).resolve()
    if not target_path.exists() or not target_path.is_file():
        raise HTTPException(status_code=404, detail=f"File not found: {req.path}")

    size = target_path.stat().st_size
    ext = target_path.suffix.lower()

    # Image types — base64 encode for <img> tag
    image_exts = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".svg"}
    # PDF — base64 for <embed> or <iframe>
    pdf_exts = {".pdf"}
    # Text-renderable types
    text_exts = {
        ".txt", ".md", ".csv", ".json", ".xml", ".yaml", ".yml",
        ".py", ".js", ".ts", ".html", ".css", ".sh", ".zsh", ".bash",
        ".swift", ".kt", ".go", ".rs", ".c", ".cpp", ".h", ".java",
        ".rb", ".php", ".sql", ".toml", ".ini", ".cfg", ".log"
    }

    MAX_BINARY_PREVIEW = 8 * 1024 * 1024  # 8 MB
    MAX_TEXT_PREVIEW = 32 * 1024           # 32 KB of text

    try:
        if ext in image_exts and size <= MAX_BINARY_PREVIEW:
            mime, _ = mimetypes.guess_type(str(target_path))
            mime = mime or "image/png"
            with open(target_path, "rb") as f:
                data = base64.b64encode(f.read()).decode("utf-8")
            return {"type": "image", "mime": mime, "data_url": f"data:{mime};base64,{data}"}

        elif ext in pdf_exts and size <= MAX_BINARY_PREVIEW:
            with open(target_path, "rb") as f:
                data = base64.b64encode(f.read()).decode("utf-8")
            return {"type": "pdf", "mime": "application/pdf", "data_url": f"data:application/pdf;base64,{data}"}

        elif ext in text_exts:
            with open(target_path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read(MAX_TEXT_PREVIEW)
            truncated = target_path.stat().st_size > MAX_TEXT_PREVIEW
            return {"type": "text", "content": content, "truncated": truncated}

        else:
            return {"type": "unsupported", "message": f"No inline preview available for {ext or 'this file type'}. Use Quick Look."}
    except Exception as e:
        logger.error(f"Inline preview error for {target_path}: {e}")
        raise HTTPException(status_code=500, detail=f"Preview failed: {str(e)}")


@app.get("/api/duplicates")
async def get_duplicates():
    """
    Returns the current duplicate-content scan results.
    Groups files that have identical content (by SHA-256 hash), regardless of filename.
    The scan runs automatically in the background after each Scan & Index.
    """
    global duplicate_scan_running
    groups = [paths for paths in duplicate_map.values() if len(paths) > 1]
    return {
        "scanning": duplicate_scan_running,
        "duplicate_groups": groups,
        "total_duplicate_files": sum(len(g) - 1 for g in groups),
        "total_groups": len(groups)
    }


@app.get("/api/item/{item_id}/duplicates")
async def get_item_duplicates(item_id: str):
    """Returns duplicate files for a specific item (matched by content hash)."""
    item = next((i for i in indexed_items if i["id"] == item_id), None)
    if not item:
        raise HTTPException(status_code=404, detail="Item not found.")
    item_path = item["path"]
    for paths in duplicate_map.values():
        if item_path in paths and len(paths) > 1:
            return {"has_duplicates": True, "duplicate_paths": [p for p in paths if p != item_path]}
    return {"has_duplicates": False, "duplicate_paths": []}


def _hash_file(path: str, chunk_size: int = 65536) -> Optional[str]:
    """Compute SHA-256 hash of a file efficiently in chunks."""
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


async def _run_duplicate_scan(items: List[Dict[str, Any]]):
    """
    Background task: computes SHA-256 of every non-oversized file and groups duplicates.
    Runs asynchronously using asyncio.to_thread so it doesn't block the event loop.
    """
    global duplicate_map, duplicate_scan_running
    logger.info(f"[Duplicates] Background scan started for {len(items)} items.")
    new_map: Dict[str, List[str]] = {}
    for item in items:
        if item.get("is_project") or item.get("oversized"):
            continue
        file_hash = await asyncio.to_thread(_hash_file, item["path"])
        if file_hash:
            new_map.setdefault(file_hash, []).append(item["path"])
    duplicate_map = new_map
    duplicate_scan_running = False
    dup_count = sum(1 for v in new_map.values() if len(v) > 1)
    logger.info(f"[Duplicates] Scan complete. Found {dup_count} duplicate group(s).")


@app.get("/api/virtual-tree")
async def get_virtual_tree():
    """
    Step 4 Left Pane: Live navigable preview of what the finalized file structure will look like.
    """
    return organizer.get_virtual_tree()


@app.get("/api/state")
async def get_state():
    """Returns current virtual_state.json content."""
    return organizer.state


@app.post("/api/state/reset")
async def reset_virtual_state():
    """
    Clears all staged/approved items in virtual_state.json back to empty.
    Allows user to restart organizing from scratch without touching files on disk.
    """
    organizer.reset_staged_items()
    ai_engine.clear_cache()
    return {"success": True, "message": "Virtual staging plan has been reset."}


@app.post("/api/execute")
async def execute_all_moves():
    """
    Step 5: Executes all approved moves via shutil.move and writes rollback.json.
    """
    res = organizer.execute_all()
    return res


@app.post("/api/rollback")
async def rollback_execution():
    """
    Step 5: Reverses batch moves using rollback.json.
    """
    res = perform_rollback()
    return res


if __name__ == "__main__":
    import os
    import uvicorn
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", 8000))
    uvicorn.run("server:app", host=host, port=port, reload=False)
