#!/usr/bin/env python3
import os
import sys
import hashlib
import argparse
import shutil
import msvcrt
import itertools
import time

# ANSI color codes for premium CLI styling
COLOR_GREEN = "\033[92m"
COLOR_RED = "\033[91m"
COLOR_YELLOW = "\033[93m"
COLOR_CYAN = "\033[96m"
COLOR_BOLD = "\033[1m"
COLOR_RESET = "\033[0m"

# Files to ignore during scanning
IGNORED_FILES = {
    "desktop.ini",
    ".DS_Store",
    "Thumbs.db"
}

# # Directories to completely ignore (along with all their contents)
IGNORED_DIRS = {
}

def get_colored_text(text, color_code):
    """Wraps text with ANSI color codes if outputting to a TTY."""
    if sys.stdout.isatty():
        return f"{color_code}{text}{COLOR_RESET}"
    return text

def calculate_sha256(file_path):
    """Calculates the SHA-256 hash of a file, reading in 1MB chunks."""
    sha256 = hashlib.sha256()
    try:
        # Increased buffer size to 1MB for better I/O throughput
        with open(file_path, "rb") as f:
            while chunk := f.read(1048576):
                sha256.update(chunk)
        return sha256.hexdigest()
    except (OSError, IOError) as e:
        print(get_colored_text(f"Error reading file {file_path}: {e}", COLOR_RED), file=sys.stderr)
        return None

def calculate_partial_hash(file_path):
    """Calculates a SHA-256 hash of only the first 128KB of a file."""
    sha256 = hashlib.sha256()
    try:
        with open(file_path, "rb") as f:
            chunk = f.read(131072) # 128 KB
            sha256.update(chunk)
        return sha256.hexdigest()
    except (OSError, IOError):
        return None

def ensure_hash(meta_item, partial=False):
    """Calculates and caches the hash (partial or full) for a metadata item."""
    if partial:
        if meta_item['partial_hash'] is None:
            meta_item['partial_hash'] = calculate_partial_hash(meta_item['abs_path'])
        return meta_item['partial_hash']
    else:
        if meta_item['hash'] is None:
            meta_item['hash'] = calculate_sha256(meta_item['abs_path'])
        return meta_item['hash']

def scan_directory(dir_path, label=""):
    """Fast scan using os.scandir to collect metadata (size) and track directories."""
    files_metadata = {}
    all_files = []
    all_dirs = set()
    
    # Spinner for visual feedback during directory traversal
    spinner = itertools.cycle(['⠋', '⠙', '⠹', '⠸', '⠼', '⠴', '⠦', '⠧', '⠇', '⠏'])
    files_discovered = 0
    
    # Recursive scan using os.scandir for better performance
    def _recursive_scan(current_dir):
        nonlocal files_discovered
        try:
            with os.scandir(current_dir) as it:
                for entry in it:
                    # Show spinner animation every 200 files to reduce I/O overhead
                    if sys.stdout.isatty() and files_discovered % 200 == 0:
                        sys.stdout.write(f"\r{get_colored_text(f'[{label or os.path.basename(dir_path)}]', COLOR_CYAN)} Scanning directories... {next(spinner)}\033[K")
                        sys.stdout.flush()
                    
                    if entry.is_file():
                        if entry.name in IGNORED_FILES:
                            continue
                        all_files.append(entry.path)
                        files_discovered += 1
                    elif entry.is_dir() and not entry.is_symlink():
                        # Skip ignored directories
                        if entry.name in IGNORED_DIRS:
                            continue
                        # Track directory relative path
                        rel_dir = os.path.relpath(entry.path, dir_path)
                        all_dirs.add(rel_dir)
                        _recursive_scan(entry.path)
        except OSError as e:
            print(get_colored_text(f"Error scanning {current_dir}: {e}", COLOR_RED), file=sys.stderr)

    start_scan_time = time.time()
    _recursive_scan(dir_path)

    elapsed_scan_time = time.time() - start_scan_time
    print(f"Scanning completed in {elapsed_scan_time:.2f} seconds.")
    
    if sys.stdout.isatty():
        sys.stdout.write("\r\033[K")  # Clear spinner line
    
    start_index_time = time.time()
    
    total_files = len(all_files)
    for i, abs_path in enumerate(all_files, 1):
        rel_path = os.path.relpath(abs_path, dir_path)
        
        if sys.stdout.isatty():
            # Show indexing progress
            sys.stdout.write(f"\r{get_colored_text(f'[{os.path.basename(dir_path) or dir_path}]', COLOR_CYAN)} Indexing: {i}/{total_files} files...\033[K")
            sys.stdout.flush()
        
        try:
            stat = os.stat(abs_path)
            files_metadata[rel_path] = {
                'abs_path': abs_path,
                'size': stat.st_size,
                'mtime': stat.st_mtime,
                'hash': None,
                'partial_hash': None
            }
        except OSError:
            continue
            
    if sys.stdout.isatty():
        sys.stdout.write("\r\033[K") # Clear progress line

    elapsed_index_time = time.time() - start_index_time
    
    prefix = get_colored_text(f"[{label}] ", COLOR_CYAN) if label else ""
    print(f"{prefix}Indexed {total_files} files in {elapsed_index_time:.2f} seconds.")
    
    return files_metadata, all_dirs

def compare_directories(dir_a, dir_b, deep_check=False):
    """Compares files in dir_a and dir_b using metadata and partial/full hashing."""
    print(get_colored_text(f"Scanning folders (Deep Check: {'ON' if deep_check else 'OFF'})... Please wait.", COLOR_CYAN))
    
    meta_a, dirs_a = scan_directory(dir_a, dir_a)
    meta_b, dirs_b = scan_directory(dir_b, dir_b)
    
    rel_paths_a = set(meta_a.keys())
    rel_paths_b = set(meta_b.keys())
    
    # Find directories that have no files (empty directories)
    dirs_only_in_a = dirs_a - dirs_b
    dirs_only_in_b = dirs_b - dirs_a
    
    # Find directories that contain no files (only empty ones)
    empty_dirs_only_in_a = []
    empty_dirs_only_in_b = []
    
    # Check if directories in dirs_only_in_a have any files in their subtree
    for rel_dir in dirs_only_in_a:
        has_files = any(rel_path == rel_dir or rel_path.startswith(rel_dir + os.sep) for rel_path in rel_paths_a)
        if not has_files:
            empty_dirs_only_in_a.append(rel_dir)
    
    # Check if directories in dirs_only_in_b have any files in their subtree
    for rel_dir in dirs_only_in_b:
        has_files = any(rel_path == rel_dir or rel_path.startswith(rel_dir + os.sep) for rel_path in rel_paths_b)
        if not has_files:
            empty_dirs_only_in_b.append(rel_dir)
    
    # Group Folder B by size for O(1) lookup of potential matches for Folder A files
    size_map_b = {}
    for rel_path, meta in meta_b.items():
        if meta['size'] > 0:
            size_map_b.setdefault(meta['size'], []).append(rel_path)
            
    # Group Folder A by size for O(1) lookup of potential matches for Folder B files
    size_map_a = {}
    for rel_path, meta in meta_a.items():
        if meta['size'] > 0:
            size_map_a.setdefault(meta['size'], []).append(rel_path)

    exact_matches = []
    different_content = []
    same_content_diff_names = []  # List of tuples: (rel_path, origin, matching_paths_in_other)
    only_in_a = []
    only_in_b = []

    # Define sets for comparison
    common_paths = rel_paths_a & rel_paths_b
    paths_only_a = rel_paths_a - rel_paths_b
    paths_only_b = rel_paths_b - rel_paths_a

    # Calculate total steps for progress reporting
    total_compare_steps = len(common_paths) + len(paths_only_a) + len(paths_only_b)
    current_step = 0

    # 1. Check files that have the same relative path
    for rel_path in common_paths:
        current_step += 1
        if sys.stdout.isatty():
            sys.stdout.write(f"\r{get_colored_text('[Comparison]', COLOR_CYAN)} Processing: {current_step}/{total_compare_steps} files...\033[K")
            sys.stdout.flush()
            
        file_a = meta_a[rel_path]
        file_b = meta_b[rel_path]
        
        # Level 1: Size check
        if file_a['size'] != file_b['size']:
            different_content.append((rel_path, file_a, file_b))
            continue

        # Level 2: Metadata check (mtime) - If same size and same mtime, assume match unless deep_check
        if not deep_check and file_a['mtime'] == file_b['mtime']:
            exact_matches.append(rel_path)
            continue

        # Level 3: Partial Hash check
        if ensure_hash(file_a, partial=True) == ensure_hash(file_b, partial=True):
            if not deep_check:
                exact_matches.append(rel_path)
            else:
                # Level 4: Full Hash (Deep Check)
                if ensure_hash(file_a) == ensure_hash(file_b):
                    exact_matches.append(rel_path)
                else:
                    different_content.append((rel_path, file_a, file_b))
        else:
            different_content.append((rel_path, file_a, file_b))

    # 2. Check files that exist only in Folder A (Rename detection)
    for rel_path in paths_only_a:
        current_step += 1
        if sys.stdout.isatty():
            sys.stdout.write(f"\r{get_colored_text('[Comparison]', COLOR_CYAN)} Processing: {current_step}/{total_compare_steps} files...\033[K")
            sys.stdout.flush()
            
        file_a = meta_a[rel_path]
        found_match = False
        if file_a['size'] > 0:
            potential_matches = size_map_b.get(file_a['size'], [])
            for b_rel_path in potential_matches:
                # For renames, we always do at least a partial hash
                if ensure_hash(file_a, partial=True) == ensure_hash(meta_b[b_rel_path], partial=True):
                    if not deep_check or ensure_hash(file_a) == ensure_hash(meta_b[b_rel_path]):
                        same_content_diff_names.append((rel_path, 'A', [b_rel_path]))
                        found_match = True
                        break
        
        if not found_match:
            only_in_a.append((rel_path, file_a))

    # 3. Check files that exist only in Folder B (Rename detection)
    for rel_path in paths_only_b:
        current_step += 1
        if sys.stdout.isatty():
            sys.stdout.write(f"\r{get_colored_text('[Comparison]', COLOR_CYAN)} Processing: {current_step}/{total_compare_steps} files...\033[K")
            sys.stdout.flush()
            
        file_b = meta_b[rel_path]
        found_match = False
        if file_b['size'] > 0:
            potential_matches = size_map_a.get(file_b['size'], [])
            for a_rel_path in potential_matches:
                if ensure_hash(file_b, partial=True) == ensure_hash(meta_a[a_rel_path], partial=True):
                    if not deep_check or ensure_hash(file_b) == ensure_hash(meta_a[a_rel_path]):
                        same_content_diff_names.append((rel_path, 'B', [a_rel_path]))
                        found_match = True
                        break
        
        if not found_match:
            only_in_b.append((rel_path, file_b))

    if sys.stdout.isatty():
        sys.stdout.write("\r\033[K") # Clear progress line

    # Print results
    print("\n" + "=" * 60)
    print(get_colored_text(" COMPARISON REPORT", COLOR_BOLD + COLOR_CYAN))
    print("=" * 60)
    print(f"Folder A: {dir_a}")
    print(f"Folder B: {dir_b}\n")

    # Summary counts
    print(f"Total files in Folder A: {len(meta_a)}")
    print(f"Total files in Folder B: {len(meta_b)}")
    print(f"Exact matching files:  {len(exact_matches)}")
    print("-" * 60)

    has_diffs = False

    # 1. Print Different Content (Same Name/Path)
    if different_content:
        has_diffs = True
        print(get_colored_text("\n[!] Files with same path but DIFFERENT content / size:", COLOR_RED + COLOR_BOLD))
        for rel_path, file_a, file_b in different_content:
            print(f"  • {get_colored_text(rel_path, COLOR_BOLD)}")
            h_a = file_a['hash'] or file_a['partial_hash'] or "N/A"
            h_b = file_b['hash'] or file_b['partial_hash'] or "N/A"
            print(f"    - Folder A: {file_a['abs_path']} (size={file_a['size']}, hash={h_a[:10]}...)")
            print(f"    - Folder B: {file_b['abs_path']} (size={file_b['size']}, hash={h_b[:10]}...)")

    # 2. Print Same Content but Different Name
    if same_content_diff_names:
        has_diffs = True
        print(get_colored_text("\n[~] Files with SAME content & size, but DIFFERENT names / paths:", COLOR_YELLOW + COLOR_BOLD))
        
        content_groups = {}
        for rel_path, origin, matching_paths in same_content_diff_names:
            file_info = meta_a[rel_path] if origin == 'A' else meta_b[rel_path]
            h = file_info['hash'] or file_info['partial_hash']
            key = (file_info['size'], h)
            if key not in content_groups:
                content_groups[key] = {'A': set(), 'B': set()}
            
            if origin == 'A':
                content_groups[key]['A'].add(meta_a[rel_path]['abs_path'])
                for m in matching_paths:
                    content_groups[key]['B'].add(meta_b[m]['abs_path'])
            else:
                content_groups[key]['B'].add(meta_b[rel_path]['abs_path'])
                for m in matching_paths:
                    content_groups[key]['A'].add(meta_a[m]['abs_path'])

        for (size, file_hash), paths in content_groups.items():
            print(f"  • Content match (size: {size} bytes, hash: {file_hash[:10]}...):")
            for p in sorted(paths['A']):
                print(f"    - In A: {get_colored_text(p, COLOR_BOLD)}")
            for p in sorted(paths['B']):
                print(f"    - In B: {get_colored_text(p, COLOR_BOLD)}")

    # 3. Print Only in Folder A
    if only_in_a:
        has_diffs = True
        print(get_colored_text("\n[-] Files only in Folder A (no matching name or content in B):", COLOR_RED))
        for rel_path, file_info in only_in_a:
            print(f"  • {get_colored_text(file_info['abs_path'], COLOR_BOLD)} (size: {file_info['size']} bytes)")

    # 4. Print Only in Folder B
    if only_in_b:
        has_diffs = True
        print(get_colored_text("\n[+] Files only in Folder B (no matching name or content in A):", COLOR_GREEN))
        for rel_path, file_info in only_in_b:
            print(f"  • {get_colored_text(file_info['abs_path'], COLOR_BOLD)} (size: {file_info['size']} bytes)")

    # 5. Print Empty Directories only in Folder A
    if empty_dirs_only_in_a:
        has_diffs = True
        print(get_colored_text("\n[-] Empty directories only in Folder A:", COLOR_RED + COLOR_BOLD))
        for rel_dir in sorted(empty_dirs_only_in_a):
            print(f"  • {get_colored_text(os.path.join(dir_a, rel_dir), COLOR_BOLD)}")

    # 6. Print Empty Directories only in Folder B
    if empty_dirs_only_in_b:
        has_diffs = True
        print(get_colored_text("\n[+] Empty directories only in Folder B:", COLOR_GREEN + COLOR_BOLD))
        for rel_dir in sorted(empty_dirs_only_in_b):
            print(f"  • {get_colored_text(os.path.join(dir_b, rel_dir), COLOR_BOLD)}")

    if not has_diffs:
        print(get_colored_text("\n✔ Success! Both folders are completely identical.", COLOR_GREEN + COLOR_BOLD))
    else:
        print(get_colored_text("\nComparison completed with differences found.", COLOR_YELLOW))
    
    return only_in_a, only_in_b, different_content, empty_dirs_only_in_a, empty_dirs_only_in_b

def get_choice(prompt, options, default_index=0):
    """
    Asks a question with multiple options using Up/Down arrow keys for selection.
    Returns the index of the selected option.
    """
    current_index = default_index
    num_options = len(options)
    
    # Print the prompt once
    print(prompt)
    
    # Hide cursor
    sys.stdout.write("\033[?25l")
    sys.stdout.flush()
    
    try:
        while True:
            # Print each option
            for i, opt in enumerate(options):
                check = "[x]" if i == current_index else "[ ]"
                line = f"{opt} {check}"
                if i == current_index:
                    # Highlight selected option (using Cyan for generic choice)
                    line = get_colored_text(line, COLOR_CYAN + COLOR_BOLD)
                sys.stdout.write(f"\r{line}\033[K\n")
            
            sys.stdout.flush()
            
            # Get keypress
            key = msvcrt.getch()
            
            # Handle Ctrl+C (b'\x03')
            if key == b'\x03':
                raise KeyboardInterrupt
            
            # Move cursor back up num_options lines to overwrite next time
            sys.stdout.write(f"\033[{num_options}A")
            
            if key == b'\r':  # Enter
                # Move to the end of the block
                sys.stdout.write(f"\033[{num_options}B\n")
                return current_index
            elif key in (b'\xe0', b'\x00'):  # Arrow key prefix
                arrow = msvcrt.getch()
                if arrow == b'H':  # Up arrow
                    current_index = (current_index - 1) % num_options
                elif arrow == b'P':  # Down arrow
                    current_index = (current_index + 1) % num_options
    finally:
        # Show cursor again
        sys.stdout.write("\033[?25h")
        sys.stdout.flush()

def copy_files_interactively(files_list, src_root, dest_root, direction_label, is_overwrite=False):
    """Goes through files and asks user to copy them."""
    if not files_list:
        print(get_colored_text(f"\nNo files to process in direction: {direction_label}", COLOR_CYAN))
        return

    print(get_colored_text(f"\n>>> Starting interactive {'overwrite' if is_overwrite else 'sync'}: {direction_label}", COLOR_BOLD + COLOR_CYAN))
    
    skipped_folders = set()
    
    for item in files_list:
        if is_overwrite:
            rel_path, _, _ = item
        else:
            rel_path, _ = item
            
        # Check if this file is in a folder we decided to skip
        parent_dir = os.path.dirname(rel_path)
        if any(parent_dir == skipped or parent_dir.startswith(skipped + os.sep) for skipped in skipped_folders):
            continue

        src_path = os.path.join(src_root, rel_path)
        dest_path = os.path.join(dest_root, rel_path)
        
        prompt = f"File: {get_colored_text(rel_path, COLOR_BOLD)}\nFrom: {src_path}\nTo:   {dest_path}"
        
        if is_overwrite:
            prompt += get_colored_text("\nWARNING: File exists in destination and will be OVERWRITTEN.", COLOR_RED + COLOR_BOLD)
            options = ["Overwrite file", "Skip file"]
        else:
            options = [
                "Copy file",
                "Skip file",
                "Delete file (source)",
                "Skip remaining files in this folder"
            ]
            
        choice_idx = get_choice(prompt, options)
        choice = options[choice_idx]
        
        if choice in ("Copy file", "Overwrite file"):
            os.makedirs(os.path.dirname(dest_path), exist_ok=True)
            try:
                shutil.copy2(src_path, dest_path)
                print(get_colored_text(f"  ✔ Successfully {'overwritten' if is_overwrite else 'copied'}.", COLOR_GREEN))
            except Exception as e:
                print(get_colored_text(f"  ✘ Error: {e}", COLOR_RED))
                
        elif choice == "Delete file (source)":
            confirm_prompt = get_colored_text(f"CONFIRM: Delete {src_path}?", COLOR_RED + COLOR_BOLD)
            if get_choice(confirm_prompt, ["No, keep it", "Yes, delete it"], default_index=0) == 1:
                try:
                    os.remove(src_path)
                    print(get_colored_text("  ✔ File deleted.", COLOR_GREEN))
                except Exception as e:
                    print(get_colored_text(f"  ✘ Error deleting: {e}", COLOR_RED))
            else:
                print(get_colored_text("  Deletion cancelled.", COLOR_YELLOW))
                
        elif choice == "Skip remaining files in this folder":
            skipped_folders.add(parent_dir)
            print(get_colored_text(f"  Skipping remaining files in {parent_dir or 'root'}.", COLOR_YELLOW))
            
        else: # Skip file
            print(get_colored_text("  Skipped.", COLOR_YELLOW))

def main():
    parser = argparse.ArgumentParser(
        description="Recursively compare two folders using metadata and hashing (SHA-256)."
    )
    parser.add_argument("folder_a", help="Path to the first folder (Folder A)")
    parser.add_argument("folder_b", help="Path to the second folder (Folder B)")
    parser.add_argument(
        "--deep", 
        action="store_true", 
        help="Perform full file hashing even if metadata and partial hashes match (slower but 100%% accurate)."
    )
    
    args = parser.parse_args()
    
    dir_a = os.path.abspath(args.folder_a)
    dir_b = os.path.abspath(args.folder_b)
    
    if not os.path.isdir(dir_a):
        print(get_colored_text(f"Error: {dir_a} is not a valid directory.", COLOR_RED), file=sys.stderr)
        sys.exit(1)
        
    if not os.path.isdir(dir_b):
        print(get_colored_text(f"Error: {dir_b} is not a valid directory.", COLOR_RED), file=sys.stderr)
        sys.exit(1)
        
    if dir_a == dir_b:
        print(get_colored_text("Error: Cannot compare a directory to itself.", COLOR_RED), file=sys.stderr)
        sys.exit(1)
        
    try:
        only_in_a, only_in_b, different_content, empty_dirs_a, empty_dirs_b = compare_directories(dir_a, dir_b, deep_check=args.deep)
        
        # Start interactive copying
        if only_in_a or only_in_b or different_content or empty_dirs_a or empty_dirs_b:
            # 0. Handle empty directories first
            if empty_dirs_a:
                print(get_colored_text("\n" + "="*60, COLOR_CYAN))
                print(get_colored_text("Creating missing empty directories in Folder B", COLOR_BOLD + COLOR_CYAN))
                print(get_colored_text("="*60, COLOR_CYAN))
                for rel_dir in sorted(empty_dirs_a):
                    dest_path = os.path.join(dir_b, rel_dir)
                    src_path = os.path.join(dir_a, rel_dir)
                    prompt = f"Directory: {get_colored_text(rel_dir, COLOR_BOLD)}\nFrom: {src_path}\nTo:   {dest_path}"
                    options = [
                        "Create directory in destination",
                        "Delete source directory",
                        "Skip directory"
                    ]
                    choice_idx = get_choice(prompt, options)
                    choice = options[choice_idx]
                    
                    if choice == "Create directory in destination":
                        try:
                            os.makedirs(dest_path, exist_ok=True)
                            print(get_colored_text("  ✔ Directory created.", COLOR_GREEN))
                        except Exception as e:
                            print(get_colored_text(f"  ✘ Error: {e}", COLOR_RED))
                    elif choice == "Delete source directory":
                        confirm_prompt = get_colored_text(f"CONFIRM: Delete {src_path}?", COLOR_RED + COLOR_BOLD)
                        if get_choice(confirm_prompt, ["No, keep it", "Yes, delete it"], default_index=0) == 1:
                            try:
                                os.rmdir(src_path)
                                print(get_colored_text("  ✔ Directory deleted.", COLOR_GREEN))
                            except Exception as e:
                                print(get_colored_text(f"  ✘ Error deleting: {e}", COLOR_RED))
                        else:
                            print(get_colored_text("  Deletion cancelled.", COLOR_YELLOW))
                    else:
                        print(get_colored_text("  Skipped.", COLOR_YELLOW))
            
            if empty_dirs_b:
                print(get_colored_text("\n" + "="*60, COLOR_CYAN))
                print(get_colored_text("Creating missing empty directories in Folder A", COLOR_BOLD + COLOR_CYAN))
                print(get_colored_text("="*60, COLOR_CYAN))
                for rel_dir in sorted(empty_dirs_b):
                    dest_path = os.path.join(dir_a, rel_dir)
                    src_path = os.path.join(dir_b, rel_dir)
                    prompt = f"Directory: {get_colored_text(rel_dir, COLOR_BOLD)}\nFrom: {src_path}\nTo:   {dest_path}"
                    options = [
                        "Create directory in destination",
                        "Delete source directory",
                        "Skip directory"
                    ]
                    choice_idx = get_choice(prompt, options)
                    choice = options[choice_idx]
                    
                    if choice == "Create directory in destination":
                        try:
                            os.makedirs(dest_path, exist_ok=True)
                            print(get_colored_text("  ✔ Directory created.", COLOR_GREEN))
                        except Exception as e:
                            print(get_colored_text(f"  ✘ Error: {e}", COLOR_RED))
                    elif choice == "Delete source directory":
                        confirm_prompt = get_colored_text(f"CONFIRM: Delete {src_path}?", COLOR_RED + COLOR_BOLD)
                        if get_choice(confirm_prompt, ["No, keep it", "Yes, delete it"], default_index=0) == 1:
                            try:
                                os.rmdir(src_path)
                                print(get_colored_text("  ✔ Directory deleted.", COLOR_GREEN))
                            except Exception as e:
                                print(get_colored_text(f"  ✘ Error deleting: {e}", COLOR_RED))
                        else:
                            print(get_colored_text("  Deletion cancelled.", COLOR_YELLOW))
                    else:
                        print(get_colored_text("  Skipped.", COLOR_YELLOW))
            
            # 1. Folder A to Folder B (New Files)
            copy_files_interactively(only_in_a, dir_a, dir_b, f"{dir_a} -> {dir_b} (New Files from Folder A)")
            
            # 2. Overwrite Folder B files with Folder A versions (Different Content)
            if different_content:
                print(get_colored_text("\n" + "="*60, COLOR_CYAN))
                print(get_colored_text("Checking for files to OVERWRITE in Folder B", COLOR_BOLD + COLOR_CYAN))
                print(get_colored_text("="*60, COLOR_CYAN))
                copy_files_interactively(different_content, dir_a, dir_b, f"{dir_a} -> {dir_b} (Overwrites)", is_overwrite=True)

            # 3. Switch to Folder B to Folder A (New Files only)
            print(get_colored_text("\n" + "="*60, COLOR_CYAN))
            print(get_colored_text("Switching to copy from Folder B to Folder A (New Files Only)", COLOR_BOLD + COLOR_CYAN))
            print(get_colored_text("="*60, COLOR_CYAN))
            
            copy_files_interactively(only_in_b, dir_b, dir_a, f"{dir_b} -> {dir_a} (New Files)")
        
        print(get_colored_text("\nAll tasks completed.", COLOR_GREEN + COLOR_BOLD))
    except KeyboardInterrupt:
        # Ensure cursor is visible again if interrupted during interactive prompt
        sys.stdout.write("\033[?25h")
        print(get_colored_text("\n\n[!] Execution interrupted by user. Exiting...", COLOR_RED + COLOR_BOLD))
        sys.exit(0)

if __name__ == "__main__":
    main()
