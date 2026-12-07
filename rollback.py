#!/usr/bin/env python3
"""
Rollback Engine for AI-Powered Local File Organizer.
Reverses batch file moves using rollback.json.
Can be executed as a standalone CLI script or imported by server.py.
"""

import argparse
import json
import logging
import os
import shutil
import sys
from pathlib import Path
from typing import Dict, Any, List

import config

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("rollback")


def perform_rollback(rollback_path: Path = config.ROLLBACK_FILE, dry_run: bool = False) -> Dict[str, Any]:
    """
    Reads rollback.json and moves every file from new_path back to old_path.
    Cleans up empty directories that were created.
    """
    if not rollback_path.exists():
        msg = f"Rollback file not found at {rollback_path}"
        logger.error(msg)
        return {"success": False, "message": msg, "restored_count": 0, "errors": [msg]}

    try:
        with open(rollback_path, "r", encoding="utf-8") as f:
            log_data = json.load(f)
    except Exception as e:
        msg = f"Failed to read rollback file: {e}"
        logger.error(msg)
        return {"success": False, "message": msg, "restored_count": 0, "errors": [msg]}

    moves: List[Dict[str, Any]] = log_data.get("moves", [])
    if not moves:
        return {"success": True, "message": "No moves recorded in rollback log.", "restored_count": 0, "errors": []}

    restored = 0
    errors = []
    created_dirs_to_check = set()

    # Reverse in opposite order of moves
    for entry in reversed(moves):
        new_path = Path(entry["new_path"])
        old_path = Path(entry["old_path"])

        if not new_path.exists():
            err = f"Cannot restore: {new_path} does not exist."
            logger.warning(err)
            errors.append(err)
            continue

        if old_path.exists():
            err = f"Conflict: Target old path already exists: {old_path}. Cannot overwrite."
            logger.error(err)
            errors.append(err)
            continue

        if dry_run:
            logger.info(f"[DRY RUN] Would move: {new_path} -> {old_path}")
            restored += 1
            continue

        try:
            # Ensure old parent directory exists
            old_path.parent.mkdir(parents=True, exist_ok=True)
            created_dirs_to_check.add(new_path.parent)

            shutil.move(str(new_path), str(old_path))
            logger.info(f"Restored: {new_path.name} -> {old_path}")
            restored += 1
        except Exception as e:
            err = f"Failed restoring {new_path} -> {old_path}: {e}"
            logger.error(err)
            errors.append(err)

    # Clean up empty directories in reverse depth
    if not dry_run:
        for d in sorted(created_dirs_to_check, key=lambda p: len(p.parts), reverse=True):
            try:
                if d.exists() and d.is_dir() and not os.listdir(d):
                    d.rmdir()
                    logger.info(f"Cleaned up empty directory: {d}")
            except Exception:
                pass

    return {
        "success": len(errors) == 0,
        "restored_count": restored,
        "total_moves": len(moves),
        "errors": errors,
        "dry_run": dry_run
    }


def main():
    parser = argparse.ArgumentParser(description="Reverse batch file moves from AI File Organizer")
    parser.add_argument("--file", "-f", type=Path, default=config.ROLLBACK_FILE, help="Path to rollback.json")
    parser.add_argument("--dry-run", "-d", action="store_true", help="Simulate rollback without moving files")
    args = parser.parse_args()

    print("=" * 60)
    print("AI File Organizer — Emergency Rollback Utility")
    print(f"Log file: {args.file}")
    if args.dry_run:
        print("MODE: DRY RUN (no files will be moved)")
    print("=" * 60)

    result = perform_rollback(rollback_path=args.file, dry_run=args.dry_run)
    print("\nRollback Summary:")
    print(f"- Restored items: {result['restored_count']} / {result.get('total_moves', 0)}")
    if result["errors"]:
        print(f"- Errors encountered ({len(result['errors'])}):")
        for err in result["errors"]:
            print(f"  * {err}")
    else:
        print("- All items successfully reverted to original locations!")
    print("=" * 60)


if __name__ == "__main__":
    main()
