import os
import time
from pathlib import Path
from typing import Dict, List, Any, Optional, Set
import config


def is_quarantined(entry_name: str) -> bool:
    """Strictly quarantine any hidden or macOS metadata files (e.g. .DS_Store, ._AppleDouble)."""
    if entry_name in config.QUARANTINE_EXACT_NAMES:
        return True
    if any(entry_name.startswith(prefix) for prefix in config.QUARANTINE_PREFIXES):
        return True
    return False


def check_is_top_level_project(dir_path: Path) -> tuple[bool, str]:
    """
    Check if a directory qualifies as a TOP_LEVEL_PROJECT either via:
    1. Standard project markers (.git, package.json, Cargo.toml, etc.)
    2. Dynamic cluster of code/config files.

    Returns: (is_project: bool, reason: str)
    """
    try:
        entries = [e for e in os.listdir(dir_path) if not is_quarantined(e)]
    except (PermissionError, FileNotFoundError):
        return False, "Permission denied"

    # 1. Standard Marker Detection
    for marker in config.PROJECT_MARKERS:
        if marker in entries:
            return True, f"Standard project marker detected: {marker}"
        # Some markers might be directories (like .git) or inside subdirectories (.xcodeproj/.pbxproj)
        if marker == ".pbxproj":
            if any(e.endswith(".xcodeproj") or e.endswith(".xcworkspace") for e in entries):
                return True, "Xcode project marker detected"

    # 2. Dynamic Code File Cluster Heuristic
    code_file_count = 0
    total_files = 0

    try:
        # Shallow check down to 2 levels to detect code density
        for root, dirs, files in os.walk(dir_path):
            # Exclude quarantined dirs
            dirs[:] = [d for d in dirs if not is_quarantined(d) and d != "node_modules" and d != "venv"]
            for f in files:
                if is_quarantined(f):
                    continue
                total_files += 1
                ext = Path(f).suffix.lower()
                if ext in config.CODE_EXTENSIONS:
                    code_file_count += 1
                if code_file_count >= config.CODE_CLUSTER_THRESHOLD:
                    return True, f"Dynamic code cluster detected ({code_file_count}+ code files)"
            # Don't walk too deep for project detection heuristic
            rel_depth = len(Path(root).relative_to(dir_path).parts)
            if rel_depth >= 2:
                dirs.clear()
    except (PermissionError, FileNotFoundError):
        pass

    return False, "Not a project"


def get_file_metadata(file_path: Path, root_path: Path) -> Dict[str, Any]:
    """Gather file stats safely."""
    try:
        stat = file_path.stat()
        size_bytes = stat.st_size
        mtime = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_mtime))
        ctime = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_ctime))
    except Exception:
        size_bytes = 0
        mtime = "Unknown"
        ctime = "Unknown"

    rel_path = str(file_path.relative_to(root_path))
    ext = file_path.suffix.lower()

    return {
        "id": rel_path,
        "name": file_path.name,
        "path": str(file_path),
        "rel_path": rel_path,
        "parent_rel": str(file_path.parent.relative_to(root_path)) if file_path.parent != root_path else "",
        "is_project": False,
        "is_dir": False,
        "size_bytes": size_bytes,
        "size_human": format_size(size_bytes),
        "extension": ext,
        "modified_time": mtime,
        "created_time": ctime,
        "oversized": size_bytes > config.MAX_FILE_SIZE_BYTES,
    }


def get_project_metadata(dir_path: Path, root_path: Path, reason: str) -> Dict[str, Any]:
    """Gather project directory stats safely, treating it as an atomic single item."""
    total_size = 0
    file_count = 0
    try:
        stat = dir_path.stat()
        mtime = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_mtime))
        ctime = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_ctime))

        for root, dirs, files in os.walk(dir_path):
            dirs[:] = [d for d in dirs if not is_quarantined(d)]
            for f in files:
                if not is_quarantined(f):
                    file_count += 1
                    try:
                        total_size += (Path(root) / f).stat().st_size
                    except Exception:
                        pass
    except Exception:
        total_size = 0
        file_count = 0
        mtime = "Unknown"
        ctime = "Unknown"

    rel_path = str(dir_path.relative_to(root_path))

    return {
        "id": rel_path,
        "name": dir_path.name,
        "path": str(dir_path),
        "rel_path": rel_path,
        "parent_rel": str(dir_path.parent.relative_to(root_path)) if dir_path.parent != root_path else "",
        "is_project": True,
        "is_dir": True,
        "project_reason": reason,
        "file_count": file_count,
        "size_bytes": total_size,
        "size_human": format_size(total_size),
        "extension": "",
        "modified_time": mtime,
        "created_time": ctime,
        "oversized": False,
    }


def format_size(bytes_val: int) -> str:
    """Format bytes into readable string."""
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if bytes_val < 1024.0:
            return f"{bytes_val:.1f} {unit}"
        bytes_val /= 1024.0
    return f"{bytes_val:.1f} PB"


class ContextAwareIndexer:
    def __init__(self, root_dir: str):
        self.root_path = Path(root_dir).resolve()
        self.items: List[Dict[str, Any]] = []
        self.tree: Dict[str, Any] = {}
        self.stats = {
            "total_scanned_files": 0,
            "total_projects": 0,
            "quarantined_count": 0,
            "total_size_bytes": 0,
        }

    def scan(self) -> Dict[str, Any]:
        """
        Recursively scans directory:
        - Quarantines hidden/AppleDouble files
        - Identifies TOP_LEVEL_PROJECTs and freezes internal contents
        - Generates item list and hierarchical JSON tree
        """
        self.items = []
        self.stats = {
            "total_scanned_files": 0,
            "total_projects": 0,
            "quarantined_count": 0,
            "total_size_bytes": 0,
        }

        if not self.root_path.exists() or not self.root_path.is_dir():
            raise ValueError(f"Directory does not exist or is not a directory: {self.root_path}")

        self.tree = self._build_tree_and_items(self.root_path)
        return {
            "root": str(self.root_path),
            "items_count": len(self.items),
            "stats": self.stats,
            "tree": self.tree,
            "items": self.items,
        }

    def _build_tree_and_items(self, current_dir: Path) -> Dict[str, Any]:
        """Recursive helper to build tree node and register atomic items."""
        node = {
            "name": current_dir.name,
            "path": str(current_dir),
            "rel_path": str(current_dir.relative_to(self.root_path)) if current_dir != self.root_path else "",
            "is_dir": True,
            "children": [],
        }

        try:
            entries = os.listdir(current_dir)
        except (PermissionError, FileNotFoundError):
            return node

        # Check if current_dir itself is a TOP_LEVEL_PROJECT (unless it's the root itself)
        if current_dir != self.root_path:
            is_project, reason = check_is_top_level_project(current_dir)
            if is_project:
                self.stats["total_projects"] += 1
                proj_meta = get_project_metadata(current_dir, self.root_path, reason)
                self.items.append(proj_meta)
                node["is_project"] = True
                node["project_reason"] = reason
                node["size_human"] = proj_meta["size_human"]
                # CRITICAL RULE: The AI can only suggest rename for TOP_LEVEL_PROJECT itself.
                # Do NOT descend further into its contents!
                return node

        # Separate into dirs and files
        dirs = []
        files = []
        for e in entries:
            if is_quarantined(e):
                self.stats["quarantined_count"] += 1
                continue
            full_path = current_dir / e
            if full_path.is_dir():
                dirs.append(full_path)
            elif full_path.is_file():
                files.append(full_path)

        # Sort alphabetically
        dirs.sort(key=lambda p: p.name.lower())
        files.sort(key=lambda p: p.name.lower())

        # Process directories
        for d in dirs:
            child_node = self._build_tree_and_items(d)
            node["children"].append(child_node)

        # Process individual files
        for f in files:
            file_meta = get_file_metadata(f, self.root_path)
            self.items.append(file_meta)
            self.stats["total_scanned_files"] += 1
            self.stats["total_size_bytes"] += file_meta["size_bytes"]
            node["children"].append({
                "name": f.name,
                "path": str(f),
                "rel_path": file_meta["rel_path"],
                "is_dir": False,
                "size_human": file_meta["size_human"],
                "oversized": file_meta["oversized"],
            })

        return node

    def get_tree_summary(self, max_items: int = 80) -> str:
        """
        Creates a condensed textual representation of the tree structure
        to feed to the LLM for macro-structure suggestion.
        """
        lines = []
        for item in self.items[:max_items]:
            flag = "[PROJECT]" if item.get("is_project") else "[FILE]"
            lines.append(f"{flag} {item['rel_path']} ({item['size_human']})")

        if len(self.items) > max_items:
            lines.append(f"... and {len(self.items) - max_items} more items.")
        return "\n".join(lines)
