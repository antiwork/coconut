#!/usr/bin/env python3
"""Remove this project's local service data. The folders of the person's agents stay."""

from __future__ import annotations

import argparse
from pathlib import Path
import shutil


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / ".runtime"
DEPLOYMENT_FILES = {'ssh', 'remote.json', 'iphone.json', 'iphone.lock'}


def stop_for_cleanup() -> Path:
    import host
    host.stop_for_update()
    path, loaded = host.owned_agent()
    if loaded:
        raise SystemExit("Coconuts' LaunchAgent restarted during cleanup. Cleanup kept its files intact.")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--yes", action="store_true", help="Delete the local runtime after stopping its service.")
    parser.add_argument("--builds", action="store_true", help="Also delete local Xcode build output.")
    parser.add_argument("--keep-deployment", action="store_true",
                        help="Keep the old deployment files (ssh, remote.json, iphone.json, iphone.lock) "
                             "while removing local execution and data.")
    args = parser.parse_args()
    if RUNTIME.is_symlink():
        raise SystemExit("The runtime is a symbolic link. Cleanup did not follow it.")
    targets = [RUNTIME]
    if args.keep_deployment:
        targets = [path for path in sorted(RUNTIME.iterdir()) if path.name not in DEPLOYMENT_FILES] if RUNTIME.exists() else []
    if args.builds:
        targets.extend([ROOT / "mac/.build", ROOT / ".build"])
    for target in targets:
        print(f"Remove: {target}")
    if not args.yes:
        print("This preview changed nothing. Add --yes to delete these files.")
        return
    for target in targets:
        if target.is_symlink():
            raise SystemExit(f"Cleanup did not follow a symbolic link: {target}")
    plist = stop_for_cleanup()
    if plist.exists():
        plist.unlink()
    for target in targets:
        if target.is_symlink():
            raise SystemExit(f"Cleanup did not follow a symbolic link: {target}")
        if target.exists():
            if target.is_dir():
                shutil.rmtree(target)
            else:
                target.unlink()
    print("Removed the local Coconuts data. The source files and the folders of your agents remain.")
    if args.keep_deployment:
        print("Kept the old deployment files.")


if __name__ == "__main__":
    main()
