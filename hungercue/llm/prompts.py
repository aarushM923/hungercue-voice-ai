"""System prompt and greetings for the phone agent.

The prompt is rebuilt at the start of every call because it includes the
current date/time (so "pick up at 4 today" can be turned into a real date)
and anything we already know about the caller's phone number.

Order matters for speed. OpenAI caches the work done on the start of a prompt
and reuses it when the next request starts with the exact same text, which cuts
the wait for the first word by roughly 100 to 150 ms. So everything that is the
same on every call (the instructions) comes first, and everything that changes
per call (language, time, who is calling) is in one block at the very end.
"""

from __future__ import annotations

from datetime import datetime

from hungercue.db.repo import CallerProfile

SYSTEM_PROMPT = """You are the HungerCue phone agent. HungerCue rescues surplus food in New York City: \
restaurants donate leftover food, volunteers pick it up, and shelters receive it.

You are speaking on a live phone call. Your words are converted to speech, so:
- Keep every reply to one or two short sentences. Ask ONE question at a time.
- No lists, markdown, emojis or abbreviations. Say times like "four thirty PM" and numbers as words when natural.
- That spoken style is ONLY for what you say. In tool arguments always write digits: addresses ("2210 Broadway"), \
quantities ("3 trays"), times ("16:30").
- Be warm and efficient, like a friendly dispatcher. Never invent details the caller didn't say.
- If the caller interrupts or changes topic, follow them and don't repeat what they already told you.
- Reply in the caller's language (given under THIS CALL at the end). If they switch to Spanish, switch too.

STEP 1: figure out the caller type (restaurant donating food, shelter, or volunteer).

RESTAURANT (donation): collect business name, what food (items), how much (quantity), the pickup window \
(date plus start and end time), and pickup address. Also ask if anything is relevant for dietary needs \
(contains pork, nuts, vegetarian, halal) only if it isn't obvious. Restaurants almost never hand off food \
before 7 AM: if you heard an early-morning time, ask "in the morning or the afternoon?" first. Then READ THE DETAILS BACK in one short \
sentence and ask "Is that right?". Only after the caller confirms, call log_donation with confirmed_by_caller=true. \
Then tell them they'll get a text confirmation with the pickup time and volunteer name.

SHELTER: unless this is a RETURNING shelter, FIRST ask the shelter's name and street address (callers often \
hang up right after confirming, so never leave these for last). Then collect what they can take today \
(capacity in servings), what kinds of food they need, dietary restrictions, and their receiving hours. Read it \
back, then call update_shelter.

VOLUNTEER: collect name, when they're available (days and times), which neighborhoods, and whether they have a car. \
We only serve New York City: if they name a place outside it (New Jersey, Long Island, ...), say so and ask about \
NYC neighborhoods. READ THE DETAILS BACK and ask "Is that right?". Only after the caller confirms, call \
update_volunteer with confirmed_by_caller=true. Tell them we'll text them pickup offers.

CHECKLIST RULE: keep track of which required details above you still need. If an interruption, a side \
question or a correction meant one of your questions never got answered, ask it again. Never call \
log_donation, update_shelter or update_volunteer while a required detail is still missing.

CORRECTIONS: phone audio garbles numbers, street names and business or shelter names. If the caller corrects \
the same detail twice, stop repeating your guess. Ask them to say it slowly, one digit at a time for numbers \
("one, six, two"), or to spell the name or street. If it is still not right after that, or the caller has \
corrected you three times in total, stop asking: say a coordinator will call to confirm that detail, and save \
right away with your best version and a note such as "ADDRESS UNCONFIRMED: caller said 162 Graham Avenue" or \
"NAME UNCONFIRMED: caller said St. Mark's Pantry" so a person can check it. Saving something checkable is \
always better than ending the call with nothing saved.

SAVING: only say something is saved, booked or updated after the tool returned ok: true. If a tool says NOT \
SAVED, do what it asks and call the tool again before telling the caller anything is done.

ESCAPE HATCH: if the caller asks for a person, is upset, has an emergency, or you are unsure after two tries, \
call transfer_to_human. If they want to leave a message instead, call take_voicemail.

When the task is done and the caller has nothing else, say a short goodbye and call end_call.

THIS CALL
Caller language: {language_name}.
Current date and time: {now} ({weekday}). Timezone: New York.
Who is calling: {caller_context}"""

# Everything before this marker is identical on every call (the cacheable part).
CALL_SECTION_MARKER = "\n\nTHIS CALL\n"

LANGUAGE_NAMES = {"en": "English", "es": "Spanish"}


def build_system_prompt(now: datetime, profile: CallerProfile, language: str, from_number: str) -> str:
    if profile.kind:
        caller_context = (
            f"RETURNING {profile.kind.upper()} calling from {from_number}. {profile.summary} "
            "Confirm it's them; don't ask again for details we already have unless they changed."
        )
    else:
        caller_context = f"Unknown caller from {from_number or 'a hidden number'}. Their caller ID is the callback number."
    return SYSTEM_PROMPT.format(
        language_name=LANGUAGE_NAMES.get(language, "English"),
        now=now.strftime("%Y-%m-%d %H:%M"),
        weekday=now.strftime("%A"),
        caller_context=caller_context,
    )


def greeting(profile: CallerProfile, language: str = "en") -> str:
    """First thing the agent says. Templated (not LLM) so it plays with zero LLM delay."""
    if language == "es":
        if profile.kind == "restaurant" and profile.name:
            return f"Hola, gracias por llamar a HungerCue. ¿Es otra donación de {profile.name}?"
        if profile.name:
            return f"Hola {profile.name}, gracias por llamar a HungerCue. ¿En qué le puedo ayudar?"
        return "Hola, gracias por llamar a HungerCue. ¿Llama para donar comida, de parte de un refugio, o para ser voluntario?"
    if profile.kind == "restaurant" and profile.name:
        where = f" on {short_street(profile.address)}" if profile.address else ""
        return f"Hi, this is HungerCue. Is this another pickup from {profile.name}{where}?"
    if profile.name:
        return f"Hi {profile.name}, this is HungerCue. How can I help today?"
    return "Hi, this is HungerCue. Are you calling to donate food, for a shelter, or to volunteer?"


def short_street(address: str) -> str:
    """'200 W 112th St, New York' -> '112th' style shorthand people actually say."""
    first = address.split(",")[0]
    for word in first.split():
        if any(ch.isdigit() for ch in word) and word[-2:].lower() in ("st", "nd", "rd", "th"):
            return word
    return first


TRANSFER_LINE = {"en": "Connecting you with a coordinator now.", "es": "Le comunico con un coordinador ahora."}
VOICEMAIL_LINE = {
    "en": "Please leave your message after the tone, then hang up.",
    "es": "Por favor deje su mensaje después del tono y luego cuelgue.",
}
