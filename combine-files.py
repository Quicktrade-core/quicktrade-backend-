# combine_backend.py
import os
import datetime
from pathlib import Path

def combine_backend(output_file="backend_combined.txt"):
    """
    Combines all backend files from specified folders into one text file.
    Skips __pycache__ and migrations folders.
    Shows folder and file names as headers.
    """
    
    # List of folders to process
    FOLDERS_TO_PROCESS = [
        "accounts",
        "config",
        "social",
        "marketplace",
        "user_profiles",
        "transactions",
        "security",
        "core"
    ]
    
    # File extensions to include
    EXTENSIONS = {'.py', '.txt', '.json', '.yaml', '.yml', '.md', '.ini', '.cfg', '.conf', '.toml'}
    
    # Folders to exclude (these will be skipped even if encountered)
    EXCLUDE_FOLDERS = {'__pycache__', 'migrations'}
    
    # Files to exclude
    EXCLUDE_FILES = {output_file, '.DS_Store', 'Thumbs.db', '__init__.py'}
    
    if not os.path.exists('.'):
        print("❌ Error: Current directory does not exist!")
        return
    
    total_files = 0
    processed_folders = set()
    
    print("📁 Scanning backend folders...")
    print("=" * 60)
    
    with open(output_file, 'w', encoding='utf-8', errors='ignore') as outfile:
        # Write header
        outfile.write("=" * 100 + "\n")
        outfile.write(f"BACKEND CODE - COMBINED OUTPUT\n")
        outfile.write(f"Generated: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}\n")
        outfile.write("=" * 100 + "\n\n")
        
        # Write list of folders being processed
        outfile.write("📋 FOLDERS PROCESSED:\n")
        for i, folder in enumerate(FOLDERS_TO_PROCESS, 1):
            outfile.write(f"  {i}. {folder}\n")
        outfile.write("\n" + "=" * 100 + "\n\n")
        
        for folder in FOLDERS_TO_PROCESS:
            if not os.path.exists(folder):
                print(f"⚠️  Warning: Folder '{folder}' not found. Skipping...")
                outfile.write(f"⚠️  WARNING: Folder '{folder}' not found!\n\n")
                continue
                
            if not os.path.isdir(folder):
                print(f"⚠️  Warning: '{folder}' is not a directory. Skipping...")
                continue
                
            print(f"\n📁 Processing folder: {folder}")
            folder_file_count = 0
            
            # Walk through all directories and files
            for root, dirs, files in os.walk(folder):
                # Skip __pycache__ and migrations folders
                dirs[:] = [d for d in dirs if d not in EXCLUDE_FOLDERS]
                
                # Also skip if current path contains these folders
                path_parts = root.split(os.sep)
                if any(skip in path_parts for skip in EXCLUDE_FOLDERS):
                    continue
                
                for file in files:
                    # Skip excluded files
                    if file in EXCLUDE_FILES:
                        continue
                    
                    file_ext = os.path.splitext(file)[1].lower()
                    if file_ext not in EXTENSIONS:
                        continue
                    
                    file_path = os.path.join(root, file)
                    relative_path = os.path.relpath(file_path)
                    
                    try:
                        # Get folder name
                        folder_name = os.path.basename(root)
                        
                        # Write folder and file header
                        outfile.write("=" * 100 + "\n")
                        outfile.write(f"📂 APP: {folder}\n")
                        outfile.write(f"📁 FOLDER: {folder_name}\n")
                        outfile.write(f"📄 FILE: {file}\n")
                        outfile.write(f"📌 PATH: {relative_path}\n")
                        outfile.write(f"📝 EXTENSION: {file_ext}\n")
                        outfile.write("=" * 100 + "\n\n")
                        
                        # Read and write file content
                        try:
                            with open(file_path, 'r', encoding='utf-8') as infile:
                                content = infile.read()
                                outfile.write(content)
                        except UnicodeDecodeError:
                            try:
                                with open(file_path, 'r', encoding='latin-1') as infile:
                                    content = infile.read()
                                    outfile.write(content)
                            except:
                                outfile.write("⚠️ BINARY FILE - CONTENT NOT DISPLAYED\n")
                        except Exception as e:
                            outfile.write(f"⚠️ ERROR READING FILE: {e}\n")
                        
                        outfile.write("\n\n")
                        total_files += 1
                        folder_file_count += 1
                        print(f"  ✅ Added: {relative_path}")
                        
                    except Exception as e:
                        print(f"  ❌ Error reading {file}: {e}")
                        outfile.write(f"⚠️ ERROR: {e}\n\n")
            
            processed_folders.add(folder)
            print(f"  📊 Added {folder_file_count} files from {folder}")
    
    print("\n" + "=" * 60)
    print(f"✅ COMPLETED!")
    print(f"   📁 Processed {len(processed_folders)} folders")
    print(f"   📄 Combined {total_files} files")
    print(f"   💾 Output saved to: {output_file}")
    print("=" * 60)
    
    return total_files

if __name__ == "__main__":
    combine_backend("backend_combined.txt")