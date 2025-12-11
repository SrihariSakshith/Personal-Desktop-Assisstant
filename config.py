# config.py
"""
Configuration settings for the voice assistant.
Store sensitive keys and paths here.
"""
import os
from pathlib import Path

# --- Essential Settings ---
WAKE_WORD = "Jarvis"  # The word to activate the assistant (lowercase)
APP_THEME = "dark-blue" # Options: "blue", "dark-blue", "green" (for customtkinter)
APP_APPEARANCE = "dark" # Options: "light", "dark", "system"

# --- API Keys (Replace with your actual keys or use environment variables) ---
GENAI_API_KEY = os.getenv("GENAI_API_KEY", "AIzaSyAUiaFtrGFNdflaMPV1h6-7gt63xBSn3ac")
OPENWEATHERMAP_API_KEY = os.getenv("OPENWEATHERMAP_API_KEY", "bd5e378503939ddaee76f12ad7a97608")
NEWSAPI_KEY = os.getenv("NEWSAPI_KEY", "1d3b527c52ac4358a0bbd973f589e355")

# --- File Paths ---
# Use Pathlib for better path handling
HOME_DIR = Path.home()
DOWNLOADS_DIR = HOME_DIR / "Downloads"

# Base folder for local file search (Default: User's Downloads folder)
# !! IMPORTANT !! User might need to change this if Downloads isn't desired
SEARCH_BASE_FOLDER = str(DOWNLOADS_DIR)

# YOLO paths (ensure files exist if YOLO_ENABLED is True)
YOLO_BASE_PATH = str(DOWNLOADS_DIR) # Example base path, adjust if needed
YOLO_CFG_PATH = os.path.join(YOLO_BASE_PATH, "yolov3.cfg")
YOLO_WEIGHTS_PATH = os.path.join(YOLO_BASE_PATH, "yolov3.weights")
YOLO_CLASSES_PATH = os.path.join(YOLO_BASE_PATH, "coco.names")
YOLO_ENABLED = all(os.path.exists(p) for p in [YOLO_CFG_PATH, YOLO_WEIGHTS_PATH, YOLO_CLASSES_PATH])
OBJECT_DETECTION_DURATION = 15 # Seconds to run object detection before auto-closing

# Other file paths
DEFAULT_MUSIC_FILE_PATH = str(DOWNLOADS_DIR / "default_music.mp3") # Example, replace with a real file if needed
SCREENSHOT_SAVE_PATH = str(DOWNLOADS_DIR / "assistant_screenshot.png")
CHAT_HISTORY_EXPORT_PATH = str(DOWNLOADS_DIR / "assistant_chat_history.pdf") # Default save location

# --- Optional Feature Settings ---
TTS_ENGINE = "pyttsx3"  # Options: "pyttsx3", "sapi", "gtts"
AUDIO_PLAYER_COMMAND = "start" # Command for gTTS playback (Windows specific)

GEMINI_MODEL = "gemini-2.5-flash" # Or other compatible models

# Summarization Model (Requires transformers & torch/tensorflow)
SUMMARIZATION_MODEL = "facebook/bart-large-cnn"
# Check for library existence to enable/disable? Safer to rely on manual toggle or requirements install.
SUMMARIZATION_ENABLED = True # Set to False if dependencies aren't installed

# File Search Threshold (TF-IDF similarity)
FILE_SEARCH_THRESHOLD = 0.25 # Lowered slightly to catch more variations

# New Features Enabled Flags (Requires specific libraries)
CLIPBOARD_ENABLED = True # Requires pyperclip
WIKIPEDIA_ENABLED = True # Requires wikipedia
CALCULATOR_ENABLED = True # Requires simple eval or library
VOLUME_CONTROL_ENABLED = True # Requires pycaw (Windows only for pycaw)

# --- Logging Level ---
LOG_LEVEL = "INFO" # Options: DEBUG, INFO, WARNING, ERROR, CRITICAL