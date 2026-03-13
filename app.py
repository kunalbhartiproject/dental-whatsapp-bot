
from flask import Flask, request
from twilio.twiml.messaging_response import MessagingResponse
from twilio.rest import Client
import gspread
from oauth2client.service_account import ServiceAccountCredentials
from datetime import datetime, timedelta
import os
import time

app = Flask(__name__)

# --------------------------------------------------

# RATE LIMIT (prevents Twilio message flooding)

# --------------------------------------------------

TEST_MODE = True
last_message_time = {}

# --------------------------------------------------
# TWILIO CONFIG
# --------------------------------------------------

ACCOUNT_SID = os.environ.get("TWILIO_ACCOUNT_SID")
AUTH_TOKEN = os.environ.get("TWILIO_AUTH_TOKEN")

TWILIO_WHATSAPP = "whatsapp:+14155238886"

twilio_client = Client(ACCOUNT_SID, AUTH_TOKEN)


# --------------------------------------------------

# GOOGLE SHEETS

# --------------------------------------------------

scope = [
"https://spreadsheets.google.com/feeds",
"https://www.googleapis.com/auth/drive"
]

creds = ServiceAccountCredentials.from_json_keyfile_name(
"credentials.json", scope
)

client = gspread.authorize(creds)
sheet = client.open("DentalAppointments").sheet1

# --------------------------------------------------

# CLINIC CONFIG

# --------------------------------------------------

DENTISTS = ["Dr. Sonali Mukherjee", "Dr. Kanta Mukherjee"]

AVAILABLE_SLOTS = [
"10:00",
"11:00",
"12:00",
"13:00",
"14:00"
]

pending_sessions = {}

# --------------------------------------------------

# NORMALIZE TIME INPUT

# --------------------------------------------------

def normalize_time(text):


    text = text.lower().replace(" ", "")

    mapping = {
        "10": "10:00",
        "10am": "10:00",
        "10:00": "10:00",

        "11": "11:00",
        "11am": "11:00",
        "11:00": "11:00",

        "12": "12:00",
        "12pm": "12:00",
        "12:00": "12:00",

        "1": "13:00",
        "1pm": "13:00",
        "13": "13:00",
        "13:00": "13:00",

        "2": "14:00",
        "2pm": "14:00",
        "14": "14:00",
        "14:00": "14:00"
    }

    return mapping.get(text, text)


# --------------------------------------------------

# NEXT 7 DAYS

# --------------------------------------------------

def get_next_days():


    days = []

    for i in range(7):

        day = datetime.now() + timedelta(days=i)

        days.append({
            "index": i + 1,
            "date": day.strftime("%Y-%m-%d"),
            "display": day.strftime("%d %b (%a)")
        })

    return days


# --------------------------------------------------

# AVAILABLE SLOTS (date + dentist)

# --------------------------------------------------

def get_available_slots(date, dentist):


    rows = sheet.get_all_records()
    booked = []

    for r in rows:
        if r["Date"] == date and r["Dentist"] == dentist and r["Status"] != "CANCELLED":
            booked.append(r["Slot"])

    remaining = [s for s in AVAILABLE_SLOTS if s not in booked]

    return remaining


# --------------------------------------------------

# WHATSAPP BOT

# --------------------------------------------------

@app.route("/whatsapp", methods=["POST"])
def whatsapp_reply():
    print("NEW BOT CODE RUNNING")
    incoming = request.values.get("Body", "")
    phone = request.values.get("From")
    text = incoming.lower().strip()

    # --------------------------
    # RATE LIMIT
    # --------------------------
    if TEST_MODE:

        now = time.time()

        if phone in last_message_time:
            if now - last_message_time[phone] < 3:
                return ("", 204)

        last_message_time[phone] = now

    resp = MessagingResponse()
    msg = resp.message()

    # --------------------------
    # GREETING
    # --------------------------
    if text in ["hi", "hello", "hey", "start","when can i come",
               "treatment","fix braces","cleaning","appointment",
               "consultation","book","visit","dentist","doctor",
               "checkup","check up","pain","tooth","consult",
               "root canal","puss","cap","swelling","can i come",
               "are you available","appointment",]:


        msg.body(
            "Hello! Welcome to\n"
            "*Mukherjee Dental Clinic*\n\n"
            "Reply with:\n"
            "1. to Book Appointment\n"
            "2. to Reschedule Appointment\n"
            "3. to Cancel Appointment\n"
        )

        return str(resp)

    # --------------------------
    # START BOOKING
    # --------------------------
    if text == "1":

        days = get_next_days()

        message = "Choose appointment day:\n\n"

        for d in days:
            message += f"{d['index']} {d['display']}\n"

        pending_sessions[phone] = {"stage": "day"}

        msg.body(message)

        return str(resp)

    # --------------------------
    # SELECT DAY
    # --------------------------
    if phone in pending_sessions:

        session = pending_sessions[phone]

        if session["stage"] == "day":

            days = get_next_days()

            if text.isdigit():

                index = int(text) - 1

                if 0 <= index < len(days):

                    date = days[index]["date"]

                    session["date"] = date
                    session["stage"] = "dentist"

                    message = "Choose dentist:\n"

                    for i, d in enumerate(DENTISTS, 1):
                        message += f"{i}. {d}\n"

                    msg.body(message)

                    return str(resp)

        # --------------------------
        # SELECT DENTIST
        # --------------------------
        if session["stage"] == "dentist":

            if text.isdigit() and 1 <= int(text) <= len(DENTISTS):

                dentist = DENTISTS[int(text) - 1]

                session["dentist"] = dentist
                session["stage"] = "slot"

                date = session["date"]

                slots = get_available_slots(date, dentist)

                message = f"Available slots on {date} with {dentist}:\n"

                for s in slots:
                    display = datetime.strptime(s, "%H:%M").strftime("%I:%M %p")
                    message += display + "\n"

                msg.body(message)

                return str(resp)

        # --------------------------
        # SELECT SLOT
        # --------------------------
        if session["stage"] == "slot":

            user_slot = normalize_time(text)

            date = session["date"]
            dentist = session["dentist"]

            slots = get_available_slots(date, dentist)

            if user_slot not in slots:

                msg.body("Please choose one of the available times.")

                return str(resp)

            session["slot"] = user_slot
            session["stage"] = "name"

            msg.body("Please reply with Patient Name.")

            return str(resp)

        # --------------------------
        # CAPTURE NAME
        # --------------------------
        if session["stage"] == "name":

            name = incoming.title()

            date = session["date"]
            slot = session["slot"]
            dentist = session["dentist"]

            sheet.append_row([
                name,
                phone,
                date,
                slot,
                dentist,
                "PENDING",
                "NO"
            ])

            del pending_sessions[phone]

            msg.body(
                f"Appointment booked.\n\n"
                f"{name}\n"
                f"{date}\n"
                f"{slot}\n"
                f"{dentist}\n\n"
                f"Add to calendar:\n{link}"

            )

            return str(resp)

    # --------------------------
    # DEFAULT RESPONSE
    # --------------------------
    msg.body(
        "Hello! Welcome to\n"
        "*Mukherjee Dental Clinic*\n\n"
        "Reply with:\n"
        "1. to Book Appointment\n"
        "2. to Reschedule Appointment\n"
        "3. to Cancel Appointment\n"
    )

    return str(resp)

# --------------------------------------------------

# REMINDER SYSTEM

# --------------------------------------------------

@app.route("/check-reminders")
def reminders():


    rows = sheet.get_all_records()

    for i, row in enumerate(rows, start=2):

        if row["ReminderSent"] == "YES":
            continue

        visit = datetime.strptime(row["Date"] + " " + row["Slot"], "%Y-%m-%d %H:%M")

        if timedelta(hours=2) >= (visit - datetime.now()) >= timedelta(hours=1, minutes=50):

            message = (
                f"Reminder:\n"
                f"{row['Name']}\n"
                f"{row['Date']}\n"
                f"{row['Slot']}\n"
                f"{row['Dentist']}"
            )

            twilio_client.messages.create(
                body=message,
                from_=TWILIO_WHATSAPP,
                to=row["Phone"]
            )

            sheet.update_cell(i, 7, "YES")

    return "OK"


# --------------------------------------------------

# RUN SERVER

# --------------------------------------------------

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)


