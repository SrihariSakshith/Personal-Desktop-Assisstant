# features.py
"""
Contains all the core functionalities (features) of the assistant.
Includes base OS/app commands, web interaction, information retrieval,
enhanced file handling (search, open, extract, summarize), object detection,
clipboard interaction, calculations, Wikipedia summaries, and volume control.
"""

import os
import sys
import time
import webbrowser
import pyautogui
import datetime
import requests
import psutil
from fpdf import FPDF
import logging
import subprocess
import re
import math # For calculator
from pathlib import Path # For better path handling

# --- Conditional Imports for Optional Features ---
# Assume config is loaded before this module
import config # Provides API keys, paths, enabled flags

# --- NLP / File Processing ---
try:
    import fitz  # PyMuPDF
    pdf_available = True
except ImportError:
    fitz = None
    pdf_available = False
    logging.warning("PyMuPDF (fitz) not found. PDF processing disabled.")

try:
    from docx import Document
    docx_available = True
except ImportError:
    Document = None
    docx_available = False
    logging.warning("python-docx not found. DOCX processing disabled.")

try:
    # Lazy load pipeline to speed up initial startup
    from transformers import pipeline as hf_pipeline
    summarization_pipeline_obj = None # Global placeholder for the loaded pipeline
    nlp_heavy_available = True
except ImportError:
    hf_pipeline = None
    summarization_pipeline_obj = None
    nlp_heavy_available = False
    if config.SUMMARIZATION_ENABLED: logging.warning("Transformers library not found. Summarization disabled.")

try:
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.metrics.pairwise import cosine_similarity
    nlp_search_available = True
except ImportError:
    TfidfVectorizer = None
    cosine_similarity = None
    nlp_search_available = False
    logging.warning("scikit-learn not found. TF-IDF file search disabled.")

# --- Object Detection ---
try:
    import cv2
    import numpy as np
    # Check both library import and config flag
    yolo_available = config.YOLO_ENABLED and cv2 is not None and np is not None
except ImportError:
    cv2 = None
    np = None
    yolo_available = False
    if config.YOLO_ENABLED: logging.warning("OpenCV or NumPy not found. Object detection disabled.")

# --- News ---
try:
    from newsapi import NewsApiClient
    news_api_available = True
except ImportError:
    NewsApiClient = None
    news_api_available = False
    logging.warning("newsapi-python not found. News feature disabled.")

# --- New Features ---
try:
    import pyperclip
    clipboard_available = config.CLIPBOARD_ENABLED
except ImportError:
    pyperclip = None
    clipboard_available = False
    if config.CLIPBOARD_ENABLED: logging.warning("pyperclip not found. Clipboard features disabled.")

try:
    import wikipedia
    # Set user agent for Wikipedia API politeness
    try:
        # Check if user agent is already set to avoid conflicts if library used elsewhere
        current_agent = wikipedia.WikipediaPage.USER_AGENT
        if 'VoiceAssistant' not in current_agent:
             wikipedia.set_user_agent(f"{current_agent} VoiceAssistant/1.0")
    except AttributeError: # Handle if USER_AGENT attribute changes
         try:
              wikipedia.set_user_agent("VoiceAssistant/1.0 (https://example.com; cool-assistant@example.com)") # Example user agent
         except Exception as wiki_ua_err:
              logging.warning(f"Could not set Wikipedia user agent: {wiki_ua_err}")

    wikipedia_api_available = config.WIKIPEDIA_ENABLED
except ImportError:
    wikipedia = None
    wikipedia_api_available = False
    if config.WIKIPEDIA_ENABLED: logging.warning("wikipedia library not found. Wikipedia features disabled.")

# --- Volume Control (Windows Specific) ---
try:
    if sys.platform == "win32" and config.VOLUME_CONTROL_ENABLED:
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
        from comtypes import CLSCTX_ALL
        volume_control_available = True
    else:
        # Define as None if not windows/enabled to prevent NameErrors later
        IAudioEndpointVolume = None
        AudioUtilities = None
        CLSCTX_ALL = None
        volume_control_available = False
        if config.VOLUME_CONTROL_ENABLED and sys.platform != "win32":
             logging.warning("Volume control via pycaw only supported on Windows.")

except ImportError:
    IAudioEndpointVolume = None
    AudioUtilities = None
    CLSCTX_ALL = None
    volume_control_available = False
    if config.VOLUME_CONTROL_ENABLED: logging.warning("pycaw library not found or failed to import. Volume control disabled.")
except OSError as com_error: # Catch potential COM errors during pycaw import
    IAudioEndpointVolume = None
    AudioUtilities = None
    CLSCTX_ALL = None
    volume_control_available = False
    logging.error(f"COM Error during pycaw import (likely missing dependencies or registration issue): {com_error}", exc_info=True)
    if config.VOLUME_CONTROL_ENABLED: logging.warning("pycaw import failed due to COM error. Volume control disabled.")


# --- Globals ---
# Stores FULL PATHS of files found in the last search_local_files call
last_searched_files = []
# Stores the list of all file paths found in the base search directory
scanned_file_list_cache = []
scanned_list_timestamp = 0
SCAN_CACHE_DURATION = 300 # Seconds (5 minutes) to cache the scanned file list

# Global placeholder for YOLO model to avoid reloading every time
yolo_net = None
yolo_classes = None

log = logging.getLogger(__name__) # Use a named logger for this module

# --- File System Operations ---

def scan_base_folder():
    """
    Scans the SEARCH_BASE_FOLDER recursively for files. Caches results for SCAN_CACHE_DURATION.
    Returns (list_of_full_paths, error_message_or_None).
    """
    global scanned_file_list_cache, scanned_list_timestamp
    current_time = time.time()

    # Use cache if still valid
    if current_time - scanned_list_timestamp < SCAN_CACHE_DURATION and scanned_file_list_cache:
        log.debug(f"Using cached file list ({len(scanned_file_list_cache)} files).")
        return scanned_file_list_cache, None

    log.info(f"Scanning base folder for files: {config.SEARCH_BASE_FOLDER}")
    base_folder = config.SEARCH_BASE_FOLDER
    if not base_folder or not os.path.isdir(base_folder):
        msg = f"The configured SEARCH_BASE_FOLDER is invalid or does not exist: '{base_folder}'"
        log.error(msg)
        # Clear cache if folder is invalid
        scanned_file_list_cache = []
        scanned_list_timestamp = 0
        return [], msg

    found_files = []
    try:
        for root, dirs, files in os.walk(base_folder, topdown=True):
            # Optional: Skip hidden directories and common temporary/cache dirs
            dirs[:] = [d for d in dirs if not d.startswith('.') and not d.lower() in ('node_modules', '__pycache__', 'venv', '.venv')]
            for filename in files:
                # Optional: Skip hidden files or specific temporary types
                if filename.startswith('.'):# or filename.lower().endswith(('.tmp', '.temp', '.bak')):
                    continue
                try:
                    full_path = os.path.join(root, filename)
                    # Basic check if file is accessible (optional, os.walk should handle most permissions)
                    # if os.access(full_path, os.R_OK):
                    found_files.append(full_path)
                except Exception as file_err:
                    log.warning(f"Could not process file entry: {filename} in {root}. Error: {file_err}")
                    continue # Skip this file if there's an issue joining path or similar

        scanned_file_list_cache = found_files
        scanned_list_timestamp = current_time
        log.info(f"Scan complete. Found {len(found_files)} accessible files in '{base_folder}'.")
        if not found_files:
             # Return empty list and a message, not an error
             return [], f"Scan complete, but no files were found in the specified folder ('{os.path.basename(base_folder)}')."
        return found_files, None # Success
    except Exception as e:
        msg = f"Error occurred while scanning base folder '{base_folder}': {e}"
        log.error(msg, exc_info=True)
        scanned_file_list_cache = [] # Clear cache on error
        scanned_list_timestamp = 0
        return [], msg # Return empty list and the error message


def search_local_files(query, threshold=config.FILE_SEARCH_THRESHOLD):
    """
    Searches for files within the scanned base folder using TF-IDF on filenames.
    Updates the global `last_searched_files` list.
    Returns (response_message_string, list_of_matching_full_paths).
    """
    global last_searched_files
    if not nlp_search_available:
        return "File search requires the 'scikit-learn' library. Please install it.", []

    log.info(f"Searching local files matching query: '{query}' (Threshold: {threshold})")
    all_files, error = scan_base_folder() # Get the list of files (possibly cached)
    if error:
        last_searched_files = [] # Clear last search on error
        return error, []
    if not all_files:
        last_searched_files = []
        return "No files found in the search directory to search within.", []
    if not query:
        last_searched_files = []
        return "Please specify what file name or keywords you want to search for.", []

    try:
        # Use only filenames for TF-IDF matching (more intuitive for users)
        # Handle potential errors if basename fails (unlikely)
        file_names = []
        valid_indices = []
        for i, f in enumerate(all_files):
            try:
                 file_names.append(os.path.basename(f))
                 valid_indices.append(i)
            except Exception as base_err:
                 log.warning(f"Could not get basename for path: {f}. Skipping. Error: {base_err}")
        if not file_names:
             return "Could not extract filenames from the scanned list.", []

        # Initialize and fit vectorizer
        vectorizer = TfidfVectorizer(stop_words='english', ngram_range=(1, 2), max_df=0.9, min_df=1)
        file_vectors = vectorizer.fit_transform(file_names)
        query_vector = vectorizer.transform([query])

        # Calculate similarities
        similarities = cosine_similarity(query_vector, file_vectors).flatten()

        # Get indices and scores of matches above threshold
        matching_indices_scores = [
            # Map similarity index back to original all_files index using valid_indices
            (valid_indices[i], similarities[i]) for i in range(len(similarities)) if similarities[i] >= threshold
        ]

        # Sort by score, highest first
        matching_indices_scores.sort(key=lambda item: item[1], reverse=True)

        if not matching_indices_scores:
            log.info(f"No files found matching '{query}' with threshold {threshold}.")
            last_searched_files = [] # Clear last search results
            return f"I couldn't find any files in '{os.path.basename(config.SEARCH_BASE_FOLDER)}' that closely match '{query}'.", []
        else:
            # Get full paths of matches, ordered by similarity
            matching_files_paths = [all_files[idx] for idx, score in matching_indices_scores]
            last_searched_files = matching_files_paths # Update cache for follow-up commands

            num_matches = len(matching_files_paths)
            file_basenames = [os.path.basename(f) for f in matching_files_paths]
            log.info(f"Found {num_matches} matching files: {file_basenames}")

            # Create response string
            top_n = 5 # Show top 5 matches for brevity
            response_intro = f"I found {num_matches} file(s) matching '{query}':\n"
            # Use full path in log, basename in response for clarity
            response_list = "\n".join([f"- {name}" for name in file_basenames[:top_n]])
            response_suffix = f"\nYou can ask me to open, summarize, or extract text from one of these."
            if num_matches > top_n:
                response_suffix = f"\nShowing the top {top_n}. {response_suffix}"

            return response_intro + response_list + response_suffix, matching_files_paths

    except Exception as e:
        log.error(f"Error during TF-IDF file search: {e}", exc_info=True)
        last_searched_files = [] # Clear cache on error
        return f"An error occurred during file search: {e}", []


def find_unique_file_path(filename_or_path):
    """
    Tries to resolve a filename/path to a unique full path using cache and search.
    Returns (full_path, None) on success, (None, error_message) on failure/ambiguity.
    """
    log.debug(f"Attempting to resolve file reference: '{filename_or_path}'")

    # 1. Check if it's already an existing absolute path
    if os.path.isabs(filename_or_path):
        if os.path.exists(filename_or_path):
            if os.path.isfile(filename_or_path): # Ensure it's a file, not directory
                 log.debug(f"Resolved as existing absolute file path: {filename_or_path}")
                 return filename_or_path, None
            else:
                 return None, f"The path '{filename_or_path}' exists, but it's a directory, not a file."
        else:
            # Absolute path given, but doesn't exist
            return None, f"The specified path does not exist: '{filename_or_path}'"

    # 2. Check basename against last search results (case-insensitive)
    basename_query = os.path.basename(filename_or_path).lower()
    # Ensure last_searched_files is populated
    if last_searched_files:
        matches_in_last_search = [
            p for p in last_searched_files if os.path.basename(p).lower() == basename_query
        ]
        if len(matches_in_last_search) == 1:
            log.debug(f"Resolved via unique match in last search results: {matches_in_last_search[0]}")
            return matches_in_last_search[0], None
        elif len(matches_in_last_search) > 1:
            log.warning(f"Ambiguous file name '{basename_query}' matched multiple files in last search.")
            # Return the list of ambiguous paths in the error?
            ambiguous_basenames = [os.path.basename(p) for p in matches_in_last_search[:5]] # Show first 5
            return None, f"'{basename_query}' matched multiple files in the recent search. Please be more specific:\n- " + "\n- ".join(ambiguous_basenames)

    # 3. If not resolved yet, perform a targeted search using the basename
    log.info(f"'{filename_or_path}' not found directly or in cache. Performing quick search for basename: '{basename_query}'")
    # Use search_local_files, which uses the cache/scan logic internally
    response_msg, quick_match_paths = search_local_files(basename_query)

    # Filter the results strictly by the exact basename again (search might return partial matches)
    exact_basename_matches = [
        p for p in quick_match_paths if os.path.basename(p).lower() == basename_query
    ]

    if len(exact_basename_matches) == 1:
        log.debug(f"Resolved via unique match in new search: {exact_basename_matches[0]}")
        return exact_basename_matches[0], None
    elif len(exact_basename_matches) > 1:
        basenames_found = [os.path.basename(p) for p in exact_basename_matches[:5]] # Show first 5
        log.warning(f"Ambiguous file name '{basename_query}' found multiple times in new search.")
        return None, f"I found multiple files named '{basename_query}' in '{os.path.basename(config.SEARCH_BASE_FOLDER)}'. Please specify:\n- " + "\n- ".join(basenames_found)
    else:
        # Check if the original input looked like a relative path but wasn't found
        if os.path.sep in filename_or_path and not os.path.isabs(filename_or_path):
             error_msg = f"The relative path '{filename_or_path}' was not found within '{os.path.basename(config.SEARCH_BASE_FOLDER)}'."
        else: # Just a name, and wasn't found by search
             error_msg = f"Sorry, I couldn't find any file named '{filename_or_path}' in the search folder ('{os.path.basename(config.SEARCH_BASE_FOLDER)}')."
        log.warning(error_msg)
        return None, error_msg


def open_local_file(filename_or_path):
    """ Opens a specified local file after resolving the path using find_unique_file_path. """
    full_path, error = find_unique_file_path(filename_or_path)
    if error:
        return error # Return the error message (e.g., not found, ambiguous)

    log.info(f"Attempting to open resolved file via system default: {full_path}")
    try:
        if sys.platform == "win32":
            os.startfile(full_path)
        elif sys.platform == "darwin": # macOS
            subprocess.run(["open", full_path], check=True) # Use run with check=True
        else: # Linux variants
            subprocess.run(["xdg-open", full_path], check=True) # Use run with check=True
        return f"Okay, opening the file: {os.path.basename(full_path)}."
    except FileNotFoundError:
        # This error could be the file itself (unlikely if find_unique passed) OR the open/xdg-open command
        msg = f"Could not find the system command ('startfile', 'open', or 'xdg-open') needed to open files, or the file vanished."
        log.error(msg)
        return msg
    except subprocess.CalledProcessError as e:
        # Error returned by 'open' or 'xdg-open'
        msg = f"The system reported an error trying to open '{os.path.basename(full_path)}'. Error: {e}"
        log.error(msg)
        return msg
    except Exception as e:
        # Catch other potential errors (permissions, etc.)
        msg = f"An unexpected error occurred opening file '{full_path}': {e}"
        log.error(msg, exc_info=True)
        return msg


def _extract_text_core(full_file_path):
    """ Core text extraction logic. Assumes path is valid. Returns extracted text or raises error. """
    log.debug(f"Core extraction running for: {full_file_path}")
    ext = os.path.splitext(full_file_path)[1].lower()
    text = ""

    if ext == ".pdf":
        if not pdf_available: raise ImportError("PyMuPDF (fitz) library is required for PDF extraction.")
        try:
            doc = fitz.open(full_file_path)
            for page_num, page in enumerate(doc):
                 try:
                      text += page.get_text("text")
                 except Exception as page_err:
                      log.warning(f"Error extracting text from page {page_num+1} of {full_file_path}: {page_err}")
            doc.close()
        except Exception as pdf_err:
            raise RuntimeError(f"Failed to process PDF file '{os.path.basename(full_file_path)}'. Error: {pdf_err}") from pdf_err

    elif ext == ".txt":
        encodings = ['utf-8', 'latin-1', 'cp1252'] # Common encodings
        read_success = False
        for enc in encodings:
            try:
                with open(full_file_path, 'r', encoding=enc) as f:
                    text = f.read()
                read_success = True
                log.debug(f"Read TXT file with encoding: {enc}")
                break
            except UnicodeDecodeError:
                log.debug(f"Failed to decode TXT {os.path.basename(full_file_path)} with {enc}")
                continue
            except Exception as txt_err:
                 raise RuntimeError(f"Error reading TXT file '{os.path.basename(full_file_path)}'. Error: {txt_err}") from txt_err
        if not read_success:
             raise ValueError(f"Could not decode TXT file '{os.path.basename(full_file_path)}' with common encodings (utf-8, latin-1, cp1252).")

    elif ext == ".docx":
        if not docx_available: raise ImportError("python-docx library is required for DOCX extraction.")
        try:
            doc = Document(full_file_path)
            # Extract text preserving paragraphs
            full_text = [para.text for para in doc.paragraphs if para.text]
            text = "\n".join(full_text)
        except Exception as docx_err:
            raise RuntimeError(f"Failed to process DOCX file '{os.path.basename(full_file_path)}'. Error: {docx_err}") from docx_err
    else:
        # Raise error for unsupported types handled by the wrapper now
        raise ValueError(f"Unsupported file type '{ext}' for text extraction.")

    log.info(f"Successfully extracted text (length: {len(text)}) from {full_file_path}")
    return text


def extract_text_from_file_wrapper(filename_or_path):
    """ Wrapper to resolve path and handle errors for text extraction. """
    full_path, error = find_unique_file_path(filename_or_path)
    if error:
        return error # Return finding error message

    # Check file type *before* calling core extractor
    ext = os.path.splitext(full_path)[1].lower()
    if ext not in ['.pdf', '.txt', '.docx']:
        return f"Sorry, I can only extract text from PDF, TXT, or DOCX files, not '{ext}' files."

    log.info(f"Attempting text extraction for resolved file: {full_path}")
    try:
        extracted_text = _extract_text_core(full_path)
        # Return a preview
        preview_len = 500
        preview = extracted_text[:preview_len].strip()
        if len(extracted_text) > preview_len: preview += "..."

        if preview:
             return f"Okay, extracted text from '{os.path.basename(full_path)}'. It starts with:\n'{preview}'"
        else:
             # File was processed, but no text found (e.g., image-only PDF, empty file)
             return f"I processed '{os.path.basename(full_path)}', but it seems to contain no extractable text."
    except (ImportError, ValueError, RuntimeError) as core_err:
        # Catch errors specifically raised by the core function
        log.error(f"Core extraction failed for '{full_path}': {core_err}", exc_info=True)
        return f"Sorry, failed to extract text from '{os.path.basename(filename_or_path)}'. Reason: {core_err}"
    except Exception as e:
         # Catch any other unexpected errors
         log.error(f"Unexpected error during text extraction wrapper for '{full_path}': {e}", exc_info=True)
         return f"Sorry, an unexpected error occurred while extracting text from '{os.path.basename(filename_or_path)}'."


def summarize_text_file(filename_or_path, max_length=150, min_length=40):
    """ Resolves path, extracts text, and summarizes using Transformers pipeline. """
    global summarization_pipeline_obj # Use global pipeline object

    if not config.SUMMARIZATION_ENABLED:
         return "Text summarization feature is currently disabled in the configuration."
    if not nlp_heavy_available:
        return "Sorry, text summarization requires the 'transformers' library and a backend (like 'torch'). Please install them."

    full_path, error = find_unique_file_path(filename_or_path)
    if error:
        return error

    # Check file type before proceeding
    ext = os.path.splitext(full_path)[1].lower()
    if ext not in ['.pdf', '.txt', '.docx']:
        return f"Sorry, I can only summarize PDF, TXT, or DOCX files, not '{ext}' files."

    log.info(f"Attempting summarization for resolved file: {full_path}")
    try:
        text_to_summarize = _extract_text_core(full_path)
        if not text_to_summarize or not text_to_summarize.strip():
            return f"The file '{os.path.basename(full_path)}' seems empty or contains no extractable text to summarize."

        # --- Lazy Load Summarization Pipeline ---
        if summarization_pipeline_obj is None:
            log.info(f"Loading summarization pipeline: {config.SUMMARIZATION_MODEL} (this may take a moment)...")
            try:
                 # Consider adding device mapping (e.g., device=0 for CUDA GPU 0, device=-1 for CPU)
                 # device_id = 0 if torch.cuda.is_available() else -1 # Requires torch import
                 summarization_pipeline_obj = hf_pipeline("summarization", model=config.SUMMARIZATION_MODEL) # device=device_id
                 log.info("Summarization pipeline loaded successfully.")
            except Exception as e:
                 log.error(f"Failed to load summarization pipeline model '{config.SUMMARIZATION_MODEL}': {e}", exc_info=True)
                 # Check for common errors
                 if "offline" in str(e).lower() or "Connection Error" in str(e):
                      return "Error loading the summarization model: Could not download model files. Please check internet connection."
                 else:
                      return f"Error loading the summarization model. Please check logs. Error: {e}"
        # --- End Lazy Load ---

        # Summarization (Consider chunking for very long texts if needed)
        # For simplicity, try direct summarization with truncation first
        # Note: BART models have a token limit (e.g., 1024). Longer texts *will* be truncated.
        log.info(f"Generating summary for text (length {len(text_to_summarize)} characters)...")
        summary_result = summarization_pipeline_obj(
            text_to_summarize,
            max_length=max_length,
            min_length=min_length,
            do_sample=False,
            truncation=True # IMPORTANT: Truncate input if longer than model max length
        )

        if summary_result and isinstance(summary_result, list) and 'summary_text' in summary_result[0]:
            final_summary = summary_result[0]['summary_text'].strip()
            log.info("Summarization successful.")
            return f"Here's a summary of '{os.path.basename(full_path)}':\n{final_summary}"
        else:
            log.warning(f"Summarization returned empty or unexpected result for {full_path}. Result: {summary_result}")
            return f"Sorry, I couldn't generate a summary for '{os.path.basename(full_path)}'."

    except (ImportError, ValueError, RuntimeError) as core_err:
        # Catch errors from extraction
        log.error(f"Error during text extraction for summarization '{full_path}': {core_err}", exc_info=True)
        return f"Sorry, failed to extract text for summarization from '{os.path.basename(filename_or_path)}'. Reason: {core_err}"
    except Exception as e:
         # Catch errors from the summarization pipeline itself
         log.error(f"Error during summarization pipeline execution for '{full_path}': {e}", exc_info=True)
         return f"Sorry, an error occurred during summarization of '{os.path.basename(filename_or_path)}'. Error: {e}"


# --- OS / App Control ---
def open_application(app_name):
    """ Opens common applications using OS-specific commands. """
    log.info(f"Attempting to open application: {app_name}")
    app_name_lower = app_name.lower()
    command = None
    response_msg = f"Opening {app_name.capitalize()}."

    # Platform specific commands
    if sys.platform == "win32":
        if "camera" in app_name_lower: command = "start microsoft.windows.camera:"
        elif "calculator" in app_name_lower: command = "start calculator:"
        elif "notepad" in app_name_lower: command = "notepad"
        elif "explorer" in app_name_lower or "file explorer" in app_name_lower: command = "explorer"
        # Add more Windows apps
    elif sys.platform == "darwin": # macOS
        if "camera" in app_name_lower: command = "open -a Photo Booth"
        elif "calculator" in app_name_lower: command = "open -a Calculator"
        elif "textedit" in app_name_lower: command = "open -a TextEdit"
        elif "finder" in app_name_lower: command = "open -a Finder"
        # Add more macOS apps
    elif sys.platform.startswith("linux"):
        if "camera" in app_name_lower: command = "cheese" # Example, might not be installed
        elif "calculator" in app_name_lower: command = "gnome-calculator" # Example
        elif "text editor" in app_name_lower or "gedit" in app_name_lower: command = "gedit" # Example
        elif "files" in app_name_lower or "nautilus" in app_name_lower: command = "nautilus" # Example GNOME files
        # Add more Linux apps

    if command:
        try:
            log.info(f"Executing command: {command}")
            # Use subprocess.Popen for non-blocking execution
            subprocess.Popen(command, shell=True)
            return response_msg
        except Exception as e:
            log.error(f"Failed to open '{app_name}' using command '{command}': {e}", exc_info=True)
            return f"Sorry, I couldn't open {app_name}. Error: {e}"
    else:
        log.warning(f"No command defined for opening '{app_name}' on this OS ({sys.platform})")
        return f"Sorry, I don't know how to open '{app_name}' on this operating system yet."


def take_screenshot():
    """ Takes a screenshot and saves it to the path in config. """
    log.info("Taking screenshot.")
    save_path = config.SCREENSHOT_SAVE_PATH
    try:
        # Ensure directory exists
        os.makedirs(os.path.dirname(save_path), exist_ok=True)
        screenshot = pyautogui.screenshot()
        screenshot.save(save_path)
        log.info(f"Screenshot saved to {save_path}")
        return f"Screenshot taken and saved as {os.path.basename(save_path)}."
    except NameError:
         log.error("PyAutoGUI library not found. Screenshot feature disabled.")
         return "Sorry, the screenshot feature requires the 'PyAutoGUI' library."
    except Exception as e:
        log.error(f"Failed to take screenshot: {e}", exc_info=True)
        # Provide more info if possible (e.g., permissions error?)
        return f"Sorry, I couldn't take a screenshot. Error: {e}"


# --- Web / Info Retrieval ---
def open_website(url):
    """ Opens a given URL in the default web browser. """
    log.info(f"Opening website: {url}")
    try:
        # Prepend http:// if scheme is missing
        if not url.startswith(('http://', 'https://')):
             log.debug("Prepending 'http://' to URL.")
             url = 'http://' + url
        webbrowser.open(url, new=2) # Open in new tab if possible
        # Extract domain for a slightly nicer response
        try:
            domain = url.split('//')[-1].split('/')[0]
        except:
            domain = url # Fallback if parsing fails
        return f"Okay, opening {domain} in your browser."
    except Exception as e:
        log.error(f"Failed to open website {url}: {e}", exc_info=True)
        return f"Sorry, I couldn't open the website {url}. Error: {e}"


def get_time():
    """ Gets the current time. """
    now = datetime.datetime.now()
    time_str = now.strftime("%I:%M %p") # e.g., 03:30 PM
    log.info(f"Fetching time: {time_str}")
    return f"The current time is {time_str}."


def get_date():
    """ Gets the current date. """
    now = datetime.datetime.now()
    date_str = now.strftime("%A, %B %d, %Y") # e.g., Monday, July 29, 2024
    log.info(f"Fetching date: {date_str}")
    return f"Today is {date_str}."


def web_search(query, platform="google"):
    """ Performs a web search on Google, Wikipedia, or YouTube. """
    log.info(f"Performing web search for '{query}' on {platform}")
    platform = platform.lower()
    search_url = ""
    platform_name = platform.capitalize()

    # Basic input check
    if not query:
        return f"What would you like me to search for on {platform_name}?"

    try:
        # URL Encode the query properly
        encoded_query = requests.utils.quote(query)

        if platform == "google":
            search_url = f"https://www.google.com/search?q={encoded_query}"
        elif platform == "wikipedia":
            # Wikipedia uses underscores, but quote handles spaces okay too
            search_url = f"https://en.wikipedia.org/wiki/{encoded_query}"
            platform_name = "Wikipedia" # Ensure correct capitalization
        elif platform == "youtube":
            search_url = f"https://www.youtube.com/results?search_query={encoded_query}"
            platform_name = "YouTube" # Ensure correct capitalization
        else:
            log.warning(f"Unsupported search platform requested: {platform}")
            return f"Sorry, I don't know how to search on '{platform}'. I can use Google, Wikipedia, or YouTube."

        # Open the URL
        webbrowser.open(search_url, new=2)
        return f"Okay, searching for '{query}' on {platform_name}."

    except Exception as e:
        log.error(f"Failed to perform web search on {platform} for '{query}': {e}", exc_info=True)
        return f"Sorry, I couldn't perform the search on {platform_name}. Error: {e}"


def get_weather(city=None):
    """ Fetches current weather using OpenWeatherMap API. Handles missing city. """
    if not city: # If no city provided, use a default or prompt (handled in command_processor)
         # This function now expects a city. Return prompt if called without one.
         # Alternative: Fetch based on IP Geolocation (more complex, needs another library/API)
         return "Which city's weather would you like me to check?"

    log.info(f"Fetching weather for city: {city}")
    api_key = config.OPENWEATHERMAP_API_KEY
    if not api_key or "YOUR_" in api_key: # Basic check for placeholder
        log.error("OpenWeatherMap API key is missing or invalid in config.py.")
        return "I can't fetch the weather because the OpenWeatherMap API key isn't configured correctly."

    base_url = "http://api.openweathermap.org/data/2.5/weather"
    params = {
        'q': city,
        'appid': api_key,
        'units': 'metric' # Or 'imperial' for Fahrenheit
    }

    try:
        response = requests.get(base_url, params=params, timeout=10)
        log.debug(f"Weather API URL: {response.url}") # Log the final URL used
        log.debug(f"Weather API Status: {response.status_code}")

        # Handle API errors before trying to parse JSON
        if response.status_code == 401:
             log.error("OpenWeatherMap API key is invalid (401 Unauthorized).")
             return "The OpenWeatherMap API key seems invalid. Please check it in the configuration."
        if response.status_code == 404:
             log.warning(f"City '{city}' not found by OpenWeatherMap API (404 Not Found).")
             return f"Sorry, I couldn't find weather information for '{city}'. Is the spelling correct?"
        if response.status_code == 429:
             log.warning("OpenWeatherMap API rate limit exceeded (429 Too Many Requests).")
             return "Sorry, I've made too many requests to the weather service recently. Please try again later."

        response.raise_for_status() # Raise for other 4xx/5xx errors

        data = response.json()
        log.debug(f"Weather API Data: {data}")

        # Check 'cod' even if status is 200, as API might still return error structure
        if data.get("cod") != 200 and str(data.get("cod")) != "200":
            error_message = data.get("message", "Unknown API error structure")
            log.error(f"OpenWeatherMap API logical error for {city}: {error_message} (Code: {data.get('cod')})")
            return f"Sorry, the weather service reported an issue for {city}: {error_message}"

        # Extract weather details
        weather_main = data.get("weather", [{}])[0].get("main", "N/A")
        weather_desc = data.get("weather", [{}])[0].get("description", "no description")
        temp = data.get("main", {}).get("temp", "N/A")
        feels_like = data.get("main", {}).get("feels_like", "N/A")
        humidity = data.get("main", {}).get("humidity", "N/A")
        wind_speed = data.get("wind", {}).get("speed", "N/A")
        city_name = data.get("name", city) # Use name returned by API for confirmation

        # Construct readable response
        response_parts = [f"In {city_name}, the weather is currently {weather_desc}."]
        if temp != "N/A": response_parts.append(f"The temperature is {temp}°C")
        if feels_like != "N/A" and feels_like != temp: response_parts[-1] += f", feeling like {feels_like}°C."
        else: response_parts[-1] += "."
        if humidity != "N/A": response_parts.append(f"Humidity is at {humidity}%.")
        if wind_speed != "N/A": response_parts.append(f"Wind speed is {wind_speed} meters per second.")

        full_response = " ".join(response_parts)
        log.info(f"Weather fetched successfully for {city_name}.")
        return full_response

    except requests.exceptions.Timeout:
        log.error(f"Timeout connecting to OpenWeatherMap API for {city}.")
        return "Sorry, the request to the weather service timed out."
    except requests.exceptions.ConnectionError:
         log.error(f"Connection error reaching OpenWeatherMap API for {city}.")
         return "Sorry, I couldn't connect to the weather service. Please check your internet connection."
    except requests.exceptions.RequestException as e:
        log.error(f"Network error during weather request for {city}: {e}", exc_info=True)
        return f"Sorry, a network error occurred while fetching weather: {e}"
    except Exception as e:
        log.error(f"Unexpected error fetching weather for {city}: {e}", exc_info=True)
        return "Sorry, an unexpected error occurred while getting the weather."


def get_news(query=None, category=None, sources=None, language="en", country="us"):
    """ Fetches news headlines using NewsAPI. Handles common errors. """
    if not news_api_available:
         return "The News feature requires the 'newsapi-python' library."

    log.info(f"Fetching news. Query='{query}', Category='{category}', Country='{country}'")
    api_key = config.NEWSAPI_KEY
    if not api_key or "YOUR_" in api_key: # Basic check for placeholder
        log.error("NewsAPI key is missing or invalid in config.py.")
        return "I can't fetch news because the NewsAPI key isn't configured correctly."

    try:
        newsapi = NewsApiClient(api_key=api_key)
        if query:
            log.debug("Fetching news via get_everything")
            all_articles = newsapi.get_everything(q=query, sources=sources, language=language, sort_by="relevancy", page_size=5)
        else:
            log.debug("Fetching news via get_top_headlines")
            all_articles = newsapi.get_top_headlines(category=category, sources=sources, language=language, country=country, page_size=5)

        log.debug(f"News API Raw Response Status: {all_articles.get('status')}")

        # Explicitly check API status before processing articles
        if all_articles.get('status') != 'ok':
             api_code = all_articles.get('code', 'N/A')
             api_message = all_articles.get('message', 'Unknown API error')
             log.error(f"NewsAPI returned error status: Code='{api_code}', Message='{api_message}'")
             # Provide specific user feedback
             if api_code in ['apiKeyInvalid', 'apiKeyMissing', 'apiKeyDisabled']:
                  return "The NewsAPI key seems invalid or disabled. Please check config.py and your NewsAPI account."
             elif api_code == 'rateLimited':
                  return "Sorry, I've made too many requests to the news service recently. Please try again later."
             elif api_code == 'sourcesTooMany' or api_code == 'sourceDoesNotExist':
                  return f"There's an issue with the news sources requested: {api_message}"
             else: # General API error
                  return f"Sorry, the news service reported an error: {api_message}"

        articles = all_articles.get('articles', [])
        if articles:
            headlines = []
            for i, article in enumerate(articles):
                 title = article.get('title', 'No Title Provided')
                 source_name = article.get('source', {}).get('name', 'Unknown Source')
                 headlines.append(f"{i+1}. {title} (from {source_name})")

            news_report = "Here are the top news headlines I found:\n" + "\n".join(headlines)
            log.info(f"News fetched successfully ({len(articles)} articles).")
            return news_report
        else:
            log.warning("NewsAPI returned status 'ok' but no articles found.")
            search_term = f" for '{query}'" if query else (" for that category/country" if category or country else "")
            return f"Sorry, I couldn't find any relevant news articles{search_term} right now."

    except Exception as e:
        log.error(f"Error during NewsAPI request or processing: {e}", exc_info=True)
        err_str = str(e).lower()
        # Check common connection or library errors
        if "invalid api key" in err_str or "api key missing" in err_str:
            return "There seems to be a problem with the NewsAPI key configuration."
        elif "failed to establish a new connection" in err_str or "connectionerror" in err_str:
             return "Sorry, I couldn't connect to the news service. Please check your internet connection."
        else: # General catch-all
            return f"Sorry, an unexpected error occurred while fetching news. Please check logs."


# --- System Stats ---
def get_system_stats():
    """ Fetches system CPU, memory, and disk usage using psutil. """
    log.info("Fetching system stats.")
    if not psutil: # Check if psutil was imported
        log.error("psutil library not found. System stats disabled.")
        return "Sorry, I need the 'psutil' library to get system stats, but it's not installed."
    try:
        # CPU (get average over a short interval)
        cpu_percent = psutil.cpu_percent(interval=0.5)

        # Memory
        memory = psutil.virtual_memory()
        mem_percent = memory.percent
        mem_total_gb = memory.total / (1024**3)
        mem_used_gb = memory.used / (1024**3)

        # Disk Usage (handle potential errors finding the '/' or 'C:' drive)
        disk_percent = "N/A"
        disk_total_gb = "N/A"
        disk_used_gb = "N/A"
        disk_path = '/'
        if sys.platform == "win32":
             disk_path = 'C:\\' # Check C drive on Windows
        try:
             disk = psutil.disk_usage(disk_path)
             disk_percent = disk.percent
             disk_total_gb = f"{disk.total / (1024**3):.1f}"
             disk_used_gb = f"{disk.used / (1024**3):.1f}"
        except FileNotFoundError:
             log.warning(f"Could not get disk usage for path: {disk_path}")
             disk_percent = "N/A (Drive not found)"
        except Exception as disk_err:
             log.error(f"Error getting disk usage for {disk_path}: {disk_err}")
             disk_percent = "N/A (Error)"


        # Construct response
        stats = (
            f"Current System Status:\n"
            f"- CPU Load: {cpu_percent:.1f}%\n"
            f"- Memory Usage: {mem_percent}% ({mem_used_gb:.1f} GB / {mem_total_gb:.1f} GB Used)\n"
            f"- Disk Usage ({disk_path}): {disk_percent}%"
        )
        # Add disk size details only if successfully retrieved
        if disk_total_gb != "N/A":
             stats += f" ({disk_used_gb} GB / {disk_total_gb} GB Used)"

        log.info("System stats fetched successfully.")
        return stats

    except Exception as e:
        log.error(f"Failed to get system stats: {e}", exc_info=True)
        return f"Sorry, I couldn't retrieve system statistics. Error: {e}"


# --- Object Detection ---
def load_yolo_model():
    """ Loads the YOLO model and classes once and caches them. """
    global yolo_net, yolo_classes # Use global variables for caching
    if yolo_net and yolo_classes:
        log.debug("Using cached YOLO model.")
        return yolo_net, yolo_classes, None # Return cached model

    if not yolo_available: # Check again in case config changed dynamically (though unlikely)
        return None, None, "Object detection feature disabled or dependencies missing."

    cfg_path = config.YOLO_CFG_PATH
    weights_path = config.YOLO_WEIGHTS_PATH
    classes_path = config.YOLO_CLASSES_PATH
    log.info(f"Loading YOLO model: Cfg='{cfg_path}', Weights='{weights_path}', Classes='{classes_path}'")

    if not all(os.path.exists(p) for p in [cfg_path, weights_path, classes_path]):
        msg = "YOLO model files not found at paths in config.py. Check paths and ensure files exist."
        log.error(msg)
        return None, None, msg

    try:
        # Load the network
        yolo_net = cv2.dnn.readNet(weights_path, cfg_path)
        # Load class names
        with open(classes_path, "r") as f:
            yolo_classes = [line.strip() for line in f.readlines()]
        log.info(f"YOLO model loaded successfully ({len(yolo_classes)} classes). Cached.")
        return yolo_net, yolo_classes, None # Success
    except cv2.error as e:
         msg = f"OpenCV error loading YOLO model: {e}. Check file validity/compatibility."
         log.error(msg, exc_info=True)
         yolo_net, yolo_classes = None, None # Clear cache on error
         return None, None, msg
    except Exception as e:
        msg = f"Unexpected error loading YOLO model: {e}"
        log.error(msg, exc_info=True)
        yolo_net, yolo_classes = None, None # Clear cache
        return None, None, msg


def detect_objects_in_frame(image, net, classes):
    """ Detects objects in a single image frame using the loaded YOLO model. """
    if net is None or classes is None or not yolo_available:
        return [], "YOLO model not loaded or unavailable."

    results = [] # List to store detection dicts
    error_msg = None
    try:
        height, width = image.shape[:2]
        blob = cv2.dnn.blobFromImage(image, 1/255.0, (416, 416), swapRB=True, crop=False)
        net.setInput(blob)

        layer_names = net.getLayerNames()
        # Correctly get output layer indices for different OpenCV versions
        try:
             out_layer_indices = net.getUnconnectedOutLayers().flatten()
        except AttributeError:
             out_layer_indices = [i[0] for i in net.getUnconnectedOutLayers()]
        output_layers = [layer_names[i - 1] for i in out_layer_indices]

        layer_outputs = net.forward(output_layers)

        boxes, confidences, class_ids = [], [], []
        min_confidence = 0.5 # Confidence threshold
        for output in layer_outputs:
            for detection in output:
                scores = detection[5:]
                class_id = np.argmax(scores)
                confidence = scores[class_id]
                if confidence > min_confidence:
                    center_x, center_y, box_width, box_height = (detection[0:4] * np.array([width, height, width, height])).astype("int")
                    x = int(center_x - box_width / 2)
                    y = int(center_y - box_height / 2)
                    boxes.append([x, y, int(box_width), int(box_height)])
                    confidences.append(float(confidence))
                    class_ids.append(class_id)

        # Apply Non-Maximum Suppression (NMS)
        indices = cv2.dnn.NMSBoxes(boxes, confidences, min_confidence, 0.4) # score_threshold, nms_threshold

        if len(indices) > 0:
            flat_indices = indices.flatten()
            for i in flat_indices:
                 label = classes[class_ids[i]]
                 confidence = confidences[i]
                 box = boxes[i] # [x, y, w, h]
                 results.append({"label": label, "confidence": confidence, "box": box})

    except cv2.error as e:
        error_msg = f"OpenCV error during object detection: {e}"
        log.error(error_msg, exc_info=True)
    except Exception as e:
        error_msg = f"Unexpected error during object detection processing: {e}"
        log.error(error_msg, exc_info=True)

    return results, error_msg # Return list of detection dicts and any error


def draw_boxes(image, detections):
    """ Draws bounding boxes on the image based on detection results. """
    if not yolo_available: return image # Should not be called if unavailable
    for detection in detections:
        label = detection["label"]
        confidence = detection["confidence"]
        x, y, w, h = detection["box"]
        color = (0, 255, 0) # Green box
        cv2.rectangle(image, (x, y), (x + w, y + h), color, 2)
        text = f"{label}: {confidence:.2f}"
        # Position text above the box
        text_y = y - 10 if y > 20 else y + 15
        cv2.putText(image, text, (x, text_y), cv2.FONT_HERSHEY_SIMPLEX, 0.5, color, 2)
    return image


def run_object_detection_on_camera():
    """ Runs YOLO detection on camera for config.OBJECT_DETECTION_DURATION seconds. """
    global detected_objects_global # Stores list of unique labels detected in the session

    if not yolo_available:
        return "Sorry, the object detection feature requires OpenCV and NumPy, and needs to be enabled."

    log.info(f"Starting object detection sequence (Duration: {config.OBJECT_DETECTION_DURATION}s).")
    net, classes, error_msg = load_yolo_model() # Load or get cached model
    if error_msg:
        return f"Failed to start object detection: {error_msg}"

    # Attempt to open camera
    video_capture = cv2.VideoCapture(0) # Use default camera index 0
    if not video_capture.isOpened():
        log.error("Cannot open default camera (index 0). Check if it's connected/available.")
        return "Failed to open your default camera. Please check if it's connected and not used by another application."

    detected_labels_this_session = set()
    start_time = time.time()
    window_name = "Object Detection - Auto closing..."
    processing_error = None # Store any error during processing

    try:
        while True:
            current_time = time.time()
            elapsed_time = current_time - start_time

            # Check if duration exceeded
            if elapsed_time >= config.OBJECT_DETECTION_DURATION:
                log.info("Object detection duration reached.")
                break

            # Read frame
            ret, frame = video_capture.read()
            if not ret:
                processing_error = "Failed to capture video frame from camera."
                log.error(processing_error)
                break

            # Perform detection on the frame
            detections, detection_error = detect_objects_in_frame(frame, net, classes)
            if detection_error:
                processing_error = f"Error during detection: {detection_error}"
                log.error(processing_error)
                break # Stop processing if detection itself fails

            # Add detected labels to the set for this session
            for detection in detections:
                detected_labels_this_session.add(detection["label"])

            # Draw boxes and display
            frame_with_boxes = draw_boxes(frame.copy(), detections)
            remaining_time = max(0, int(config.OBJECT_DETECTION_DURATION - elapsed_time))
            display_title = f"{window_name} ({remaining_time}s)"
            cv2.imshow(display_title, frame_with_boxes)

            # Allow early exit with 'q' key
            if cv2.waitKey(1) & 0xFF == ord('q'):
                log.info("Object detection stopped early by user ('q' key press).")
                break

    except KeyboardInterrupt:
         log.info("Object detection interrupted by user (Ctrl+C).")
         processing_error = "Detection cancelled by user."
    except Exception as e:
         log.error(f"Unexpected error during camera loop for object detection: {e}", exc_info=True)
         processing_error = "An unexpected error occurred while using the camera."
    finally:
        # Release camera and destroy OpenCV window(s)
        video_capture.release()
        cv2.destroyAllWindows()
        # Add a small delay with waitKey to ensure window closes properly on all OS
        for _ in range(5): cv2.waitKey(1)
        log.info("Object detection camera released and windows closed.")

    # Update the global variable with unique labels found
    detected_objects_global = sorted(list(detected_labels_this_session))

    # Construct the final response message
    if processing_error:
         # Report error, but also mention objects seen before error if any
         if detected_objects_global:
              return f"{processing_error}. Before the error, I briefly saw: {', '.join(detected_objects_global)}."
         else:
              return processing_error # Just the error if nothing was detected
    elif detected_objects_global:
        response = f"Okay, I finished looking. During the check, I detected: {', '.join(detected_objects_global)}."
        log.info(f"Detection finished. Objects found: {', '.join(detected_objects_global)}")
        return response
    else:
        log.info("Detection finished. No distinct objects were detected.")
        return "I looked for a short while, but didn't detect any objects clearly."


def report_detected_objects():
    """ Reports the unique objects found in the most recent detection session. """
    global detected_objects_global # Access the stored list
    if detected_objects_global:
        response = f"Based on my last visual check, I detected the following objects: {', '.join(detected_objects_global)}."
    else:
        response = "I haven't performed an object detection recently, or didn't find any objects last time. Should I try looking now?"
    log.info(f"Reporting detected objects: {response}")
    return response


# --- Chat History ---
def export_chat_history(chat_log, filename=None):
    """ Exports the chat history (list of strings) to a PDF file. """
    if filename is None:
         filename = config.CHAT_HISTORY_EXPORT_PATH # Use default from config

    log.info(f"Attempting to export chat history to: {filename}")
    if not FPDF:
         log.error("FPDF library not found. Cannot export chat history.")
         return "Sorry, the FPDF library needed to export chat history is not installed."
    if not chat_log:
         log.warning("Attempted to export empty chat log.")
         return "The chat history is empty, nothing to export."

    try:
        pdf = FPDF()
        pdf.add_page()
        # Add Unicode font if available for better character support
        try:
             # Example: Add DejaVu font if ttf file is present (download/place it first)
             # font_path = os.path.join("assets", "DejaVuSans.ttf") # Example path
             # if os.path.exists(font_path):
             #     pdf.add_font('DejaVu', '', font_path, uni=True)
             #     pdf.set_font('DejaVu', size=10)
             # else:
             pdf.set_font("Arial", size=10) # Fallback to standard font
        except Exception as font_err:
             log.warning(f"Could not load/set custom font, using Arial fallback: {font_err}")
             pdf.set_font("Arial", size=10) # Ensure fallback

        pdf.set_title("Assistant Chat History")
        pdf.cell(0, 10, txt="Assistant Chat History", ln=True, align='C')
        pdf.ln(5) # Space after title

        for line in chat_log:
            try:
                # Encode to latin-1, replacing unsupported chars if using standard fonts
                # If using a Unicode font (uni=True), direct usage might work better
                # For simplicity with Arial, keep the encoding step.
                sanitized_line = line.encode("latin-1", "replace").decode("latin-1")
                pdf.multi_cell(0, 5, txt=sanitized_line) # Use multi_cell for wrapping
                pdf.ln(1) # Small space between messages
            except Exception as e:
                log.warning(f"Skipping line in PDF export due to error: {line[:50]}... Error: {e}")
                try:
                     pdf.multi_cell(0, 5, txt="[Line skipped due to encoding/error]")
                     pdf.ln(1)
                except: pass # Ignore error if even placeholder fails

        # Ensure output directory exists before saving
        output_dir = os.path.dirname(filename)
        if output_dir and not os.path.exists(output_dir):
             log.info(f"Creating directory for PDF export: {output_dir}")
             os.makedirs(output_dir, exist_ok=True)

        pdf.output(filename)
        log.info(f"Chat history successfully exported to {filename}.")
        return f"Chat history has been exported to {filename}."

    except Exception as e:
        log.error(f"Failed to generate or save PDF chat history to {filename}: {e}", exc_info=True)
        return f"Sorry, I couldn't export the chat history PDF. Error: {e}"


# --- NEW FEATURES ---

def read_clipboard():
    """ Reads text content from the system clipboard using pyperclip. """
    if not clipboard_available:
        return "Clipboard features require the 'pyperclip' library, which is not installed."
    try:
        content = pyperclip.paste()
        if content:
            log.info(f"Read {len(content)} characters from clipboard.")
            # Provide a preview for potentially long content
            preview_len = 200
            preview = content[:preview_len].strip()
            if len(content) > preview_len: preview += "..."
            return f"The clipboard currently contains:\n---\n{preview}\n---"
        else:
            log.info("Clipboard is empty.")
            return "The clipboard appears to be empty."
    except Exception as e:
        # Pyperclip might raise specific errors on different OS or if clipboard inaccessible
        log.error(f"Error reading from clipboard: {e}", exc_info=True)
        return f"Sorry, I encountered an error trying to read the clipboard: {e}"


def write_to_clipboard(text_to_write):
    """ Writes given text to the system clipboard using pyperclip. """
    if not clipboard_available:
        return "Clipboard features require the 'pyperclip' library, which is not installed."
    if not isinstance(text_to_write, str): # Basic type check
        return "Please provide valid text to copy."
    if not text_to_write: # Check for empty string
         return "There's no text provided to copy."

    try:
        pyperclip.copy(text_to_write)
        log.info(f"Wrote {len(text_to_write)} characters to clipboard.")
        # Give confirmation, maybe mention first few words?
        confirmation_text = text_to_write[:50].strip() + ("..." if len(text_to_write) > 50 else "")
        return f"Okay, I've copied the text starting with '{confirmation_text}' to the clipboard."
    except Exception as e:
        log.error(f"Error writing to clipboard: {e}", exc_info=True)
        return f"Sorry, I encountered an error trying to write to the clipboard: {e}"


def calculate_expression(expression):
    """ Evaluates a simple mathematical expression safely using eval(). """
    if not config.CALCULATOR_ENABLED:
        return "The quick calculation feature is currently disabled."

    log.info(f"Attempting to calculate expression: {expression}")
    if not expression:
        return "Please provide a mathematical expression to calculate."

    # Sanitize: Replace common words/symbols, allow basic math ops
    expr = expression.lower()
    expr = expr.replace('x', '*').replace('times', '*').replace('multiplied by', '*')
    expr = expr.replace('divided by', '/').replace('over', '/')
    expr = expr.replace('plus', '+').replace('add', '+')
    expr = expr.replace('minus', '-').replace('subtract', '-')
    expr = expr.replace('^', '**').replace('to the power of', '**')
    # Remove any remaining non-math characters except numbers, ., (), %, and operators
    sanitized_expression = re.sub(r"[^0-9\.\s\+\-\*\/\(\)\%\**]", "", expr).strip()

    if not sanitized_expression:
        return "That doesn't look like a valid mathematical expression."

    log.debug(f"Sanitized expression for eval: '{sanitized_expression}'")
    try:
        # WARNING: eval() is powerful. The sanitization helps, but is not foolproof.
        # Avoid using math module unless specific functions are needed and vetted.
        # Define allowed names (empty in this case for basic safety)
        allowed_names = {}
        result = eval(sanitized_expression, {"__builtins__": {}}, allowed_names)

        # Format result for better readability
        if isinstance(result, float):
             # Show integer if float has no decimal part, otherwise round nicely
             result_str = f"{int(result)}" if result.is_integer() else f"{result:.4f}".rstrip('0').rstrip('.')
        else:
             result_str = str(result)

        log.info(f"Calculation result: {result_str}")
        # Return original expression in response for context
        return f"The result of '{expression}' is {result_str}."

    except ZeroDivisionError:
        return "Sorry, I can't divide by zero."
    except (SyntaxError, TypeError, NameError) as calc_err:
        log.warning(f"Calculation failed for '{sanitized_expression}'. Type: {type(calc_err).__name__}")
        return "Sorry, that expression doesn't look right or uses unsupported operations. Please check the syntax."
    except Exception as e:
        log.error(f"Error calculating expression '{expression}' (Sanitized: '{sanitized_expression}'): {e}", exc_info=True)
        return f"Sorry, I encountered an error during calculation: {e}"


def get_wikipedia_summary(topic):
    """ Gets a brief summary (a few sentences) of a topic from Wikipedia. """
    if not wikipedia_api_available:
        return "Wikipedia lookup requires the 'wikipedia' library, which is not installed or enabled."
    if not topic or not topic.strip():
        return "Please tell me what topic you'd like a summary for."

    log.info(f"Fetching Wikipedia summary for topic: {topic}")
    try:
        # Set language just in case (defaults to 'en')
        wikipedia.set_lang("en")
        # Get summary, auto_suggest helps with minor typos, redirect handles page moves
        summary = wikipedia.summary(topic, sentences=3, auto_suggest=True, redirect=True)
        log.info(f"Wikipedia summary fetched successfully for '{topic}'.")
        # Clean up potential extra whitespace
        summary = re.sub(r'\s+', ' ', summary).strip()
        return f"Here's a brief summary about '{topic}' from Wikipedia:\n{summary}"

    except wikipedia.exceptions.PageError:
        log.warning(f"Wikipedia page not found for topic: {topic}")
        # Try a search instead?
        search_results = wikipedia.search(topic, results=3)
        if search_results:
             return f"Sorry, I couldn't find an exact Wikipedia page for '{topic}'. Did you mean: {', '.join(search_results)}?"
        else:
             return f"Sorry, I couldn't find any Wikipedia page related to '{topic}'."
    except wikipedia.exceptions.DisambiguationError as e:
        log.warning(f"Wikipedia disambiguation error for topic '{topic}': {e.options[:5]}")
        options = ", ".join(e.options[:5]) # Show first 5 options
        return f"'{topic}' could refer to several things on Wikipedia. Some possibilities are: {options}. Please be more specific."
    except requests.exceptions.ConnectionError: # Catch network errors from underlying requests
         log.error(f"Network error fetching Wikipedia summary for '{topic}'.")
         return "Sorry, I couldn't connect to Wikipedia. Please check your internet connection."
    except Exception as e:
        log.error(f"Unexpected error fetching Wikipedia summary for '{topic}': {e}", exc_info=True)
        return f"Sorry, an error occurred while getting the Wikipedia summary: {e}"


def set_system_volume(level_percent_str):
    """ Sets the system master volume level (Windows only via pycaw). """
    if not volume_control_available:
        # Check config flag too
        if not config.VOLUME_CONTROL_ENABLED:
             return "Volume control feature is disabled in the configuration."
        elif sys.platform != "win32":
             return "Volume control is currently only supported on Windows."
        else: # Library import failed
             return "Volume control requires the 'pycaw' library, which could not be loaded. Please check installation and dependencies (like C++ Build Tools)."

    try:
        # Convert percentage string to float scalar (0.0 to 1.0)
        level_percent = int(level_percent_str) # Ensure it's an integer first
        if not (0 <= level_percent <= 100):
            return "Volume level must be between 0 and 100 percent."

        level_scalar = float(level_percent) / 100.0
        log.info(f"Setting system volume to {level_percent}% (Scalar: {level_scalar:.2f})")

        # --- pycaw interaction ---
        # Initialize COM for this operation (might be needed if called from non-main thread?)
        # Though usually main app handles COM for main thread. Add if needed.
        # pythoncom.CoInitialize()
        try:
            devices = AudioUtilities.GetSpeakers() # Get default audio endpoint
            interface = devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            volume = interface.QueryInterface(IAudioEndpointVolume)

            # Set the master volume level scalar
            volume.SetMasterVolumeLevelScalar(level_scalar, None)

            # Optional: Unmute the volume when setting it
            # current_mute = volume.GetMute()
            # if current_mute != 0:
            #     volume.SetMute(0, None)
            #     log.info("Unmuted system volume while setting level.")

            # Verify by getting the volume? (Optional)
            # time.sleep(0.1) # Give it a moment to apply
            # new_level_scalar = volume.GetMasterVolumeLevelScalar()
            # log.debug(f"Volume level after setting: {new_level_scalar*100:.1f}%")

            return f"Okay, system volume set to {level_percent}%."
        finally:
            # Uninitialize COM if initialized here
            # pythoncom.CoUninitialize()
            pass

    except ValueError:
        log.warning(f"Invalid volume level provided: '{level_percent_str}'. Not a number.")
        return "Please provide a valid number between 0 and 100 for the volume percentage."
    except Exception as e:
        # Catch potential COM errors or other pycaw issues
        log.error(f"Error setting system volume: {e}", exc_info=True)
        # Check for common HRESULT errors if possible
        return f"Sorry, I encountered an error trying to set the system volume: {e}"


# --- Fallback Response ---
def fallback_response():
    """ Provide a generic fallback response when no command matches. """
    # Could potentially add suggestions based on context later
    return "I'm sorry, I didn't quite understand that. You can ask 'what can you do' to see my capabilities."