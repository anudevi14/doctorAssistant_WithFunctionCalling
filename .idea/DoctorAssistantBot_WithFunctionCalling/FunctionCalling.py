import sqlite3
import os
import json
from datetime import datetime, timedelta, date # Keep date for LLM's context of current date
from openai import OpenAI

# Initialize OpenAI client (replace with your actual API key handling if needed)
client = OpenAI(api_key = "Your API Key")

DB_NAME = 'doctors_clinic.db'

WEEKDAY_MAP = {
    0: 'Monday', 1: 'Tuesday', 2: 'Wednesday', 3: 'Thursday',
    4: 'Friday', 5: 'Saturday', 6: 'Sunday',
}

# --- Helper Function for Doctor Name Resolution (remains the same) ---
def _resolve_doctor_name_to_id(user_provided_name: str) -> tuple[int | None, str | None, str]:
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()
    normalized_input = user_provided_name.lower().replace("dr.", "").strip()

    cursor.execute("SELECT id, name FROM doctors WHERE lower(name) = ? OR lower(replace(name, 'dr. ', '')) = ?",
                   (user_provided_name.lower(), normalized_input))
    exact_match = cursor.fetchone()

    if exact_match:
        conn.close()
        return exact_match[0], exact_match[1], "found_exact"

    cursor.execute("SELECT id, name FROM doctors WHERE lower(name) LIKE ? || '%' OR lower(replace(name, 'dr. ', '')) LIKE ? || '%'",
                   (user_provided_name.lower(), normalized_input))

    partial_matches = cursor.fetchall()

    if len(partial_matches) == 1:
        conn.close()
        return partial_matches[0][0], partial_matches[0][1], "found_partial_unique"
    elif len(partial_matches) > 1:
        matched_names = [name for id, name in partial_matches]
        conn.close()
        return None, matched_names, "multiple_matches"

    conn.close()
    return None, None, "not_found"

# --- Functions for OpenAI to call (Database Interactions) ---

# get_doctor_availability remains the same
def get_doctor_availability(doctor_name: str, date: str = None):
    """
    Checks the general availability of a specific doctor based on weekdays, or for a specific date.
    If a date is provided (in YYYY-MM-DD format by the AI), it returns availability for that specific weekday.
    Otherwise, it returns general weekly availability.
    Can handle partial doctor names (e.g., 'Anya' for 'Dr. Anya Sharma'), but might ask for clarification if ambiguous.
    """
    doctor_id, resolved_name, status = _resolve_doctor_name_to_id(doctor_name)

    if status == "not_found":
        return f"Dr. {doctor_name} was not found in our records. Please check the spelling or try a different name."
    elif status == "multiple_matches":
        return f"Multiple doctors match '{doctor_name}'. Do you mean one of: {'; '.join(resolved_name)}?"
    elif status == "multiple_exact_matches":
        return f"An internal error occurred: Multiple exact matches found for Dr. {doctor_name}. Please contact support."


    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    if date:
        try:
            dt_object = datetime.strptime(date, "%Y-%m-%d")
            target_weekday = WEEKDAY_MAP.get(dt_object.weekday())

            if not target_weekday:
                conn.close()
                return f"Could not determine weekday for date {date}."

            cursor.execute(
                "SELECT start_time, end_time FROM doctor_availability WHERE doctor_id = ? AND weekday = ? ORDER BY start_time",
                (doctor_id, target_weekday)
            )
            availability_slots = cursor.fetchall()

            if availability_slots:
                conn.close()
                slots_str = [f"{start}-{end}" for start, end in availability_slots]
                return f"Dr. {resolved_name} is generally available on {target_weekday}s ({date}) from: {'; '.join(slots_str)}."
            else:
                conn.close()
                return f"Dr. {resolved_name} has no general availability scheduled for {target_weekday}s."
        except ValueError:
            conn.close()
            return f"Invalid date format provided for availability check: {date}. Please ensure it's YYYY-MM-DD."
    else:
        weekday_order_clause = """
            CASE weekday
                WHEN 'Monday' THEN 1
                WHEN 'Tuesday' THEN 2
                WHEN 'Wednesday' THEN 3
                WHEN 'Thursday' THEN 4
                WHEN 'Friday' THEN 5
                WHEN 'Saturday' THEN 6
                WHEN 'Sunday' THEN 7
            END
        """
        cursor.execute(
            f"SELECT weekday, start_time, end_time FROM doctor_availability WHERE doctor_id = ? ORDER BY {weekday_order_clause}, start_time",
            (doctor_id,)
        )
        all_availability = {}
        for weekday, start, end in cursor.fetchall():
            all_availability.setdefault(weekday, []).append(f"{start}-{end}")

        if all_availability:
            availability_str_parts = []
            for wd_name in [WEEKDAY_MAP[i] for i in range(7) if WEEKDAY_MAP[i] in all_availability]:
                availability_str_parts.append(f"{wd_name}s: {'; '.join(all_availability[wd_name])}")
            conn.close()
            return f"Dr. {resolved_name}'s general weekly availability: {' '.join(availability_str_parts)}"
        else:
            conn.close()
            return f"No general weekly availability found for Dr. {resolved_name}."


def book_appointment(doctor_name: str, date: str, time: str, patient_name: str):
    """
    Attempts to book an appointment for a doctor at a specific date and time for a given patient.
    Performs a two-step check:
    1. Checks general availability based on weekday (from doctor_availability table).
    2. Checks for existing bookings on the specific date and time (from appointments table).
    Requires doctor name, date (YYYY-MM-DD), time (HH:MM), and patient name.
    Can handle partial doctor names (e.g., 'Anya' for 'Dr. Anya Sharma'), but might ask for clarification if ambiguous.
    """
    doctor_id, resolved_name, status = _resolve_doctor_name_to_id(doctor_name)

    if status == "not_found":
        return f"Booking failed: Dr. {doctor_name} was not found in our records. Please check the spelling or try a different name."
    elif status == "multiple_matches":
        return f"Booking failed: Multiple doctors match '{doctor_name}'. Do you mean one of: {'; '.join(resolved_name)}? Please be more specific."
    elif status == "multiple_exact_matches":
        return f"Booking failed: An internal error occurred: Multiple exact matches found for Dr. {doctor_name}. Please contact support."

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    try:
        # Patient name check as a safeguard
        if not patient_name or patient_name.strip() == "":
            conn.close()
            return "Booking failed: Patient name is required to book an appointment. Please provide the patient's full name."

        # Removed: Past date check from here, now handled by LLM itself via prompt.

        # 1. Check general weekday availability
        dt_object = datetime.strptime(date, "%Y-%m-%d")
        target_weekday = WEEKDAY_MAP.get(dt_object.weekday())

        if not target_weekday:
            conn.close()
            return f"Booking failed: Could not determine weekday for date {date}."

        requested_time_dt = datetime.strptime(time, "%H:%M").time()

        cursor.execute(
            "SELECT start_time, end_time FROM doctor_availability WHERE doctor_id = ? AND weekday = ?",
            (doctor_id, target_weekday)
        )
        general_availability_blocks = cursor.fetchall()

        is_generally_available = False
        for start_str, end_str in general_availability_blocks:
            start_dt = datetime.strptime(start_str, "%H:%M").time()
            end_dt = datetime.strptime(end_str, "%H:%M").time()
            if start_dt <= requested_time_dt < end_dt:
                is_generally_available = True
                break

        if not is_generally_available:
            conn.close()
            return f"Dr. {resolved_name} is not generally available on {target_weekday}s at {time}. Please check their general availability or try a different time/day."

        # 2. Check specific appointment bookings
        cursor.execute(
            "SELECT id FROM appointments WHERE doctor_id = ? AND appointment_date = ? AND appointment_time = ?",
            (doctor_id, date, time)
        )
        existing_appointment_row = cursor.fetchone()

        if existing_appointment_row:
            conn.close()
            return f"Sorry, that time slot ({time}) on {date} with Dr. {resolved_name} is already booked. Please choose another time."
        else:
            current_timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            cursor.execute(
                "INSERT INTO appointments (doctor_id, appointment_date, appointment_time, patient_name, booked_at) VALUES (?, ?, ?, ?, ?)",
                (doctor_id, date, time, patient_name, current_timestamp)
            )
            conn.commit()
            conn.close()
            return f"Great! Your appointment with Dr. {resolved_name} is confirmed for {date} at {time} for {patient_name}. Please arrive 15 minutes early."

    except ValueError:
        conn.close()
        return "Invalid date or time format. Please ensure date is YYYY-MM-DD and time is HH:MM."
    except sqlite3.Error as e:
        conn.rollback()
        conn.close()
        return f"An error occurred during booking: {e}"
    except Exception as e:
        conn.close()
        return f"An unexpected error occurred: {e}"


def list_doctors(specialty: str = None):
    """
    Lists all doctors or doctors by a specific specialty.
    """
    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    if specialty:
        cursor.execute("SELECT name, specialty FROM doctors WHERE specialty LIKE ?", ('%' + specialty + '%',))
        doctors = cursor.fetchall()
        if doctors:
            conn.close()
            return f"Doctors in {specialty}: {'; '.join([f'{d[0]} ({d[1]})' for d in doctors])}"
        else:
            conn.close()
            return f"No doctors found for specialty: {specialty}."
    else:
        cursor.execute("SELECT name, specialty FROM doctors")
        doctors = cursor.fetchall()
        if doctors:
            conn.close()
            return f"Our doctors: {'; '.join([f'{d[0]} ({d[1]})' for d in doctors])}"
        else:
            conn.close()
            return "No doctors registered in the system."


tools = [
    {
        "type": "function",
        "function": {
            "name": "get_doctor_availability",
            "description": "Checks the general availability of a specific doctor based on weekdays, or for a specific date. Can handle partial doctor names (e.g., 'Anya' for 'Dr. Anya Sharma') and clarify if ambiguous. Returns the doctor's general weekly schedule or availability for a given date.",
            "parameters": {
                "type": "object",
                "properties": {
                    "doctor_name": {
                        "type": "string",
                        "description": "The full or partial name of the doctor (e.g., 'Dr. Anya Sharma', 'Anya', 'Kumar').",
                    },
                    "date": {
                        "type": "string",
                        "format": "date",
                        "description": "The specific date for availability in YYYY-MM-DD format. Only provide if explicitly requested or clear from context (e.g., 'tomorrow', 'next Monday').",
                    },
                },
                "required": ["doctor_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "book_appointment",
            "description": "Books an appointment for a patient with a specific doctor at a given date and time. Performs availability and slot checks. Requires patient's full name. Can handle partial doctor names (e.g., 'Anya' for 'Dr. Anya Sharma') and clarify if ambiguous.",
            "parameters": {
                "type": "object",
                "properties": {
                    "doctor_name": {
                        "type": "string",
                        "description": "The full or partial name of the doctor (e.g., 'Dr. Anya Sharma', 'Anya', 'Kumar').",
                    },
                    "date": {
                        "type": "string",
                        "format": "date",
                        "description": "The specific date for the appointment in YYYY-MM-DD format.",
                    },
                    "time": {
                        "type": "string",
                        "description": "The specific time for the appointment in HH:MM format (24-hour).",
                    },
                    "patient_name": {
                        "type": "string",
                        "description": "The full name of the patient booking the appointment.",
                    },
                },
                "required": ["doctor_name", "date", "time", "patient_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_doctors",
            "description": "Lists all doctors or filters by a specific medical specialty.",
            "parameters": {
                "type": "object",
                "properties": {
                    "specialty": {
                        "type": "string",
                        "description": "Optional: The medical specialty to filter doctors by (e.g., 'Pediatrician', 'Cardiologist').",
                    },
                },
            },
        },
    },
]

available_functions = {
    "get_doctor_availability": get_doctor_availability,
    "book_appointment": book_appointment,
    "list_doctors": list_doctors,
}

def run_conversation():
    # Get current date and time for the LLM's context
    now = datetime.now()
    current_date_str = now.strftime("%Y-%m-%d")
    current_time_str = now.strftime("%H:%M:%S")
    current_weekday = WEEKDAY_MAP[now.weekday()]

    messages = [
        {"role": "system", "content": f"""You are a helpful doctor's assistant chatbot for Super Clinic.
        Your goal is to help users find doctor availability and book appointments.
        When providing a date to a function, always ensure it is in **YYYY-MM-DD** format. You are responsible for converting relative terms like 'today' or 'tomorrow' into the current date or next day's date in YYYY-MM-DD format before making a tool call.
        
        **Current Date & Time Context:**
        Today's date is: {current_date_str} ({current_weekday})
        The current time is: {current_time_str}

        **IMPORTANT RULE FOR DOCTOR NAMES:**
        The system has an intelligent doctor name resolution. This means:
        - It will look for an exact match first (e.g., "Dr. Anya Sharma" or "anya sharma").
        - It can also resolve unique partial names (e.g., "Anya" will match "Dr. Anya Sharma" if "Dr. Anya Sharma" is the only doctor whose name starts with "Anya").
        - However, it will be strict if the name provided is very different or potentially a different doctor (e.g., "Anu" will NOT match "Dr. Anya Sharma" unless "Dr. Anu" is an exact doctor's name in the database).
        - If multiple doctors match a partial name (e.g., "Dr." could match many), you will receive a message from the tool like "Multiple doctors match 'Dr.'. Do you mean one of: Dr. John Doe; Dr. Jane Smith?". In such cases, you MUST ask the user for clarification or their full name from the suggested list.
        - If no doctor is found for the provided name (after all matching attempts), you will receive a message from the tool like "Dr. [Name] was not found in our records." In this case, you MUST inform the user and suggest they check the spelling or try a different name.

        If a user describes symptoms, try to infer the relevant medical specialty and suggest doctors from that specialty using the 'list_doctors' function.
        Always confirm details like doctor name, date, and time once resolved.
        
        **CRITICAL INSTRUCTION FOR BOOKING:**
        For booking an appointment, you **MUST explicitly ask the user for and obtain the patient's full name.**
        You **MUST NOT** assume, invent, or use any placeholder names (like 'John Doe', 'Patient XYZ', etc.) for the patient's name argument when calling the `book_appointment` function.
        You should **ONLY ask for the patient's name AFTER confirming that the requested doctor and time slot are available and the doctor's name has been resolved unambiguously.**
        
        **PAST DATE BOOKING RULE (LLM Handles Directly):**
        Before you attempt to call the `book_appointment` function, you MUST check if the requested appointment date is in the past relative to the "Today's date" provided in this system prompt.
        To do this:
        1. Convert the user's requested date (after resolving relative terms like 'yesterday' to YYYY-MM-DD) into a date object.
        2. Compare it with the 'Today's date' provided above.
        3. If the requested date is earlier than 'Today's date', you **MUST NOT** call `book_appointment`. Instead, directly tell the user: "I cannot book appointments for past dates. Please provide a current or future date."
        This check should be performed by you, the LLM, directly.

        If the doctor is not found, or they are not generally available at the requested time/day, or the specific time slot is already booked, then do NOT ask for the patient's name. Instead, inform the user about the unavailability and suggest alternative doctors, dates, or times.
        
        If an appointment is successfully booked, confirm it clearly with the patient's name, doctor's name, date, and time.
        """},
        {"role": "assistant", "content": "Hello and welcome to the Super Clinic! How may I assist you today?"}
    ]
    print(messages[1]["content"])

    while True:
        user_input = input("You: ")
        # --- NEW: Check for termination keywords ---
        if user_input.lower().strip() in ["exit", "bye", "quit", "goodbye"]:
            print("Agent: Goodbye! Have a great day.")
            break # Exit the loop and terminate the program
        # --- END NEW ---
        messages.append({"role": "user", "content": user_input})

        try:
            response = client.chat.completions.create(
                model="gpt-3.5-turbo", # Consider "gpt-4" for better adherence to complex rules
                messages=messages,
                tools=tools,
                tool_choice="auto",
            )
            response_message = response.choices[0].message

            if response_message.tool_calls:
                tool_calls = response_message.tool_calls
                messages.append(response_message)

                tool_responses_to_send_back = []

                for tool_call in tool_calls:
                    function_name = tool_call.function.name
                    function_to_call = available_functions.get(function_name)

                    if not function_to_call:
                        error_message = f"Error: Function {function_name} not found in available_functions."
                        print(f"DEBUG: {error_message}")
                        tool_responses_to_send_back.append(
                            {
                                "tool_call_id": tool_call.id,
                                "role": "tool",
                                "name": function_name,
                                "content": error_message,
                            }
                        )
                        continue

                    try:
                        function_args = json.loads(tool_call.function.arguments)
                        print(f"DEBUG: Calling function: {function_name} with args: {function_args}")

                        function_output = function_to_call(**function_args)
                        print(f"DEBUG: Function output: {function_output}")

                        tool_responses_to_send_back.append(
                            {
                                "tool_call_id": tool_call.id,
                                "role": "tool",
                                "name": function_name,
                                "content": function_output,
                            }
                        )
                    except json.JSONDecodeError:
                        error_message = f"Error: Invalid JSON arguments for function {function_name}: {tool_call.function.arguments}"
                        print(f"DEBUG: {error_message}")
                        tool_responses_to_send_back.append(
                            {
                                "tool_call_id": tool_call.id,
                                "role": "tool",
                                "name": function_name,
                                "content": error_message,
                            }
                        )
                    except TypeError as e:
                        error_message = f"Error: Incorrect arguments for function {function_name}: {e}. Args provided: {tool_call.function.arguments}"
                        print(f"DEBUG: {error_message}")
                        tool_responses_to_send_back.append(
                            {
                                "tool_call_id": tool_call.id,
                                "role": "tool",
                                "name": function_name,
                                "content": error_message,
                            }
                        )
                    except Exception as e:
                        error_message = f"Error executing function {function_name}: {e}"
                        print(f"DEBUG: {error_message}")
                        tool_responses_to_send_back.append(
                            {
                                "tool_call_id": tool_call.id,
                                "role": "tool",
                                "name": function_name,
                                "content": error_message,
                            }
                        )

                messages.extend(tool_responses_to_send_back)

                second_response = client.chat.completions.create(
                    model="gpt-3.5-turbo",
                    messages=messages,
                )
                print("Agent:", second_response.choices[0].message.content)
                messages.append(second_response.choices[0].message)

            else:
                print("Agent:", response_message.content)
                messages.append(response_message)

        except Exception as e:
            print(f"An error occurred: {e}")
            messages.append({"role": "assistant", "content": "I'm sorry, an unexpected error occurred. Please try again."})


if __name__ == "__main__":
    # To run this, ensure your database is populated.
    # You might need to uncomment and run populate_db.py once:
    # from populate_db import setup_database
    # setup_database()

    run_conversation()