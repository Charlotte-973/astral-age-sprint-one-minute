#!/usr/bin/env python3
"""Astral Age Sprint — make.fun entry.

Copies the rendered keyframe image (keyframes.jpg, sitting next to this
script) into the make.fun output directory as entry.png.
"""

import os
import shutil
import sys


def main():
    output_dir = os.environ.get("MAKEFUN_OUTPUT_DIR")
    if not output_dir:
        print(
            "error: MAKEFUN_OUTPUT_DIR is not set; "
            "cannot determine where to write entry.png",
            file=sys.stderr,
        )
        sys.exit(1)

    here = os.path.dirname(os.path.abspath(__file__))
    source_path = os.path.join(here, "keyframes.jpg")
    dest_path = os.path.join(output_dir, "entry.png")

    shutil.copyfile(source_path, dest_path)
    print(f"Copied {source_path} -> {dest_path}")


if __name__ == "__main__":
    main()
