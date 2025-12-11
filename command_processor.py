# command_processor.py
"""
Processes recognized commands using an AI-first approach.
Sends user input to Gemini for intent recognition and parameter extraction,
then executes the corresponding feature based on the AI's structured response.
Handles conversational fallback and critical meta-commands directly.
"""

import logging
import config # For WAKE_WORD, API keys, feature flags, etc.
import features # Import the features module with action functions
import os
import re # For parsing AI response

# Conditional import for the AI model
try:
    import google.generativeai as genai
    # Check if the API key is actually provided and not just a placeholder
    if config.GENAI_API_KEY and "YOUR_" not in config.GENAI_API_KEY and len(config.GENAI_API_KEY) > 30:
         ai_model_available = True
         log_msg = "google-generativeai library found and API key seems present."
    else:
         ai_model_available = False
         log_msg = "google-generativeai library found, but API key is missing or looks like a placeholder in config.py. AI processing disabled."
    logging.info(log_msg)

except ImportError:
    genai = None
    ai_model_available = False
    logging.warning("google-generativeai library not found. AI processing disabled.")


# --- Globals ---
ai_model = None
conversation_history = []

# Simple state management dictionary (less critical with AI-first, but kept for potential use)
STATE = {
    "expecting_city_for_weather": False,
    "expecting_topic_for_news": False,
}

# Special command marker for stopping speech
STOP_SPEECH_COMMAND = "__STOP_SPEECH__"

log = logging.getLogger(__name__)

# --- AI Model Initialization & Context ---

# Define the INITIAL_CONTEXT with clear instructions for structured ACTION responses
try:
    # Safely access config attributes for context string
    yolo_status_str = f"Yes (Requires OpenCV/NumPy)" if getattr(config, 'YOLO_ENABLED', False) else "No"
    summarization_status_str = f"Yes (Requires Transformers/Torch)" if getattr(config, 'SUMMARIZATION_ENABLED', False) else "No"
    # Use basename for path in prompt for brevity
    search_folder_name = os.path.basename(getattr(config, 'SEARCH_BASE_FOLDER', 'Config Error'))
    file_search_avail_str = "Yes (Requires scikit-learn)" if features.nlp_search_available else "No"
    clipboard_avail_str = "Yes (Requires pyperclip)" if features.clipboard_available else "No"
    wiki_avail_str = "Yes (Requires wikipedia)" if features.wikipedia_api_available else "No"
    calc_avail_str = "Yes" if getattr(config, 'CALCULATOR_ENABLED', False) else "No"
    volume_avail_str = "Yes (Requires pycaw - Windows only)" if features.volume_control_available else "No"
except Exception as config_err:
     log.error(f"Error accessing config attributes for INITIAL_CONTEXT: {config_err}")
     yolo_status_str, summarization_status_str, search_folder_name, file_search_avail_str, \
     clipboard_avail_str, wiki_avail_str, calc_avail_str, volume_avail_str = ("Config Error",)*8

# --- UPDATED INITIAL CONTEXT ---
INITIAL_CONTEXT = f"""
You are a helpful, concise, and friendly personal desktop assistant named {config.WAKE_WORD.capitalize()}.
Your primary goal is to understand user commands and map them to specific actions I can perform.
Keep track of the conversation history provided for context.

**RESPONSE FORMATTING RULES:**

1.  **Identify Action Intent:** Analyze the user's latest query. If it clearly maps to one of the capabilities listed below, you MUST respond ONLY with a structured ACTION tag.
2.  **ACTION Tag Format:** `ACTION: [ACTION_TYPE] PARAM_NAME_1: [Value1] PARAM_NAME_2: [Value2] ...`
    *   `ACTION_TYPE` must be one of the types listed in the examples below (e.g., `OPEN_APP`, `GET_WEATHER`, `SEARCH_FILE`).
    *   Include ONLY the necessary parameters for that action.
    *   Do NOT add any conversational text, greetings, or explanations before or after the ACTION tag if you identify a specific action.
3.  **Conversational Fallback:** If the user's query is conversational (e.g., "hello", "how are you?"), a question you cannot answer with a specific action, or if the intent is unclear, you MUST respond ONLY using the format: `ACTION: [CONVERSATION] RESPONSE: [Your natural language reply here]`

**Capabilities & ACTION Examples:**

*   **Open Apps:** `ACTION: [OPEN_APP] APP_NAME: [Calculator]` (Handles Camera, Notepad, etc.)
*   **Open Websites:** `ACTION: [OPEN_WEBSITE] URL: [https://www.google.com]` (Handles youtube, wikipedia etc. - provide full URL if possible)
*   **Web Search:** `ACTION: [SEARCH_WEB] QUERY: [latest python news] PLATFORM: [google]` (Platforms: google, wikipedia, youtube)
*   **Get Time:** `ACTION: [GET_TIME]`
*   **Get Date:** `ACTION: [GET_DATE]`
*   **Get Weather:** `ACTION: [GET_WEATHER] CITY: [London]` (If no city mentioned, ask using CONVERSATION)
*   **Get News:** `ACTION: [GET_NEWS]` (Can optionally add `QUERY: [topic]` if specified)
*   **Get System Stats:** `ACTION: [GET_STATS]`
*   **Object Detection (Status: {yolo_status_str}):** `ACTION: [DETECT_OBJECTS]`
*   **Report Detected Objects:** `ACTION: [REPORT_OBJECTS]`
*   **File Search (Status: {file_search_avail_str}, Folder: '{search_folder_name}'):** `ACTION: [SEARCH_FILE] QUERY: [report Q1]`
*   **File Open:** `ACTION: [OPEN_FILE] FILENAME: [My Presentation.pptx]` (Use filename/path provided by user)
*   **File Summarize (Status: {summarization_status_str}):** `ACTION: [SUMMARIZE_FILE] FILENAME: [document_v2.pdf]`
*   **File Extract Text:** `ACTION: [EXTRACT_TEXT] FILENAME: [contract.docx]`
*   **Take Screenshot:** `ACTION: [TAKE_SCREENSHOT]`
*   **Play Music:** `ACTION: [PLAY_MUSIC]`
*   **Clipboard Read (Status: {clipboard_avail_str}):** `ACTION: [READ_CLIPBOARD]`
*   **Clipboard Write (Status: {clipboard_avail_str}):** `ACTION: [WRITE_CLIPBOARD] TEXT: [Text to copy]`
*   **Calculator (Status: {calc_avail_str}):** `ACTION: [CALCULATE] EXPRESSION: [5 * (10+3)]`
*   **Wikipedia Summary (Status: {wiki_avail_str}):** `ACTION: [WIKIPEDIA_SUMMARY] TOPIC: [Quantum Computing]`
*   **Volume Control (Status: {volume_avail_str}):** `ACTION: [SET_VOLUME] LEVEL: [75]` (Level is 0-100)

Remember to only output the ACTION tag for specific actions, and the CONVERSATION tag for everything else. Use the conversation history to understand context (e.g., if the user provides a city name after asking for weather).
If you didnt understand what user said, respond as i didnt understand and suggest what can you do.
"""
# --- End INITIAL_CONTEXT ---

def initialize_ai_model():
    """Initializes the Google Generative AI model."""
    global ai_model, conversation_history, ai_model_available
    if not ai_model_available or not genai:
        log.warning("AI model initialization skipped: library/key unavailable.")
        return

    try:
        # Configure with safety settings (optional, adjust as needed)
        safety_settings = [
            {"category": "HARM_CATEGORY_HARASSMENT", "threshold": "BLOCK_MEDIUM_AND_ABOVE"},
            {"category": "HARM_CATEGORY_HATE_SPEECH", "threshold": "BLOCK_MEDIUM_AND_ABOVE"},
            {"category": "HARM_CATEGORY_SEXUALLY_EXPLICIT", "threshold": "BLOCK_MEDIUM_AND_ABOVE"},
            {"category": "HARM_CATEGORY_DANGEROUS_CONTENT", "threshold": "BLOCK_MEDIUM_AND_ABOVE"},
        ]
        genai.configure(api_key=config.GENAI_API_KEY)
        ai_model = genai.GenerativeModel(config.GEMINI_MODEL, safety_settings=safety_settings)

        # Initialize conversation history
        conversation_history = [
            # IMPORTANT: Use the structured format expected by the API
            {'role': 'user', 'parts': [{'text': INITIAL_CONTEXT}]},
            {'role': 'model', 'parts': [{'text': "Okay, I understand the instructions and my capabilities. How can I help?"}]}
        ]
        log.info(f"Google Generative AI model '{config.GEMINI_MODEL}' initialized with context and safety settings.")
    except Exception as e:
        log.error(f"Failed to initialize Google Generative AI model: {e}", exc_info=True)
        ai_model = None
        ai_model_available = False


def get_ai_response(user_query):
    """Sends query and history to AI, returns AI's response string."""
    global ai_model, conversation_history
    if not ai_model:
        log.warning("AI model called but not available.")
        # Return a specific message indicating AI is offline
        return "ACTION: [CONVERSATION] RESPONSE: [My AI core is currently unavailable. I can only perform very basic keyword commands.]"

    # Add latest user query to history
    conversation_history.append({'role': 'user', 'parts': [{'text': user_query}]})

    # Limit history size
    max_history_turns = 10
    max_history_items = (max_history_turns * 2) + 1 # Context + N pairs
    if len(conversation_history) > max_history_items:
        conversation_history = [conversation_history[0]] + conversation_history[-max_history_items+1:]

    log.debug(f"Sending to AI. History length: {len(conversation_history)} items.")
    # Log the last few turns for debugging context issues
    if log.isEnabledFor(logging.DEBUG):
        log.debug("--- Sending History Snippet ---")
        for turn in conversation_history[-4:]: # Log last 4 turns
             role = turn.get('role','?')
             text = turn.get('parts', [{}])[0].get('text', '?')[:80] # First part, first 80 chars
             log.debug(f"  {role.upper()}: {text}...")
        log.debug("-------------------------------")

    try:
        # Ensure history format is strictly correct before sending
        valid_history = []
        for entry in conversation_history:
            if isinstance(entry, dict) and 'role' in entry and 'parts' in entry and isinstance(entry['parts'], list):
                 # Ensure all parts are dicts with 'text'
                 valid_parts = [{'text': p['text']} for p in entry['parts'] if isinstance(p, dict) and 'text' in p and isinstance(p['text'], str)]
                 if valid_parts: valid_history.append({'role': entry['role'], 'parts': valid_parts})
                 else: log.warning(f"Filtering out history entry with invalid parts: {entry}")
            else: log.warning(f"Filtering out history entry with invalid structure: {entry}")

        if not valid_history:
             return "Error: Failed to create valid history for AI."

        # Generate content with error handling for API issues
        # Use GenerationConfig for potential parameter tuning (temperature, etc.) if needed
        # generation_config = genai.types.GenerationConfig(temperature=0.7) # Example
        response = ai_model.generate_content(valid_history) #, generation_config=generation_config)

        # --- Process API Response ---
        ai_reply = ""
        # Check for valid candidates and text
        if response.candidates and hasattr(response, 'text') and response.text:
             ai_reply = response.text.strip()
             # Add valid AI reply to model history
             conversation_history.append({'role': 'model', 'parts': [{'text': ai_reply}]})
             log.info(f"AI Model Response Received: {ai_reply[:100]}...")
        else:
             # Handle blocked responses or errors more gracefully
             finish_reason = "N/A"
             safety_info = "N/A"
             if response.candidates:
                  try:
                       candidate = response.candidates[0]
                       finish_reason = getattr(candidate, 'finish_reason', 'UNKNOWN').name
                       safety_ratings = getattr(candidate, 'safety_ratings', [])
                       safety_info = ", ".join([f"{r.category.name}={r.probability.name}" for r in safety_ratings])
                  except Exception as parse_err:
                       log.warning(f"Error parsing response candidate details: {parse_err}")

             log.warning(f"AI response potentially blocked or empty. Finish Reason: {finish_reason}. Safety: [{safety_info}]. Prompt Feedback: {response.prompt_feedback}")
             # Provide a user-friendly message based on common reasons
             if finish_reason == 'SAFETY':
                  ai_reply = "ACTION: [CONVERSATION] RESPONSE: [I cannot provide a response due to safety guidelines.]"
             elif finish_reason == 'RECITATION':
                  ai_reply = "ACTION: [CONVERSATION] RESPONSE: [My response was blocked due to potential recitation issues.]"
             else: # Other/Unknown
                  ai_reply = "ACTION: [CONVERSATION] RESPONSE: [I'm sorry, I encountered an issue generating a response.]"

             # Critical: Do NOT add the problematic AI reply to history if it was blocked/empty
             # Remove the last user query that led to this problematic response
             if conversation_history and conversation_history[-1]['role'] == 'user':
                 conversation_history.pop()
                 log.debug("Removed last user query from history due to problematic AI response.")

        return ai_reply

    except Exception as e:
        log.error(f"Error during AI API call or processing: {e}", exc_info=True)
        # Attempt to remove last user query from history
        if conversation_history and conversation_history[-1]['role'] == 'user':
             conversation_history.pop()
        # Provide a clear error message to the user
        if "API key not valid" in str(e):
             return "ACTION: [CONVERSATION] RESPONSE: [My connection to the AI failed. Please check the API key configuration.]"
        else:
             return "ACTION: [CONVERSATION] RESPONSE: [Sorry, I couldn't connect to my AI core. Please try again later.]"


def parse_action_response(ai_response_text):
    """ Parses the AI's structured ACTION response. Returns (action_type, params_dict). """
    if not isinstance(ai_response_text, str) or not ai_response_text.startswith("ACTION:"):
        return None, None # Not a valid action response

    # Regex to capture ACTION_TYPE and the rest as params string
    # ACTION: [TYPE] PARAM1: [Value1] PARAM2: [Value2]
    match = re.match(r"ACTION:\s*\[(.*?)\]\s*(.*)", ai_response_text)
    if not match:
        log.warning(f"Could not parse ACTION tag structure: {ai_response_text}")
        return None, None

    action_type = match.group(1).strip().upper() # Standardize action type case
    params_str = match.group(2).strip()
    params = {}

    # Regex to capture PARAM_NAME: [Value] pairs
    # Allows brackets within the value, non-greedily matches value
    param_pattern = re.compile(r"(\w+):\s*\[(.*?)\]")
    found_params = param_pattern.findall(params_str)

    for key, value in found_params:
        params[key.upper()] = value.strip() # Standardize param key case

    # Handle the special case of CONVERSATION where the value is after RESPONSE:
    if action_type == "CONVERSATION" and not params and "RESPONSE:" in params_str:
         response_match = re.search(r"RESPONSE:\s*\[(.*)\]", params_str, re.DOTALL) # Allow multiline response
         if response_match:
              params["RESPONSE"] = response_match.group(1).strip()
         else: # Fallback if RESPONSE brackets missing/malformed
             params["RESPONSE"] = params_str.split("RESPONSE:", 1)[-1].strip()


    if not action_type:
         log.warning(f"Parsed ACTION tag but type was empty: {ai_response_text}")
         return None, None

    log.debug(f"Parsed Action: Type='{action_type}', Params={params}")
    return action_type, params


# --- Main Command Processing Function (AI-First) ---

def process_command(command: str):
    """
    AI-First command processing. Sends command to AI for intent/parameter extraction,
    then executes the corresponding feature function based on the parsed action.
    Directly handles critical meta-commands (stop, exit).
    """
    global conversation_history, STATE

    log.info(f"Processing command: '{command}'")
    original_command = command
    command_lower = command.lower().strip()
    response = "" # Final response to be spoken/returned
    executed_feature_successfully = False # Track successful feature execution

    # --- 1. Handle Critical Meta-Commands Directly ---
    stop_triggers = ["stop talking", "shut up", "cancel speech", "be quiet", "never mind stop"]
    exit_commands = ["shut down", "go offline", "exit", "quit"]

    if command_lower in stop_triggers:
        log.info("Stop speech meta-command detected.")
        return STOP_SPEECH_COMMAND # Special marker for main_app
    if command_lower in exit_commands:
        log.info("Exit meta-command detected.")
        response = "Goodbye! Shutting down now."
        # Don't update history for exit command
        return response # Return immediately for main_app exit check

    # --- 2. Send Command to AI for Intent Recognition ---
    if not ai_model_available:
         log.warning("AI model unavailable, cannot process command via NLU.")
         # Fallback to very basic keyword matching or just give error?
         # For now, return fallback response indicating AI issue.
         return features.fallback_response() + " (AI Core Offline)" # Append info

    ai_response_text = get_ai_response(original_command)
    action_type, params = parse_action_response(ai_response_text)

    # --- 3. Execute Action Based on Parsed Intent ---
    if action_type and action_type != "CONVERSATION":
        log.info(f"Attempting to execute AI-identified action: [{action_type}] with Params: {params}")
        try:
            # Map ACTION_TYPE to feature function call
            if action_type == "OPEN_APP" and "APP_NAME" in params:
                response = features.open_application(params["APP_NAME"])
            elif action_type == "OPEN_WEBSITE" and "URL" in params:
                response = features.open_website(params["URL"])
            elif action_type == "SEARCH_WEB" and "QUERY" in params:
                response = features.web_search(params["QUERY"], params.get("PLATFORM", "google"))
            elif action_type == "GET_TIME": response = features.get_time()
            elif action_type == "GET_DATE": response = features.get_date()
            elif action_type == "GET_WEATHER" and "CITY" in params:
                 response = features.get_weather(params["CITY"])
                 STATE["expecting_city_for_weather"] = False # Assume handled
            elif action_type == "GET_WEATHER" and "CITY" not in params:
                 # AI didn't get city, ask for it (handled by CONVERSATION case now)
                 response = features.get_weather() # Call feature which should ask
                 if isinstance(response, str) and "Which city" in response: STATE["expecting_city_for_weather"] = True
            elif action_type == "GET_NEWS": response = features.get_news(params.get("QUERY")) # Pass optional query
            elif action_type == "GET_STATS": response = features.get_system_stats()
            elif action_type == "DETECT_OBJECTS": response = features.run_object_detection_on_camera()
            elif action_type == "REPORT_OBJECTS": response = features.report_detected_objects()
            elif action_type == "SEARCH_FILE" and "QUERY" in params:
                 response, _ = features.search_local_files(params["QUERY"])
            elif action_type == "OPEN_FILE" and "FILENAME" in params:
                 response = features.open_local_file(params["FILENAME"])
            elif action_type == "SUMMARIZE_FILE" and "FILENAME" in params:
                 response = features.summarize_text_file(params["FILENAME"])
            elif action_type == "EXTRACT_TEXT" and "FILENAME" in params:
                 response = features.extract_text_from_file_wrapper(params["FILENAME"])
            elif action_type == "TAKE_SCREENSHOT": response = features.take_screenshot()
            elif action_type == "PLAY_MUSIC": response = features.play_music()
            elif action_type == "READ_CLIPBOARD": response = features.read_clipboard()
            elif action_type == "WRITE_CLIPBOARD" and "TEXT" in params:
                 response = features.write_to_clipboard(params["TEXT"])
            elif action_type == "CALCULATE" and "EXPRESSION" in params:
                 response = features.calculate_expression(params["EXPRESSION"])
            elif action_type == "WIKIPEDIA_SUMMARY" and "TOPIC" in params:
                 response = features.get_wikipedia_summary(params["TOPIC"])
            elif action_type == "SET_VOLUME" and "LEVEL" in params:
                 response = features.set_system_volume(params["LEVEL"])
            else:
                log.warning(f"Parsed action type '{action_type}' has no defined execution logic or missing params.")
                # Fallback to treating original AI response as conversational
                response = ai_response_text # Use the raw ACTION string as response (likely confusing)
                # Better fallback: indicate confusion
                # response = f"I understood you wanted action '{action_type}', but I couldn't process the details ({params})."

            # Check if the feature function returned a valid response (not None, etc.)
            if response is not None: # Check for None specifically if features might return it on error
                 executed_feature_successfully = True
            else:
                 log.error(f"Feature function for action '{action_type}' returned None.")
                 response = f"Sorry, there was an issue performing the action: {action_type}."
                 executed_feature_successfully = False # Mark as failed

        except Exception as exec_err:
             # Catch errors within the called feature function
             log.error(f"Error executing feature for AI action '{action_type}': {exec_err}", exc_info=True)
             response = f"Sorry, I encountered an error while trying to perform the action '{action_type.lower().replace('_',' ')}': {exec_err}"
             executed_feature_successfully = True # Handled the error, counts as feature execution attempt

    # --- 4. Handle Conversational Response from AI ---
    elif action_type == "CONVERSATION" and params and "RESPONSE" in params:
        response = params["RESPONSE"]
        log.info("Handling conversational response from AI.")
        # Don't set executed_feature = True for conversation
    elif ai_response_text and not action_type : # AI gave response, but not in expected ACTION format
         log.warning(f"AI response was not in expected ACTION format: {ai_response_text}")
         response = ai_response_text # Treat the raw response as conversational
    else: # No response from AI or parsing failed completely
         log.error(f"Failed to get or parse AI response for command: {original_command}")
         response = features.fallback_response() + " (AI Response Error)"


    # --- 5. Update History for Successful Feature Executions ---
    # History for AI conversations is handled within get_ai_response.
    # History for direct meta-commands (stop/exit) is skipped.
    # We only need to add history here if a feature was successfully run based on AI intent.
    if executed_feature_successfully and response:
         # Add the original user command and the *result* of the feature execution
         conversation_history.append({'role': 'user', 'parts': [{'text': original_command}]})
         conversation_history.append({'role': 'model', 'parts': [{'text': response}]})
         log.debug("Added feature execution result to history.")


    # --- 6. Final Safety Net ---
    if not response:
         log.error(f"Command processing reached end with no response determined for: {original_command}")
         response = features.fallback_response() # Ensure *something* is returned

    log.info(f"Final response determined for '{original_command}': '{str(response)[:100]}...'")
    return response


def get_conversation_history():
    """Returns a copy of the current conversation history."""
    # Return a copy to prevent external modification if needed elsewhere
    return list(conversation_history)