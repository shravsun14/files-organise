import json
import logging
import os
import re
import shutil
import time
from pathlib import Path
from typing import Dict, Any, List, Optional, Set
import config

logger = logging.getLogger("organizer")


class FileOrganizer:
    """Handles filename sanitization, collision resolution, virtual staging, and execution."""

    def __init__(self, state_file: Path = config.VIRTUAL_STATE_FILE):
        self.state_file = state_file
        self.state: Dict[str, Any] = self._load_state()

    def _load_state(self) -> Dict[str, Any]:
        """Loads virtual_state.json if present, or initializes empty state."""
        if self.state_file.exists():
            try:
                with open(self.state_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception as e:
                logger.error(f"Error loading state from {self.state_file}: {e}")

        return {
            "source_root": "",
            "target_root": "",
            "categories": {},
            "staged_items": {},  # key: item_id (rel_path)
            "last_updated": time.time()
        }

    def save_state(self):
        """Autosave virtual state to disk continuously."""
        self.state["last_updated"] = time.time()
        try:
            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump(self.state, f, indent=2)
        except Exception as e:
            logger.error(f"Failed to autosave state to {self.state_file}: {e}")

    def reset_staged_items(self):
        """Clears all staged/approved items back to empty."""
        self.state["staged_items"] = {}
        self.save_state()

    @staticmethod
    def sanitize_filename(filename: str, original_extension: str = "", is_project: bool = False) -> str:
        """
        Safeguard 1: Filename Sanitization.
        Allows A-Z, a-z, 0-9, spaces, hyphens, underscores, apostrophes, and parentheses.
        Preserves Title Case. Keeps extension intact.
        Strips path traversal characters and other unsafe chars.
        """
        if not filename or filename.strip() == "?":
            return "?"

        filename = filename.strip()

        if is_project:
            stem = filename
            ext = ""
        else:
            p = Path(filename)
            ext = p.suffix if p.suffix else original_extension
            stem = p.stem

        # Allow letters, digits, spaces, hyphens, underscores, apostrophes, parentheses, ampersands, dots in stem
        cleaned_stem = re.sub(r"[^A-Za-z0-9\-_\s'\(\)&\.]", "", stem)
        # Collapse multiple spaces
        cleaned_stem = re.sub(r"\s{2,}", " ", cleaned_stem).strip()
        # Remove leading/trailing hyphens or dots
        cleaned_stem = cleaned_stem.strip("-. ")

        if not cleaned_stem:
            cleaned_stem = "untitled"

        return f"{cleaned_stem}{ext}" if ext else cleaned_stem

    @staticmethod
    def sanitize_folder_path(folder_path: str) -> str:
        """Sanitizes category and subfolder path segments. Allows Title Case with spaces."""
        if not folder_path:
            return ""

        # Normalize slashes and strip accidental colons
        folder_path = folder_path.replace(":", "/").replace("\\", "/")
        parts = [p.strip() for p in folder_path.split("/") if p.strip()]
        cleaned_parts = []
        for part in parts:
            # Drop standalone 'General' subfolders
            if part.lower() == "general":
                continue
            # Remove trailing 'General' if AI formatted it as 'Category General'
            part = re.sub(r"\s+general$", "", part, flags=re.IGNORECASE).strip()
            # Allow letters, digits, spaces, hyphens, underscores, ampersands, apostrophes
            cleaned = re.sub(r"[^A-Za-z0-9\-_\s'&]", "", part).strip()
            if cleaned and cleaned.lower() != "general":
                cleaned_parts.append(cleaned)

        return "/".join(cleaned_parts)

    def resolve_collision(
        self,
        target_dir: Path,
        desired_name: str,
        is_project: bool = False,
        item_id: Optional[str] = None,
        source_path: Optional[Path] = None
    ) -> str:
        """
        Safeguard 2: Collision Resolver.
        Checks if proposed_name already exists in destination folder or in the virtual staging plan.
        If so, appends a short iterator (_01, _02, etc.).
        Never allows overwrites.

        Crucial check: If the file already on disk is the exact source file being organized
        (e.g. keeping original name in place or in same subfolder), it is NOT a collision!
        """
        if desired_name == "?":
            return "?"

        if is_project:
            stem = desired_name
            ext = ""
        else:
            p = Path(desired_name)
            stem = p.stem
            ext = p.suffix

        # Gather all currently planned names in the same target folder across virtual state
        planned_names_in_folder: Set[str] = set()
        target_dir_str = str(target_dir)

        for other_id, staged in self.state.get("staged_items", {}).items():
            if other_id == item_id:
                continue
            if staged.get("status") == "approved":
                dest_dir = staged.get("destination_directory")
                if dest_dir and str(Path(dest_dir)) == target_dir_str:
                    planned_names_in_folder.add(staged.get("final_name"))

        candidate = desired_name
        counter = 1

        while True:
            candidate_path = target_dir / candidate
            # Check physical file system AND virtual plan
            exists_on_disk = candidate_path.exists()

            # If the candidate path is the exact source file itself, this is NOT a collision
            if source_path and exists_on_disk:
                try:
                    if candidate_path.resolve() == source_path.resolve():
                        exists_on_disk = False
                except Exception:
                    pass

            exists_in_plan = candidate in planned_names_in_folder

            if not exists_on_disk and not exists_in_plan:
                return candidate

            # Append _01, _02, etc. only for TRUE collisions
            candidate = f"{stem}_{counter:02d}{ext}"
            counter += 1

    def stage_item(
        self,
        item: Dict[str, Any],
        suggested_name: str,
        suggested_folder: str,
        status: str = "approved",
        custom_reason: str = ""
    ) -> Dict[str, Any]:
        """
        Stages an item into the virtual plan with sanitization and collision avoidance.
        """
        source_path = Path(item["path"])
        source_root = Path(self.state.get("source_root") or item.get("root", source_path.parent))
        target_root = Path(self.state.get("target_root") or source_root)

        is_project = item.get("is_project", False)
        ext = item.get("extension", "")

        # 1. Sanitize
        clean_name = self.sanitize_filename(suggested_name, original_extension=ext, is_project=is_project)
        clean_folder = self.sanitize_folder_path(suggested_folder)

        # 2. Resolve destination path and collisions (pass source_path to prevent false collision with self)
        dest_dir = (target_root / clean_folder) if clean_folder else target_root
        final_name = self.resolve_collision(
            dest_dir,
            clean_name,
            is_project=is_project,
            item_id=item["id"],
            source_path=source_path
        )
        final_dest_path = dest_dir / final_name

        staged_entry = {
            "id": item["id"],
            "original_path": str(source_path),
            "original_name": item["name"],
            "rel_path": item["rel_path"],
            "is_project": is_project,
            "size_human": item.get("size_human", "0 B"),
            "suggested_name": suggested_name,
            "suggested_folder": suggested_folder,
            "clean_folder": clean_folder,
            "final_name": final_name,
            "destination_directory": str(dest_dir),
            "final_destination_path": str(final_dest_path),
            "status": status,  # "approved", "skipped", "pending"
            "reason": custom_reason or item.get("reasoning", ""),
            "updated_at": time.time()
        }

        self.state.setdefault("staged_items", {})[item["id"]] = staged_entry
        self.save_state()
        return staged_entry

    def get_virtual_tree(self) -> Dict[str, Any]:
        """
        Builds a live, navigable tree representation of the organized file structure
        based on currently approved/staged items.
        """
        root_node = {
            "name": "Organized Root",
            "type": "folder",
            "children": {}
        }

        for item_id, staged in self.state.get("staged_items", {}).items():
            if staged.get("status") != "approved":
                continue

            folder_parts = staged.get("clean_folder", "").split("/")
            curr = root_node
            for part in folder_parts:
                if not part:
                    continue
                if part not in curr["children"]:
                    curr["children"][part] = {
                        "name": part,
                        "type": "folder",
                        "children": {}
                    }
                curr = curr["children"][part]

            item_name = staged.get("final_name")
            curr["children"][item_name] = {
                "name": item_name,
                "type": "project" if staged.get("is_project") else "file",
                "original_path": staged.get("original_path"),
                "size_human": staged.get("size_human"),
                "id": staged.get("id"),
            }

        return self._tree_dict_to_list(root_node)

    def _tree_dict_to_list(self, node: Dict[str, Any]) -> Dict[str, Any]:
        """Helper to convert nested dictionary children to sorted list for frontend rendering."""
        children_dict = node.get("children", {})
        children_list = []
        for name, child in sorted(children_dict.items(), key=lambda x: (x[1]["type"] != "folder", x[0].lower())):
            if child.get("type") == "folder":
                children_list.append(self._tree_dict_to_list(child))
            else:
                children_list.append(child)

        res = dict(node)
        res["children"] = children_list
        return res

    def execute_all(self) -> Dict[str, Any]:
        """
        Step 5.3: Execute All.
        Iterates through approved items in virtual_state.json using shutil.move.
        Simultaneously writes rollback.json mapping new_path back to old_path.
        """
        staged_items = self.state.get("staged_items", {})
        approved = [item for item in staged_items.values() if item.get("status") == "approved"]

        if not approved:
            return {"success": False, "message": "No approved items to execute."}

        executed_actions = []
        errors = []
        rollback_log = {
            "timestamp": time.time(),
            "execution_date": time.strftime("%Y-%m-%d %H:%M:%S"),
            "source_root": self.state.get("source_root"),
            "target_root": self.state.get("target_root"),
            "moves": []  # List of {new_path, old_path, is_project}
        }

        for item in approved:
            old_path = Path(item["original_path"])
            new_path = Path(item["final_destination_path"])

            if not old_path.exists():
                errors.append(f"Source missing: {old_path}")
                continue

            # Ensure destination directory exists
            try:
                # If old_path and new_path are the exact same file (in-place or unchanged)
                if old_path.resolve() == new_path.resolve():
                    item["status"] = "executed"
                    rollback_entry = {
                        "new_path": str(new_path),
                        "old_path": str(old_path),
                        "is_project": item.get("is_project", False),
                        "item_id": item.get("id")
                    }
                    rollback_log["moves"].append(rollback_entry)
                    executed_actions.append(rollback_entry)
                    continue

                new_path.parent.mkdir(parents=True, exist_ok=True)
                # Safeguard against accidental overwrite
                if new_path.exists():
                    errors.append(f"Collision detected on disk for {new_path}. Skipping.")
                    continue

                shutil.move(str(old_path), str(new_path))

                # Record in rollback log
                rollback_entry = {
                    "new_path": str(new_path),
                    "old_path": str(old_path),
                    "is_project": item.get("is_project", False),
                    "item_id": item.get("id")
                }
                rollback_log["moves"].append(rollback_entry)
                executed_actions.append(rollback_entry)

                item["status"] = "executed"

            except Exception as e:
                logger.error(f"Failed to move {old_path} -> {new_path}: {e}")
                errors.append(f"Move error for {item['original_name']}: {str(e)}")

        # Write rollback.json
        try:
            with open(config.ROLLBACK_FILE, "w", encoding="utf-8") as f:
                json.dump(rollback_log, f, indent=2)
        except Exception as e:
            logger.critical(f"CRITICAL: Failed to write rollback log: {e}")

        # Update and save virtual state
        self.save_state()

        return {
            "success": len(executed_actions) > 0,
            "moved_count": len(executed_actions),
            "errors_count": len(errors),
            "errors": errors,
            "rollback_file": str(config.ROLLBACK_FILE)
        }
