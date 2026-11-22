"""
Our own 18+ age gate for NSFW commands used in DMs with the bot.

In servers, NSFW commands stay limited to age-restricted channels (Discord
enforces 18+ there). DMs have no such Discord gate, so a user has to pass this
one first: they enter a date of birth in a modal, we work out whether they're
18+, and we store ONLY the result - never the date itself.

    {"<user id>": {"status": "verified" | "denied", "at": <unix time>}}

"denied" (entered an under-18 date of birth) is permanent until a bot owner
clears it with !agereset, so the date can't just be retyped until it passes.
This is self-declared, not proof of age - it is a gate, not ID verification.
"""

import json
import os
import tempfile
import time
from datetime import date
from pathlib import Path
from typing import Optional, Tuple

import disnake

MIN_AGE = 18
STORE_PATH = Path(__file__).resolve().parent.parent / "modules" / "config" / "age_verification.json"


# --------------------------------------------------------------------------- #
#  Storage                                                                    #
# --------------------------------------------------------------------------- #
def _load() -> dict:
	try:
		with STORE_PATH.open("r", encoding="utf-8") as f:
			data = json.load(f)
		return data if isinstance(data, dict) else {}
	except FileNotFoundError:
		return {}
	except Exception:
		# A corrupt file must not silently unlock anyone: treat as empty (nobody
		# verified) rather than crashing NSFW commands.
		return {}


def _save(data: dict) -> None:
	STORE_PATH.parent.mkdir(parents=True, exist_ok=True)
	# Write to a temp file then rename, so a crash mid-write can't corrupt it.
	fd, tmp = tempfile.mkstemp(dir=str(STORE_PATH.parent), prefix=".age_verification.", suffix=".tmp")
	try:
		with os.fdopen(fd, "w", encoding="utf-8") as f:
			json.dump(data, f, indent=2)
		os.chmod(tmp, 0o600)
		os.replace(tmp, STORE_PATH)
	except Exception:
		try:
			os.unlink(tmp)
		except OSError:
			pass
		raise


def get_status(user_id: int) -> Optional[str]:
	""""verified", "denied", or None if the user hasn't gone through the check."""
	entry = _load().get(str(user_id))
	return entry.get("status") if isinstance(entry, dict) else None


def is_verified(user_id: int) -> bool:
	return get_status(user_id) == "verified"


def clear(user_id: int) -> bool:
	"""Remove any record for the user. Returns True if there was one."""
	data = _load()
	if data.pop(str(user_id), None) is None:
		return False
	_save(data)
	return True


def revoke_verified(user_id: int) -> bool:
	"""Let a user withdraw their own verification. A "denied" record is NOT
	removable this way (otherwise it'd be a free reset)."""
	if get_status(user_id) != "verified":
		return False
	return clear(user_id)


# --------------------------------------------------------------------------- #
#  Date-of-birth check                                                        #
# --------------------------------------------------------------------------- #
def evaluate_birthdate(raw: str, today: Optional[date] = None) -> Tuple[str, Optional[str]]:
	"""Classify a typed date of birth (YYYY-MM-DD).

	Returns ("adult", None), ("minor", None), or ("invalid", <message>).
	"Invalid" covers typos, impossible dates, future dates and years before
	1900, and never counts against the user.
	"""
	today = today or date.today()
	try:
		born = date.fromisoformat(raw.strip())
	except ValueError:
		return "invalid", "That isn't a valid date. Use the format `YYYY-MM-DD`, e.g. `2000-01-31`."
	if born > today or born.year < 1900:
		return "invalid", "That date doesn't look right. Please enter your real date of birth as `YYYY-MM-DD`."
	age = today.year - born.year - ((today.month, today.day) < (born.month, born.day))
	return ("adult" if age >= MIN_AGE else "minor"), None


def record_result(user_id: int, adult: bool) -> None:
	data = _load()
	data[str(user_id)] = {"status": "verified" if adult else "denied", "at": int(time.time())}
	_save(data)


# --------------------------------------------------------------------------- #
#  Prompt UI                                                                  #
# --------------------------------------------------------------------------- #
class AgeVerifyModal(disnake.ui.Modal):
	def __init__(self):
		super().__init__(
			title="Age verification",
			components=[
				disnake.ui.TextInput(
					label="Date of birth (YYYY-MM-DD)",
					custom_id="dob",
					placeholder="e.g. 2000-01-31",
					style=disnake.TextInputStyle.short,
					min_length=10,
					max_length=10,
				)
			],
		)

	async def callback(self, inter: disnake.ModalInteraction):
		uid = inter.user.id
		# Re-check: the modal could have been opened before a result was stored.
		current = get_status(uid)
		if current == "verified":
			return await inter.response.send_message("✅ You're already verified.", ephemeral=True)
		if current == "denied":
			return await inter.response.send_message(_DENIED_TEXT, ephemeral=True)

		verdict, message = evaluate_birthdate(inter.text_values.get("dob", ""))
		if verdict == "invalid":
			return await inter.response.send_message(f"❌ {message}", ephemeral=True)
		record_result(uid, verdict == "adult")
		if verdict == "adult":
			await inter.response.send_message(
				"✅ **You're verified.** 18+ commands now work in your DMs with me. "
				"Your date of birth was not saved.",
				ephemeral=True,
			)
		else:
			await inter.response.send_message(_DENIED_TEXT, ephemeral=True)


_DENIED_TEXT = "🚫 You aren't eligible to use 18+ commands."


class AgeVerifyView(disnake.ui.View):
	"""One button that opens the date-of-birth modal. Only the user the prompt
	was shown to can press it."""

	def __init__(self, user_id: int):
		super().__init__(timeout=600)
		self.user_id = user_id

	async def interaction_check(self, inter: disnake.MessageInteraction) -> bool:
		if inter.user.id != self.user_id:
			await inter.response.send_message("This prompt isn't for you.", ephemeral=True)
			return False
		return True

	@disnake.ui.button(label="Verify my age", style=disnake.ButtonStyle.success, emoji="🔞")
	async def verify(self, button: disnake.ui.Button, inter: disnake.MessageInteraction):
		await inter.response.send_modal(AgeVerifyModal())


def build_prompt(user_id: int) -> Tuple[disnake.Embed, Optional[disnake.ui.View]]:
	"""The message to show a user who needs to verify (or can't). Returns
	(embed, view); view is None when there's nothing to click."""
	status = get_status(user_id)
	if status == "denied":
		return disnake.Embed(color=disnake.Color.red(), title="🔞 Age Restricted", description=_DENIED_TEXT), None
	embed = disnake.Embed(
		color=disnake.Color.blurple(),
		title="🔞 Age verification required",
		description=(
			"18+ commands in DMs are only for adults. Press the button and enter your date of birth.\n\n"
			"• We only keep whether you passed - **your date of birth is not saved**.\n"
			"• Please be honest: an under-18 answer locks this off for your account.\n"
			"• In servers, 18+ commands still only work in age-restricted channels."
		),
	)
	return embed, AgeVerifyView(user_id)
