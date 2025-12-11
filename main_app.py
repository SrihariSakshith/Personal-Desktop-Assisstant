# main_app.py
"""
Main application file for the Intelligent Voice Assistant.
Handles the CustomTkinter UI, thread management for listening and speaking,
queue processing, command delegation, and overall application lifecycle.
Features a modern UI with a visualizer orb.
"""

import customtkinter as ctk
import tkinter # For constants like END
from tkinter import messagebox, filedialog
import threading
import queue
import logging
import time
import os
import sys
from PIL import Image # Required for CTkImage

# --- Import Backend Modules ---
try:
    import config
    import voice_handler
    import command_processor
    import features
    # Import pythoncom for main thread COM handling if using pyttsx3/sapi
    if sys.platform == "win32" and config.TTS_ENGINE.lower() in ["pyttsx3", "sapi"]:
         import pythoncom
    else:
         pythoncom = None # Define as None on other platforms or if not needed
except ImportError as e:
    print(f"FATAL ERROR: Failed to import required backend module: {e}")
    print("Please ensure config.py, voice_handler.py, command_processor.py, and features.py are present.")
    try: # Attempt to show a simple Tkinter error box
        import tkinter as tk_err; root_err = tk_err.Tk(); root_err.withdraw()
        messagebox.showerror("Import Error", f"Failed to import required backend module: {e}\nApplication cannot start.")
        root_err.destroy()
    except ImportError: pass
    sys.exit(1)

# --- Logging Setup ---
log_level_str = getattr(config, 'LOG_LEVEL', 'INFO').upper()
log_level = getattr(logging, log_level_str, logging.INFO)
log_formatter = logging.Formatter('%(asctime)s - %(name)s [%(levelname)s] - %(message)s')
root_logger = logging.getLogger()
root_logger.setLevel(log_level)
if root_logger.hasHandlers(): root_logger.handlers.clear()
stream_handler = logging.StreamHandler(sys.stdout)
stream_handler.setLevel(log_level)
stream_handler.setFormatter(log_formatter)
root_logger.addHandler(stream_handler)
# Optional File Handler setup
# ...
log = logging.getLogger(__name__)

# --- Set CustomTkinter Appearance ---
try:
    appearance = getattr(config, 'APP_APPEARANCE', 'System').lower()
    theme = getattr(config, 'APP_THEME', 'blue').lower()
    theme_path = os.path.join(os.path.dirname(__file__), f"{theme}.json")
    if os.path.exists(theme_path):
         ctk.set_default_color_theme(theme_path)
         log.info(f"UI Appearance: '{appearance}', Theme loaded from: '{theme}.json'.")
    else:
         ctk.set_default_color_theme(theme)
         log.info(f"UI Appearance: '{appearance}', Theme set to built-in: '{theme}'.")
    ctk.set_appearance_mode(appearance)

except Exception as theme_err:
     log.warning(f"Could not apply theme settings: {theme_err}. Using defaults.")
     ctk.set_appearance_mode("System")
     ctk.set_default_color_theme("blue")


class VoiceAssistantApp(ctk.CTk):
    """Main application class with a modern CustomTkinter UI."""

    APP_FONT = "Segoe UI"
    FONT_SIZE_NORMAL = 13
    FONT_SIZE_LARGE = 16
    FONT_SIZE_XL = 20

    # Visualizer Colors (Tuples for Light/Dark mode)
    COLOR_IDLE = ("gray70", "gray40")
    COLOR_LISTENING = ("#5DADE2", "#5DADE2") # Blue
    COLOR_PROCESSING = ("#F1C40F", "#F1C40F") # Yellow
    COLOR_SPEAKING = ("#48C9B0", "#48C9B0") # Teal
    COLOR_ERROR_STATE = ("#E74C3C", "#E74C3C") # Red (for status/visualizer error state)

    def __init__(self):
        super().__init__()

        self.title("Intelligent Voice Assistant")
        self.geometry("800x700")
        self.minsize(700, 600)

        log.info("Initializing Assistant Application...")

        # --- State Variables ---
        self.is_listening = False
        self.is_speaking = False
        self._is_processing = False
        self._has_error_state = False # Flag for visualizer error color
        self.listener_thread = None
        self.current_tts_thread = None
        self.stop_listener_event = threading.Event()
        self.command_queue = queue.Queue()
        self.status_queue = queue.Queue()
        self.chat_log = []
        self._closing_in_progress = False

        # --- Load Assets ---
        self.icon_mic_on = None
        self.icon_mic_off = None
        self.icon_stop = None
        self.icon_export = None
        self.load_icons()

        # --- Initialize Backend ---
        try:
            log.info("Initializing TTS Engine...")
            voice_handler.init_tts()
            log.info("Initializing AI Model...")
            command_processor.initialize_ai_model()
            log.info("Backend components initialized.")
        except Exception as init_err:
            log.critical(f"Backend Initialization Error: {init_err}", exc_info=True)
            messagebox.showerror("Init Error", f"Backend failed:\n{init_err}\nApp may malfunction.")
            self._has_error_state = True # Set error state for visualizer

        # --- GUI Setup ---
        log.info("Setting up GUI...")
        self.setup_gui()
        log.info("GUI setup complete.")

        # --- Start Background Processes ---
        log.info("Starting background listener...")
        if voice_handler.recognizer and voice_handler.microphone:
            self.start_listening()
        else:
             self.update_status_bar("ERROR: Mic/STT Failed!")
             self._has_error_state = True
             log.error("Listener start skipped.")
             self._update_listening_ui() # Ensure button state is correct

        self.after(100, self.process_queues) # Start queue processing

        # --- Shutdown Handler ---
        self.protocol("WM_DELETE_WINDOW", self.on_closing)
        log.debug("WM_DELETE_WINDOW protocol set.")

        # --- Initial Greeting ---
        initial_greeting = f"{config.WAKE_WORD.capitalize()}: Welcome! How can I assist you?"
        self.update_chat_display(initial_greeting, is_user=False)
        tts_ready = (config.TTS_ENGINE.lower() in ["pyttsx3", "sapi"] and voice_handler.tts_engine) or \
                    config.TTS_ENGINE.lower() == "gtts"
        if tts_ready and not self._has_error_state:
            self.speak_response("Welcome! How can I assist you today?")
        elif not tts_ready:
             log.warning("Skipping initial greeting: TTS not ready.")
             self.update_status_bar("Ready (TTS Disabled)")
             self._has_error_state = True # Indicate TTS issue visually
             self._update_speaking_ui() # Update UI state related to speaking
        else:
             self.update_status_bar("Ready") # No speech if other errors occurred

        # Initial visualizer state
        self._update_visualizer()

        log.info("Assistant Application UI Initialized and Running.")


    def load_icons(self):
         """Loads icons from the 'assets' folder."""
         # (Implementation remains the same as previous response)
         try:
              assets_dir = os.path.join(os.path.dirname(__file__), "assets")
              icon_size = (22, 22)
              path_on = os.path.join(assets_dir, "mic_on.png")
              path_off = os.path.join(assets_dir, "mic_off.png")
              if os.path.exists(path_on) and os.path.exists(path_off):
                   self.icon_mic_on = ctk.CTkImage(Image.open(path_on).resize(icon_size), size=icon_size)
                   self.icon_mic_off = ctk.CTkImage(Image.open(path_off).resize(icon_size), size=icon_size)
                   log.info("Mic icons loaded.")
              else: log.warning(f"Mic icons not found in '{assets_dir}'.")
              path_stop = os.path.join(assets_dir, "stop_icon.png") # Example name
              if os.path.exists(path_stop): self.icon_stop = ctk.CTkImage(Image.open(path_stop).resize(icon_size), size=icon_size)
              path_export = os.path.join(assets_dir, "export_icon.png") # Example name
              if os.path.exists(path_export): self.icon_export = ctk.CTkImage(Image.open(path_export).resize(icon_size), size=icon_size)
         except ImportError: log.error("Pillow not found, cannot load icons.")
         except Exception as e: log.error(f"Error loading icons: {e}", exc_info=True)
         # Ensure attributes exist
         if not hasattr(self, 'icon_mic_on'): self.icon_mic_on = None
         if not hasattr(self, 'icon_mic_off'): self.icon_mic_off = None
         if not hasattr(self, 'icon_stop'): self.icon_stop = None
         if not hasattr(self, 'icon_export'): self.icon_export = None


    def setup_gui(self):
        """Creates and configures the modern GUI using CustomTkinter."""
        # (GUI setup implementation remains the same as previous response, using the sidebar/orb layout)
        # --- Configure Main Window Grid ---
        self.grid_columnconfigure(1, weight=1) # Main content column expands
        self.grid_rowconfigure(0, weight=1) # Main content row expands
        self.grid_rowconfigure(1, weight=0) # Input row stays fixed height

        # --- Left Sidebar Frame ---
        sidebar_frame = ctk.CTkFrame(self, width=180, corner_radius=0)
        sidebar_frame.grid(row=0, column=0, rowspan=2, sticky="nsw")
        sidebar_frame.grid_rowconfigure(1, weight=0) # Title row
        sidebar_frame.grid_rowconfigure(2, weight=1) # Visualizer occupies center space
        sidebar_frame.grid_rowconfigure(3, weight=0) # Control buttons below visualizer
        sidebar_frame.grid_rowconfigure(4, weight=0)
        sidebar_frame.grid_rowconfigure(5, weight=1) # Spacer
        sidebar_frame.grid_rowconfigure(6, weight=0) # Quit button at bottom

        # App Title / Logo
        title_label = ctk.CTkLabel(sidebar_frame, text="AI Assisstant",
                                   font=ctk.CTkFont(family=self.APP_FONT, size=self.FONT_SIZE_XL, weight="bold"),
                                   text_color=ctk.ThemeManager.theme["CTkButton"]["fg_color"][1])
        title_label.grid(row=0, column=0, padx=20, pady=(20, 10))
        separator = ctk.CTkFrame(sidebar_frame, height=2, fg_color="gray50")
        separator.grid(row=1, column=0, padx=20, pady=0, sticky="ew")

        # --- Visualizer Orb ---
        orb_size = 100
        visualizer_container = ctk.CTkFrame(sidebar_frame, fg_color="transparent")
        visualizer_container.grid(row=2, column=0, padx=20, pady=30, sticky="nsew")
        visualizer_container.grid_columnconfigure(0, weight=1)
        visualizer_container.grid_rowconfigure(0, weight=1)
        self.visualizer_orb = ctk.CTkFrame(
            visualizer_container, width=orb_size, height=orb_size, corner_radius=orb_size // 2,
            fg_color=self.COLOR_IDLE, border_width=3, border_color=("gray60", "gray20")
        )
        self.visualizer_orb.grid(row=0, column=0)

        # --- Control Buttons in Sidebar ---
        button_font = ctk.CTkFont(family=self.APP_FONT, size=self.FONT_SIZE_NORMAL)
        button_height = 40
        # Mic Toggle Button
        mic_icon = self.icon_mic_off
        self.listen_button = ctk.CTkButton(
            sidebar_frame, text=" Listen", image=mic_icon, compound="left",
            command=self.toggle_listening, height=button_height, font=button_font, corner_radius=8
        )
        self.listen_button.grid(row=3, column=0, padx=20, pady=(10, 5), sticky="ew")
        # Stop Speaking Button
        self.stop_speak_button = ctk.CTkButton(
            sidebar_frame, text=" Stop", image=self.icon_stop, compound="left",
            command=self.interrupt_speech, state="disabled", height=button_height,
            font=button_font, corner_radius=8, fg_color=("#E0E0E0", "#505050"), hover_color=("#D0D0D0", "#606060")
        )
        self.stop_speak_button.grid(row=4, column=0, padx=20, pady=5, sticky="ew")
        # Export Chat Button (Moved down near Quit)
        export_button = ctk.CTkButton(
            sidebar_frame, text=" Export Chat", image=self.icon_export, compound="left",
            command=self.export_chat, height=button_height-5, font=button_font, corner_radius=8,
            fg_color=ctk.ThemeManager.theme["CTkButton"]["fg_color"][0],
            hover_color=ctk.ThemeManager.theme["CTkButton"]["hover_color"][0]
        )
        export_button.grid(row=5, column=0, padx=20, pady=(20,5), sticky="sew") # Use spacer above
        # Quit Button
        quit_button = ctk.CTkButton(
            sidebar_frame, text="Quit", command=self.on_closing, height=button_height-5,
            fg_color="#B03A2E", hover_color="#E74C3C", text_color=("gray90", "gray90"),
            corner_radius=8, font=ctk.CTkFont(family=self.APP_FONT, size=self.FONT_SIZE_NORMAL, weight="bold")
        )
        quit_button.grid(row=6, column=0, padx=20, pady=(5, 20), sticky="sew")

        # --- Main Content Area ---
        main_content_frame = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        main_content_frame.grid(row=0, column=1, rowspan=2, sticky="nsew", padx=(0, 10))
        main_content_frame.grid_columnconfigure(0, weight=1)
        main_content_frame.grid_rowconfigure(0, weight=0); main_content_frame.grid_rowconfigure(1, weight=1); main_content_frame.grid_rowconfigure(2, weight=0)
        # Status Label
        self.status_label = ctk.CTkLabel(main_content_frame, text="Status: Initializing...", anchor="w", justify="left", height=25, font=ctk.CTkFont(family=self.APP_FONT, size=12))
        self.status_label.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 0))
        # Chat Textbox
        self.chat_textbox = ctk.CTkTextbox(
            main_content_frame, wrap="word", state="disabled", corner_radius=8, border_width=1,
            font=ctk.CTkFont(family=self.APP_FONT, size=self.FONT_SIZE_NORMAL), border_color=("gray80", "gray25")
        )
        self.chat_textbox.grid(row=1, column=0, padx=10, pady=10, sticky="nsew")
        # Configure Tags
        user_color = "#85C1E9"; error_color = "#E74C3C"
        current_mode = ctk.get_appearance_mode()
        try: textbox_text_color_pair = ctk.ThemeManager.theme["CTkTextbox"]["text_color"]; assistant_color = textbox_text_color_pair[0 if current_mode == "white" else 1]
        except: assistant_color = "#ECECEC" if current_mode == "dark" else "#1F1F1F"
        self.chat_textbox.tag_config("user", foreground=user_color)
        self.chat_textbox.tag_config("assistant", foreground=assistant_color)
        self.chat_textbox.tag_config("error", foreground=error_color)

        # Input Frame
        input_outer_frame = ctk.CTkFrame(main_content_frame, fg_color="transparent")
        input_outer_frame.grid(row=2, column=0, padx=10, pady=(0, 10), sticky="ew")
        input_outer_frame.grid_columnconfigure(0, weight=1)
        input_inner_frame = ctk.CTkFrame(input_outer_frame, corner_radius=19, border_width=1)
        input_inner_frame.grid(row=0, column=0, sticky="ew")
        input_inner_frame.grid_columnconfigure(0, weight=1)
        self.text_entry = ctk.CTkEntry(
            input_inner_frame, placeholder_text="Ask me anything or type a command...", border_width=0,
            height=38, font=ctk.CTkFont(size=self.FONT_SIZE_NORMAL), fg_color="transparent"
        )
        self.text_entry.grid(row=0, column=0, padx=(15, 5), pady=4, sticky="ew")
        self.text_entry.bind("<Return>", self.send_text_command_event)
        send_button = ctk.CTkButton(
            input_inner_frame, text="Send", command=self.send_text_command, width=75, height=30, corner_radius=15
        )
        send_button.grid(row=0, column=1, padx=(5, 10), pady=4)
        # --- End GUI Setup ---


    # --- State Management & Visual Feedback ---

    # --- !! REFACTORED STATE UPDATES !! ---
    def _update_visualizer(self):
        """Sets the visualizer orb color based on current state. MUST run on main thread."""
        if not hasattr(self, 'visualizer_orb') or not self.visualizer_orb.winfo_exists(): return

        color_key = self.COLOR_IDLE # Default
        # Determine state with precedence: Error > Speaking > Processing > Listening > Idle
        if self._has_error_state: color_key = self.COLOR_ERROR_STATE
        elif self.is_speaking: color_key = self.COLOR_SPEAKING
        elif self._is_processing: color_key = self.COLOR_PROCESSING
        elif self.is_listening: color_key = self.COLOR_LISTENING

        # Get the specific color for the current appearance mode (Light/Dark)
        try:
            final_color = color_key[0] if ctk.get_appearance_mode() == "Dark" else color_key[1]
        except (IndexError, TypeError): # Fallback if color tuple is wrong
            log.warning(f"Invalid color tuple format for visualizer state. Using default.")
            final_color = self.COLOR_IDLE[0] if ctk.get_appearance_mode() == "Dark" else self.COLOR_IDLE[1]

        # Configure the orb's color
        try:
            self.visualizer_orb.configure(fg_color=final_color)
        except Exception as e:
            log.warning(f"Failed to update visualizer color: {e}")

    def _update_listening_ui(self):
        """Helper to update listening-related UI elements on main thread."""
        try:
            if hasattr(self, 'listening_indicator_label') and self.listening_indicator_label.winfo_exists():
                 active_color = "#5DADE2"; inactive_color = "gray"
                 self.listening_indicator_label.configure(text_color=active_color if self.is_listening else inactive_color)
            self._update_listen_button_state() # Updates button text/icon
            self._update_visualizer() # Update orb color
            log.debug(f"UI Updated: Listening state visually set to {self.is_listening}")
        except Exception as e:
             log.error(f"Error in _update_listening_ui: {e}", exc_info=True)

    def _update_speaking_ui(self):
        """Helper to update speaking-related UI elements on main thread."""
        try:
            if hasattr(self, 'stop_speak_button') and self.stop_speak_button.winfo_exists():
                 self.stop_speak_button.configure(state="normal" if self.is_speaking else "disabled")
            self._update_visualizer() # Update orb color
            log.debug(f"UI Updated: Speaking state visually set to {self.is_speaking}")
        except Exception as e:
             log.error(f"Error in _update_speaking_ui: {e}", exc_info=True)

    def _update_processing_ui(self):
        """Helper to update processing-related UI elements on main thread."""
        try:
            self._update_visualizer() # Update orb color based on _is_processing flag
            log.debug(f"UI Updated: Processing state visually set to {self._is_processing}")
        except Exception as e:
             log.error(f"Error in _update_processing_ui: {e}", exc_info=True)

    def set_listening_state(self, listening: bool):
        """Updates internal listening state and schedules UI update."""
        if self.is_listening == listening: return # Avoid redundant updates
        self.is_listening = listening
        # If stopping listening, also ensure processing state is false? Maybe not always.
        # Schedule the UI update
        self.after(0, self._update_listening_ui)

    def set_speaking_state(self, speaking: bool):
        """Updates internal speaking state and schedules UI update."""
        if self.is_speaking == speaking: return
        self.is_speaking = speaking
        if not speaking:
             self.current_tts_thread = None
             # If stopping speech, likely processing is also done
             if self._is_processing: self.set_processing_state(False) # Update processing state too
        # Schedule the UI update
        self.after(0, self._update_speaking_ui)

    def set_processing_state(self, processing: bool):
        """Updates internal processing state and schedules UI update."""
        if self._is_processing == processing: return
        self._is_processing = processing
        # Schedule the UI update
        self.after(0, self._update_processing_ui)

    def set_error_state(self, has_error: bool):
        """Updates internal error state and schedules UI update."""
        if self._has_error_state == has_error: return
        self._has_error_state = has_error
        self.after(0, self._update_visualizer) # Update orb for error color

    # --- End Refactored State Updates ---


    def _update_listen_button_state(self):
         """Updates the listening button text/icon (must run in main thread)."""
         # (Implementation remains the same)
         try:
             if self.is_listening:
                  mic_text = " Stop Listening"; mic_icon = self.icon_mic_on
             else:
                  mic_text = " Start Listening"; mic_icon = self.icon_mic_off
             if hasattr(self, 'listen_button') and self.listen_button.winfo_exists():
                 self.listen_button.configure(text=mic_text, image=mic_icon)
             else: log.warning("Listen button not found for state update.")
         except Exception as e: log.warning(f"Could not update listen button state: {e}")


    # --- Core Logic Methods ---

    def interrupt_speech(self):
        # (Implementation remains the same, calls set_speaking_state(False))
        if not self.is_speaking: return False
        log.info("Interrupting speech...")
        stopped = False
        try:
            if voice_handler.tts_engine and config.TTS_ENGINE.lower() in ["pyttsx3", "sapi"]:
                voice_handler.tts_engine.stop()
                stopped = True; log.info("Called engine.stop()")
            if stopped: self.set_speaking_state(False) # Schedule UI update
        except Exception as e:
            log.error(f"Error during interrupt_speech: {e}", exc_info=True)
            self.set_speaking_state(False) # Ensure state reset
        return stopped

    def speak_response(self, text_to_speak):
        # (Implementation remains the same, calls set_speaking_state(True))
        if not text_to_speak: log.warning("speak_response: empty text."); return
        engine_choice = config.TTS_ENGINE.lower()
        engine_ready = (engine_choice in ["pyttsx3", "sapi"] and voice_handler.tts_engine) or (engine_choice == "gtts")
        if not engine_ready:
             log.error(f"TTS Engine '{engine_choice}' not ready."); self.update_chat_display(f"[Error: TTS not ready]", is_error=True); self.update_status_bar("TTS Error!"); self.set_error_state(True); return
        if self.is_speaking: log.warning("speak_response while speaking. Interrupting."); self.interrupt_speech()
        self.set_speaking_state(True); self.update_status_bar("Speaking...")
        self.current_tts_thread = threading.Thread(target=voice_handler.speak_in_thread, args=(text_to_speak, self), daemon=True)
        self.current_tts_thread.start()

    def process_queues(self):
        # (Implementation mostly the same, uses set_listening_state)
        # Process Status Queue
        try:
            while not self.status_queue.empty():
                status = self.status_queue.get_nowait()
                self.update_status_bar(status)
                if "Listening..." in status: self.set_listening_state(True) # Schedule UI update
                elif "Listener stopped" in status: self.set_listening_state(False) # Schedule UI update
                elif "ERROR: Mic" in status or "Microphone disconnected" in status:
                    self.set_listening_state(False); self.set_error_state(True) # Set error state too
                    if self.is_listening: self.stop_listening() # Ensure listener is stopped
                elif "Speech service error" in status or "Recognition error" in status:
                     self.set_error_state(True) # Indicate temporary error
                elif "Processing..." in status: # Clear temporary error state when processing starts
                     self.set_error_state(False)
        except queue.Empty: pass
        except Exception as e: log.error(f"Error processing status queue: {e}", exc_info=True); self.set_error_state(True)

        # Process Command Queue
        try:
            while not self.command_queue.empty():
                command = self.command_queue.get_nowait()
                log.info(f"Voice command dequeued: '{command}'")
                interrupted = False
                if self.is_speaking: interrupted = self.interrupt_speech()
                delay = 100 if interrupted else 10
                self.after(delay, lambda cmd=command: self.process_new_command(cmd, "Voice"))
        except queue.Empty: pass
        except Exception as e: log.error(f"Error processing command queue: {e}", exc_info=True); self.set_error_state(True)

        # Schedule next check if not closing
        if not self._closing_in_progress: self.after(100, self.process_queues)

    def send_text_command_event(self, event):
        self.send_text_command()

    def send_text_command(self):
        # (Implementation mostly the same)
        command = self.text_entry.get().strip()
        if command:
            log.info(f"Text command entered: '{command}'")
            self.text_entry.delete(0, tkinter.END)
            interrupted = False
            if self.is_speaking: interrupted = self.interrupt_speech()
            delay = 100 if interrupted else 10
            self.after(delay, lambda cmd=command: self.process_new_command(cmd, "Text"))
        else: log.info("Empty text command ignored.")

    def process_new_command(self, command, source="Unknown"):
        # (Implementation mostly the same, uses set_processing_state)
        if self._closing_in_progress: return
        self.update_chat_display(f"You ({source}): {command}", is_user=True)
        self.update_status_bar(f"Processing: {command[:40]}...")
        self.set_processing_state(True); self.set_error_state(False) # Start processing, clear error state
        response_text = ""
        try:
            response_text = command_processor.process_command(command)
        except Exception as e:
             log.error(f"CRITICAL ERROR processing command '{command}': {e}", exc_info=True)
             response_text = f"Sorry, a critical error occurred: {e}"
             self.update_chat_display(f"System Error: {e}", is_error=True)
             self.set_error_state(True) # Set error state
        self.set_processing_state(False) # Finish processing

        # Handle Response
        if response_text == command_processor.STOP_SPEECH_COMMAND:
             log.info("Stop speech command processed.")
             self.interrupt_speech(); self.update_status_bar("Speech stopped.")
             return

        is_exit_response = isinstance(response_text, str) and "goodbye" in response_text.lower() and ("shutting down" in response_text.lower())
        if is_exit_response:
             log.info("Exit response detected, initiating shutdown.")
             self.update_chat_display(f"Assistant: {response_text}", is_user=False)
             if self.is_speaking: self.interrupt_speech()
             self.after(500, self.on_closing); return

        if response_text:
             is_error = isinstance(response_text, str) and ("sorry" in response_text.lower() or "error" in response_text.lower() or "fail" in response_text.lower() or "unable" in response_text.lower() or "cannot" in response_text.lower())
             if is_error: self.set_error_state(True) # Set error state if response indicates failure
             self.update_chat_display(f"Assistant: {response_text}", is_user=False, is_error=is_error)
             self.speak_response(response_text)
        else:
             log.warning(f"Processor returned empty/None for: {command}")
             fallback_msg = "Sorry, I couldn't determine a response."
             self.update_chat_display(f"Assistant: {fallback_msg}", is_user=False, is_error=True)
             self.set_error_state(True)

        # Reset status bar only if idle
        if not self.is_speaking and not is_exit_response: self.update_status_bar("Idle")


    # --- Listener Control ---
    def start_listening(self):
        # (Implementation remains the same, calls set_listening_state(True))
        if self.is_listening: log.warning("Listener already running."); return
        if not voice_handler.recognizer or not voice_handler.microphone:
             messagebox.showerror("Voice Error", "Mic/STT failed init.", parent=self)
             self.update_status_bar("ERROR: Mic/STT Failed!"); self.set_error_state(True); return
        try:
             with voice_handler.sr.Microphone() as source: pass
             log.info("Mic check passed.")
        except Exception as e:
             log.error(f"Mic hardware check failed: {e}", exc_info=True)
             messagebox.showerror("Mic Error", f"Cannot access microphone.\n{e}", parent=self)
             self.update_status_bar("ERROR: Mic Check Failed!"); self.set_error_state(True); return
        self.stop_listener_event.clear()
        self.listener_thread = threading.Thread(target=voice_handler.listen_continuously, args=(self.command_queue, self.status_queue, self.stop_listener_event), daemon=True)
        self.listener_thread.start()
        self.set_listening_state(True); self.set_error_state(False) # Clear error on successful start
        self.update_status_bar("Listener starting...")
        log.info("Listener thread start initiated.")

    def stop_listening(self):
        # (Implementation remains the same, calls set_listening_state(False))
        if not self.is_listening or not self.listener_thread or not self.listener_thread.is_alive():
            log.info("Listener stop requested but not running/stopped.")
            self.set_listening_state(False)
            self.update_status_bar("Listener stopped.")
            return
        self.stop_listener_event.set()
        log.info("Stop event set for listener thread.")
        self.set_listening_state(False)


    def toggle_listening(self):
        if self.is_listening: self.stop_listening()
        else: self.start_listening()


    # --- Utility Methods ---
    def update_chat_display(self, message, is_user=False, is_error=False):
        # (Implementation remains the same, uses tkinter.END)
        if not message or not hasattr(self, 'chat_textbox') or not self.chat_textbox.winfo_exists(): return
        log.debug(f"Queueing chat update: {'User' if is_user else 'Assistant'}: {message[:60]}...")
        try:
            def do_update():
                try:
                    tag = "error" if is_error else ("user" if is_user else "assistant")
                    self.chat_textbox.configure(state="normal")
                    self.chat_textbox.insert(tkinter.END, message + '\n\n', (tag,)) # Use tkinter constant
                    self.chat_textbox.configure(state="disabled")
                    self.chat_textbox.see(tkinter.END)
                    self.chat_log.append(message) # Append to simple list log
                except tkinter.TclError as e:
                    if "invalid command name" in str(e): log.warning("Chat update failed, widget destroyed.")
                    else: log.error(f"TclError updating chat: {e}", exc_info=True)
                except Exception as e: log.error(f"Unexpected error updating chat: {e}", exc_info=True)
            self.after(0, do_update) # Schedule update
        except Exception as schedule_err: log.error(f"Error scheduling chat update: {schedule_err}", exc_info=True)

    def update_status_bar(self, status):
        # (Implementation remains the same)
        if not status or not hasattr(self, 'status_label') or not self.status_label.winfo_exists(): return
        log.debug(f"Queueing status bar update: {status}")
        try:
             max_len = 100; display_status = status if len(status) <= max_len else status[:max_len-3] + "..."
             self.after(0, lambda s=display_status: self.status_label.configure(text=f"Status: {s}"))
        except Exception as e: log.error(f"Error scheduling status bar update: {e}", exc_info=True)

    def export_chat(self):
        # (Implementation remains the same)
        log.info("Export chat initiated.")
        if not self.chat_log: messagebox.showinfo("Export Chat", "History empty.", parent=self); return
        default_filename = f"AssistantChat_{time.strftime('%Y%m%d_%H%M%S')}.pdf"
        initial_dir = os.path.dirname(config.CHAT_HISTORY_EXPORT_PATH) or os.getcwd()
        file_path = filedialog.asksaveasfilename(parent=self, title="Save Chat As...", initialdir=initial_dir, initialfile=default_filename, defaultextension=".pdf", filetypes=[("PDF", "*.pdf"), ("All", "*.*")])
        if not file_path: log.info("Chat export cancelled."); return
        try:
             result_message = features.export_chat_history(self.chat_log, filename=file_path)
             messagebox.showinfo("Export Successful", result_message, parent=self)
             log.info(f"Chat exported to {file_path}")
        except Exception as e:
             log.error(f"Failed export to {file_path}: {e}", exc_info=True)
             messagebox.showerror("Export Error", f"Export failed.\n{e}", parent=self)

    def on_closing(self):
        # (Implementation remains the same)
        if self._closing_in_progress: return
        log.info("Shutdown sequence initiated...")
        self._closing_in_progress = True
        self.update_status_bar("Shutting down...")
        if self.is_listening: self.stop_listening()
        if self.is_speaking: self.interrupt_speech()
        self.update(); log.debug("Pausing for threads..."); time.sleep(0.3)
        threads = [(self.listener_thread, "Listener", 1.0), (self.current_tts_thread, "TTS", 0.5)]
        for thread, name, timeout in threads:
            if thread and thread.is_alive():
                 log.info(f"Waiting max {timeout}s for {name} thread..."); thread.join(timeout=timeout)
                 if thread.is_alive(): log.warning(f"{name} thread did not exit cleanly.")
        if pythoncom and config.TTS_ENGINE.lower() in ["pyttsx3", "sapi"]:
            try: log.debug("Attempting main thread COM Uninitialize."); pythoncom.CoUninitialize()
            except Exception as e: log.debug(f"COM Uninitialize failed: {e}")
        log.info("Destroying main window.")
        self.destroy()
        log.info("Application shutdown sequence complete.")


# --- Main Execution Block ---
if __name__ == "__main__":
    log.info("-" * 55)
    log.info("--- Starting Intelligent Voice Assistant Application ---")
    log.info("-" * 55)
    com_initialized_main = False
    if pythoncom and config.TTS_ENGINE.lower() in ["pyttsx3", "sapi"]:
        try: pythoncom.CoInitialize(); log.debug("COM Initialized early."); com_initialized_main = True
        except Exception as e: log.debug(f"Early COM CoInitialize raised: {e}")
    try:
        app = VoiceAssistantApp()
        app.mainloop()
    except Exception as main_err:
         log.critical(f"Unhandled exception in main loop: {main_err}", exc_info=True)
         try: messagebox.showerror("Fatal Error", f"Critical error:\n{main_err}\nApp will exit.")
         except: pass
    if pythoncom and com_initialized_main:
        try: log.debug("Final COM Uninitialization attempt."); pythoncom.CoUninitialize()
        except Exception as e: log.debug(f"Final COM Uninitialize failed: {e}")
    log.info("--- Intelligent Voice Assistant Application Finished ---")
    sys.exit(0)