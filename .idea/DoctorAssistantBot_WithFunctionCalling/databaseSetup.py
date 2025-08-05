import sqlite3
import os
from datetime import datetime, timedelta

DB_NAME = 'doctors_clinic.db'

def setup_database():
    """
    Sets up the SQLite database: creates tables and populates with initial data.
    If the database file already exists, it will be recreated (data will be lost).
    """
    if os.path.exists(DB_NAME):
        os.remove(DB_NAME)
        print(f"Existing database '{DB_NAME}' removed.")

    conn = sqlite3.connect(DB_NAME)
    cursor = conn.cursor()

    # 1. Create Doctors Table
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS doctors (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            specialty TEXT NOT NULL
        )
    ''')
    print("Table 'doctors' created.")

    # 2. Create Doctor Availability Table (UPDATED SCHEMA)
    # Stores general weekly availability, not specific dates
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS doctor_availability (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doctor_id INTEGER,
            weekday TEXT NOT NULL, -- e.g., 'Monday', 'Tuesday', 'Saturday'
            start_time TEXT NOT NULL, -- e.g., '09:00'
            end_time TEXT NOT NULL,   -- e.g., '12:30'
            FOREIGN KEY (doctor_id) REFERENCES doctors(id)
        )
    ''')
    print("Table 'doctor_availability' created (updated schema).")

    # 3. Create Appointments Table (remains the same)
    # Stores specific booked appointments
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS appointments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doctor_id INTEGER,
            appointment_date TEXT NOT NULL, -- YYYY-MM-DD
            appointment_time TEXT NOT NULL, -- HH:MM
            patient_name TEXT NOT NULL,
            booked_at TEXT,
            FOREIGN KEY (doctor_id) REFERENCES doctors(id)
        )
    ''')
    print("Table 'appointments' created.")

    # --- Populate Data ---

    # Add Doctors
    doctors_data = [
        ('Dr. Anya Sharma', 'Pediatrician'),
        ('Dr. Sanjeev Kumar', 'General Physician'),
        ('Dr. Priya Singh', 'Orthopedic'),
        ('Dr. Rahul Gupta', 'Cardiologist')
    ]
    cursor.executemany("INSERT INTO doctors (name, specialty) VALUES (?, ?)", doctors_data)
    print("Sample doctors added.")

    # Add General Doctor Availability (based on weekdays)
    # You can customize these schedules as needed
    doctor_availability_data = [
        # Dr. Anya Sharma (id=1)
        (1, 'Monday', '09:00', '13:00'),
        (1, 'Wednesday', '14:00', '18:00'),
        (1, 'Friday', '09:00', '12:00'),

        # Dr. Sanjeev Kumar (id=2)
        (2, 'Tuesday', '10:00', '14:00'),
        (2, 'Thursday', '09:00', '13:00'),
        (2, 'Saturday', '10:00', '15:00'),

        # Dr. Priya Singh (id=3)
        (3, 'Monday', '10:00', '12:00'),
        (3, 'Tuesday', '14:00', '17:00'),
        (3, 'Thursday', '10:00', '13:00'),

        # Dr. Rahul Gupta (id=4)
        (4, 'Wednesday', '09:30', '12:30'),
        (4, 'Friday', '14:30', '17:30'),
    ]
    cursor.executemany("INSERT INTO doctor_availability (doctor_id, weekday, start_time, end_time) VALUES (?, ?, ?, ?)", doctor_availability_data)
    print("Sample doctor availability added.")

    # Add Some Existing Appointments (for testing the booking logic)
    # Let's say today is 2025-07-18 (Friday)
    today = datetime(2025, 7, 18)
    tomorrow = today + timedelta(days=1) # 2025-07-19 (Saturday)
    day_after_tomorrow = today + timedelta(days=2) # 2025-07-20 (Sunday)

    appointments_data = [
        # Dr. Anya Sharma (id=1) already booked on Friday
        (1, today.strftime("%Y-%m-%d"), '10:00', 'Alice Smith', datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        # Dr. Sanjeev Kumar (id=2) already booked on Saturday
        (2, tomorrow.strftime("%Y-%m-%d"), '11:00', 'Bob Johnson', datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        # Dr. Priya Singh (id=3) already booked on Monday (next week)
        (3, (today + timedelta(days=3)).strftime("%Y-%m-%d"), '10:30', 'Charlie Brown', datetime.now().strftime("%Y-%m-%d %H:%M:%S")), # Monday, July 21st
    ]
    cursor.executemany("INSERT INTO appointments (doctor_id, appointment_date, appointment_time, patient_name, booked_at) VALUES (?, ?, ?, ?, ?)", appointments_data)
    print("Sample existing appointments added.")


    conn.commit()
    conn.close()
    print(f"\nDatabase '{DB_NAME}' setup and populated successfully!")

if __name__ == "__main__":
    setup_database()