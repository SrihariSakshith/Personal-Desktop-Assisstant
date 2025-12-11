# voice_handler.py
"""
Handles Speech-to-Text (STT) using continuous listening and
Text-to-Speech (TTS) with interruptible playback in a separate thread.
"""

import speech_recognition as sr
import pyttsx3
import pythoncom # Needed for pyttsx3/SAPI on Windows in threads
import logging
import queue
import threading
import os
import sys
import subprocess
from gtts import gTTS # Only used if config selects it

# Assuming 'config' provides necessary settings like TTS_ENGINE, WAKE_WORD, LOG_LEVEL
import config

# --- Logging Setup ---
# Use the root logger configured in main_app.py if possible,
# otherwise configure locally. Getting logger by name is safer.
log = logging.getLogger(__name__)
# Basic config in case this module is run standalone or before main config
if not logging.getLogger().hasHandlers():
     logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(name)s [%(levelname)s] - %(message)s')


# --- TTS Setup ---
tts_engine = None # Module-level variable for the TTS engine instance
tts_lock = threading.Lock() # Lock primarily for engine initialization/property changes if needed

def init_tts():
    """
    Initializes the chosen TTS engine based on config.TTS_ENGINE.
    Should be called once at application startup from the main thread.
    Handles COM initialization for the main thread if required by the engine.
    """
    global tts_engine
    # Prevent re-initialization if already done
    if tts_engine and config.TTS_ENGINE.lower() != "gtts":
        log.info(f"TTS engine ({config.TTS_ENGINE}) already initialized.")
        return

    engine_choice = config.TTS_ENGINE.lower()
    log.info(f"Initializing TTS engine: {engine_choice}")

    # CoInitialize COM for the main thread IF using pyttsx3/sapi.
    # This is needed because the engine object is created on the main thread.
    needs_main_com = sys.platform == "win32" and engine_choice in ["pyttsx3", "sapi"]
    if needs_main_com:
        try:
            # Check if pythoncom was imported (it should be if platform is win32 and engine needs it)
            if pythoncom:
                 pythoncom.CoInitialize()
                 log.debug("COM Initialized on main thread for TTS engine setup.")
            else:
                 log.warning("Attempting to use COM-based TTS engine but pythoncom failed to import.")
        except Exception as e:
            # This might fail benignly if already initialized.
            log.debug(f"COM CoInitialize on main thread raised (might be okay): {e}")

    try:
        if engine_choice == "pyttsx3":
            # Check if pyttsx3 is available
            if not pyttsx3: raise ImportError("pyttsx3 library not found.")
            tts_engine = pyttsx3.init()
            tts_engine.setProperty('volume', 1.0) # Set default volume
            log.debug(f"pyttsx3 engine properties: Rate={tts_engine.getProperty('rate')}, Voice={tts_engine.getProperty('voice')}")
        elif engine_choice == "sapi":
            if sys.platform != "win32":
                 log.error("SAPI TTS engine is only available on Windows.")
                 tts_engine = None
            else:
                 try:
                      import win32com.client
                      tts_engine = win32com.client.Dispatch("SAPI.SpVoice")
                 except ImportError:
                      log.error("SAPI engine selected, but 'pywin32' library not found. Install it via 'pip install pywin32'.")
                      tts_engine = None
                 except Exception as sapi_e:
                      log.error(f"Failed to dispatch SAPI.SpVoice COM object: {sapi_e}")
                      tts_engine = None
        elif engine_choice == "gtts":
            # Check for gTTS library
            if not gTTS: raise ImportError("gTTS library not found.")
            # Create sounds directory if it doesn't exist
            sounds_dir = "./sounds"
            if not os.path.exists(sounds_dir):
                try:
                    os.makedirs(sounds_dir)
                    log.info(f"Created directory for gTTS output: {sounds_dir}")
                except OSError as e:
                    log.error(f"Failed to create ./sounds directory for gTTS: {e}")
            log.info("gTTS selected. Note: Speech interruption requires killing the player process.")
            tts_engine = None # Mark that standard stop() won't work
        else:
            log.error(f"Unsupported TTS engine specified in config: '{config.TTS_ENGINE}'")
            tts_engine = None

        # Final check and confirmation log
        if (engine_choice in ["pyttsx3", "sapi"] and tts_engine) or engine_choice == "gtts":
             log.info(f"TTS Engine '{engine_choice}' initialized successfully.")
        else:
             log.error(f"Failed to initialize TTS engine '{engine_choice}'. TTS will likely be disabled.")

    except Exception as e:
        log.critical(f"Critical error during TTS initialization for engine '{engine_choice}': {e}", exc_info=True)
        tts_engine = None


# --- THIS IS THE MISSING FUNCTION ---
def speak_in_thread(text, app_instance):
    """
    Target function to run TTS in a separate thread.
    Handles engine-specific logic and COM initialization/uninitialization for the thread.
    Uses app_instance.root.after to safely update GUI state.
    """
    global tts_engine # Access the shared engine instance

    engine_choice = config.TTS_ENGINE.lower()
    interrupted = False
    # Determine if COM is needed for this thread based on OS and engine
    needs_com = sys.platform == "win32" and engine_choice in ["pyttsx3", "sapi"]

    # --- Pre-speech Checks ---
    if not text or not isinstance(text, str):
        log.warning(f"speak_in_thread called with invalid text: {text}")
        if app_instance and hasattr(app_instance, 'set_speaking_state'):
             app_instance.after(0, app_instance.set_speaking_state, False)
        return

    # Check engine readiness
    if engine_choice in ["pyttsx3", "sapi"] and not tts_engine:
         log.error(f"TTS engine '{engine_choice}' required but not initialized. Cannot speak.")
         if app_instance: app_instance.after(0, app_instance.set_speaking_state, False)
         return

    # --- Thread COM Initialization ---
    com_initialized_thread = False
    if needs_com and pythoncom:
        try:
            pythoncom.CoInitialize()
            log.debug("COM Initialized on TTS thread.")
            com_initialized_thread = True
        except Exception as e:
            log.debug(f"COM CoInitialize on TTS thread raised (might be okay if already init): {e}")

    # --- Speech Execution ---
    try:
        log.info(f"TTS Thread: Starting speech for '{text[:60]}...' (Engine: {engine_choice})")

        if engine_choice == "pyttsx3":
            # Acquire lock? Might prevent issues if stop() is called concurrently with property changes
            # though runAndWait should block sufficiently for simple cases.
            # with tts_lock:
            tts_engine.say(text)
            tts_engine.runAndWait() # Blocks this thread. stop() called from main thread interrupts it.
        elif engine_choice == "sapi":
            # with tts_lock:
            # Flag 1 is SPF_IS_FILENAME, use 0 for default sync or 1 for async if supported? Check docs.
            # Assume sync (default flag 0) which blocks this thread.
            tts_engine.Speak(text, 0)
        elif engine_choice == "gtts":
            try:
                if not gTTS: raise RuntimeError("gTTS library unavailable.")
                output = gTTS(text=text, lang="en", slow=False)
                # Ensure sounds directory exists
                sounds_dir = "./sounds"
                if not os.path.isdir(sounds_dir): os.makedirs(sounds_dir, exist_ok=True)
                output_path = os.path.join(sounds_dir, "output_tts.mp3")
                output.save(output_path)

                player_cmd_str = getattr(config, 'AUDIO_PLAYER_COMMAND', 'start') # Get command from config
                # Use shell=True carefully, especially on non-Windows with 'start'
                use_shell = sys.platform == "win32" and player_cmd_str == 'start'
                player_cmd_list = [player_cmd_str, output_path] if not use_shell else f"{player_cmd_str} \"{output_path}\""

                log.debug(f"Running gTTS player command: {player_cmd_list}")
                # Note: Interrupting this requires storing the process handle in main_app
                # and calling process.terminate()
                process = subprocess.Popen(player_cmd_list, shell=use_shell)
                process.wait() # Wait for audio player to finish
                log.debug(f"gTTS player process finished (Code: {process.returncode}).")

            except Exception as gtts_e:
                 log.error(f"Error during gTTS generation or playback: {gtts_e}", exc_info=True)


    except RuntimeError as e:
         # pyttsx3 raises RuntimeError if stop() is called during runAndWait
         if "stop" in str(e).lower():
              log.info("TTS Thread: Speech explicitly stopped (RuntimeError: stop).")
              interrupted = True
         else:
              log.error(f"TTS Thread: Runtime error during speech: {e}", exc_info=True)
    except AttributeError as e:
         # Catch potential errors if tts_engine became None unexpectedly
         log.error(f"TTS Thread: Attribute error (likely engine issue): {e}", exc_info=True)
    except Exception as e:
        log.error(f"TTS Thread: Unexpected error during speech execution: {e}", exc_info=True)

    # --- Thread Cleanup and State Update ---
    finally:
        # Use root.after to safely schedule the GUI state update on the main thread
        if app_instance and hasattr(app_instance, 'set_speaking_state'):
            app_instance.after(0, app_instance.set_speaking_state, False)
        log.info(f"TTS Thread: Finished speaking {'(interrupted)' if interrupted else ''}.")

        # Uninitialize COM for this thread if it was initialized here
        if com_initialized_thread and pythoncom:
            try:
                 pythoncom.CoUninitialize()
                 log.debug("COM Uninitialized on TTS thread.")
            except Exception as e:
                 log.error(f"Error during COM CoUninitialize on TTS thread: {e}")
# --- END OF speak_in_thread FUNCTION ---


# --- STT Setup ---
# Initialize recognizer and microphone, handling potential errors
try:
    recognizer = sr.Recognizer()
    # Configure recognizer properties (adjust as needed)
    recognizer.energy_threshold = 4000 # Default is 300, increase if background noise is high
    recognizer.pause_threshold = 0.8 # Seconds of silence before considering phrase complete
    recognizer.dynamic_energy_threshold = True # Adapts energy threshold to ambient noise
    log.info("SpeechRecognition Recognizer initialized.")

    try:
        microphone = sr.Microphone()
        log.info("Microphone instance created.")
        # Adjust for ambient noise at startup
        with microphone as source:
            log.info("Adjusting for ambient noise... Please wait a moment.")
            recognizer.adjust_for_ambient_noise(source, duration=1.0)
            log.info(f"Ambient noise adjustment complete. Energy threshold set to: {recognizer.energy_threshold:.2f}")
    except sr.WaitTimeoutError:
         log.warning("No speech detected during ambient noise adjustment period.")
    except Exception as mic_init_err:
         log.error(f"Microphone Initialization/Adjustment Error: {mic_init_err}. Check microphone connection/permissions.", exc_info=True)
         microphone = None # Mark microphone as unavailable

except ImportError:
     log.critical("SpeechRecognition library not found. Please install it (`pip install SpeechRecognition`). Voice input disabled.")
     recognizer = None
     microphone = None
except Exception as sr_init_err:
     log.critical(f"Failed to initialize SpeechRecognition: {sr_init_err}. Voice input disabled.", exc_info=True)
     recognizer = None
     microphone = None


def listen_continuously(command_queue: queue.Queue, status_queue: queue.Queue, stop_event: threading.Event):
    """
    Listens continuously in a background thread for the wake word and command.
    Uses Google Web Speech API via speech_recognition library.
    Handles microphone errors and puts recognized commands/status updates onto queues.
    """
    if not recognizer or not microphone:
        log.error("Listener thread cannot start: Speech recognizer or microphone not initialized.")
        status_queue.put("ERROR: Mic/STT Failed Init!")
        return # Exit thread if prerequisites missing

    log.info("Listener thread started and running.")
    status_queue.put("Listener ready.")

    # COM initialization usually not needed here unless calling speak() directly
    # if sys.platform == "win32" and config.TTS_ENGINE.lower() in ["pyttsx3", "sapi"] and pythoncom:
    #      pythoncom.CoInitialize()

    while not stop_event.is_set():
        audio = None # Reset audio object
        try:
            with microphone as source:
                # Indicate listening state via status queue
                status_queue.put("Listening...")
                log.debug("Listener: Actively listening for audio...")
                try:
                    # Listen for audio input with timeout
                    audio = recognizer.listen(source, timeout=5, phrase_time_limit=10)
                    log.debug("Listener: Audio chunk received.")
                except sr.WaitTimeoutError:
                    # No speech detected, loop continues silently
                    log.debug("Listener: Timeout waiting for speech.")
                    continue # Go back to listening
                except sr.exceptions.AudioTimeoutError:
                     log.warning("Listener: AudioTimeoutError during listen().")
                     continue # Try listening again

            # --- Process the received audio ---
            if audio:
                status_queue.put("Processing...")
                log.debug("Listener: Processing received audio...")
                try:
                    # Recognize speech using Google Web Speech API
                    text = recognizer.recognize_google(audio, language="en-in") # Or other languages like "en-US"
                    text_lower = text.lower() # Convert to lowercase for matching
                    log.info(f"Listener: Heard: '{text}'")

                    # Check for wake word activation (at the start of the phrase)
                    wake_word = config.WAKE_WORD.lower()
                    if text_lower.startswith(wake_word):
                        command = text[len(wake_word):].strip() # Extract command part
                        if command:
                            log.info(f"Listener: Wake word detected, Command: '{command}'")
                            command_queue.put(command) # Send command to main thread
                            status_queue.put("Command received!")
                        else:
                            log.info(f"Listener: Wake word heard, but no command followed.")
                            status_queue.put(f"Yes? (Heard '{wake_word}')")
                            # Optional: Add voice prompt asking for command?

                    # Optional: Check if wake word is *anywhere* in text (more complex)
                    # elif wake_word in text_lower:
                    #    log.debug(f"Wake word '{wake_word}' heard mid-phrase. Needs parsing.")
                    #    # Requires more logic to extract command relative to wake word
                    #    pass # For now, ignore if not at start

                    else:
                         log.debug(f"Listener: Heard text, but wake word '{wake_word}' not at start.")

                except sr.UnknownValueError:
                    log.debug("Listener: Google Speech Recognition could not understand audio.")
                    status_queue.put("Could not understand...")
                except sr.RequestError as e:
                    log.error(f"Listener: Could not reach Google Speech Recognition service; {e}")
                    status_queue.put("Speech service error.")
                except Exception as rec_err:
                    log.error(f"Listener: Unexpected error during recognition: {rec_err}", exc_info=True)
                    status_queue.put("Recognition error.")
            # else: Audio was None (e.g., timeout), loop continues

        except OSError as e:
            # Handle critical microphone hardware/access errors
            error_str = str(e).lower()
            if "invalid input device" in error_str or "no default input device" in error_str or "device unavailable" in error_str:
                 log.critical(f"FATAL MICROPHONE ERROR: {e}. Stopping listener thread.", exc_info=True)
                 status_queue.put("ERROR: Microphone Disconnected?")
                 # Consider trying to speak the error if TTS works
                 # try: speak_in_thread("Fatal microphone error.", None) # Need app instance or direct call
                 # except: pass
                 stop_event.set() # Stop the loop permanently
                 break # Exit loop immediately
            else: # Other OS errors related to microphone
                 log.error(f"Microphone OS error encountered: {e}", exc_info=True)
                 status_queue.put("Mic access error.")
                 threading.sleep(3) # Pause before retrying
        except Exception as loop_err:
            # Catch-all for other unexpected errors in the main listening loop
            log.error(f"Unexpected error in listener loop: {loop_err}", exc_info=True)
            status_queue.put("Listener loop error.")
            threading.sleep(2) # Pause before retrying

    # --- Loop End ---
    log.info("Listener thread received stop signal and is terminating.")
    status_queue.put("Listener stopped.")

    # COM uninitialization usually not needed here unless speak() was called directly
    # if sys.platform == "win32" and config.TTS_ENGINE.lower() in ["pyttsx3", "sapi"] and pythoncom:
    #      pythoncom.CoUninitialize()