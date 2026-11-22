# Privacy Policy for GalixiMix

**Effective Date:** November 22, 2026  
**Last Updated:** November 22, 2026  
**Bot Name:** GalixiMix (ǤΔŁƗЖƗΜƗЖ)  
**Developer / Contact:** `mr.galixity.` (Discord User ID: `982903360946577428`)  
**Website / Dashboard:** [https://gmix.galixityservices.xyz](https://gmix.galixityservices.xyz)  
**Repository:** [https://github.com/ItsReallyGalixity/galiximix](https://github.com/ItsReallyGalixity/galiximix)

---

## 1. Overview
This Privacy Policy outlines how **GalixiMix** ("the Bot", "we", "us", or "our") collects, stores, processes, and protects information when you use our Discord bot application, associated sub-bots, dashboard, and related services (collectively, the "Services").

We are committed to respecting and protecting user privacy. We strictly follow the [Discord Developer Policy](https://discord.com/developers/docs/policies-and-agreements/developer-policy) and [Discord Terms of Service](https://discord.com/terms).

---

## 2. Information We Collect

GalixiMix only processes and stores data that is strictly necessary for providing its server management, automation, moderation, entertainment, and voice features.

### A. Information Stored Automatically
1. **Discord Identifiers (Snowflakes):**
   - **User IDs**: To track leveling progress, command permissions, sticky roles, reminders, and user preferences.
   - **Server (Guild) IDs**: To bind server-specific settings, custom prefixes, anti-nuke policies, and role assignment panels.
   - **Channel & Role IDs**: To send automated logs, notifications, and manage permissions.
2. **Feature-Specific Data:**
   - **Sticky Roles:** When a member leaves a protected server, the Bot temporarily records their User ID and role IDs to automatically restore them if they rejoin.
   - **Leveling & Economy:** Message counts, XP, virtual currency, and leaderboard standings per server.
   - **VoiceMaster (Temporary Voice Channels):** Channel owner IDs and temporary voice settings while active.
   - **Server Configuration:** Custom prefix, whitelisted roles/users, and logging channel preferences.

### B. Transient (Non-Persisted) Data
- **Message Content:** When running commands (e.g. `!clean text`, TTS speech generation, AI responses), message content is processed in volatile memory only to execute the command and is **never permanently stored** in our databases.
- **Voice Audio:** Voice streams processed for text-to-speech or music playback are processed live in-memory and are not recorded or saved to disk unless the server owner has explicitly enabled voice logging with authorized server notification.

### C. Information We DO NOT Collect
- We **never** collect, store, or request real names, physical addresses, credit card numbers, payment credentials, or personal email addresses.
- We **never** log or inspect private personal DMs between users.

---

## 3. How We Use Collected Information

All data collected by GalixiMix is used solely for operating the bot's features:
- **Executing Requested Commands:** Purging messages with `!clean`, managing voice channels, playing requested music, and delivering notifications.
- **Server Protection & Moderation:** Preventing malicious mass-actions (Anti-Nuke), restoring server structure after raids, and preserving member role hierarchies.
- **Persistent Server Progress:** Maintaining level rankings, custom roles, and economy balances within each respective server.
- **Dashboard Authentication:** Verifying server administrator permissions via Discord OAuth2 to allow server configuration via the web dashboard.

---

## 4. Data Sharing & Third Parties

**We do NOT sell, rent, monetize, trade, or share user data with any third party or advertising broker.**

Data is only transmitted to external services when explicitly required to carry out a user-initiated request:
- **Discord API:** To perform standard bot actions (sending messages, managing roles, moderating channels).
- **Lavalink & Audio Providers:** To fetch and stream requested audio metadata (e.g. YouTube, SoundCloud, Spotify metadata).
- **Microsoft Edge-TTS / Google TTS:** To synthesize spoken audio for text-to-speech requests (audio is transient and never retained by third-party processors).

---

## 5. Data Retention & Pruning

We retain data only as long as necessary to serve its functional purpose:
- **Server Settings:** Retained for the duration that the Bot remains in the server. If the Bot is removed/kicked, configuration data may be deleted.
- **Sticky Roles:** Automatically pruned and purged after **120 days** of inactivity.
- **Temporary Voice Channels:** Deleted immediately when all participants leave the temporary voice room.
- **Rate-Limiting & Anti-Nuke Trackers:** Stored in volatile RAM and automatically reset every 10 to 60 seconds.

---

## 6. Data Deletion & User Rights

Users and Server Owners have the right to request the inspection or complete deletion of any stored data associated with their account or server.

### How to Request Data Deletion:
1. **Direct Discord Contact:** Send a direct message to the Bot Developer: **`mr.galixity.`** (Discord ID: `982903360946577428`).
2. **Server Owners:** Removing the bot from your server automatically ceases all data processing for your guild. You may request full deletion of your server configuration file by contacting the developer.
3. **Turnaround Time:** Valid data deletion requests will be completed within **7 business days**.

---

## 7. Children's Privacy (COPPA)

GalixiMix is not directed toward children under the age of 13 (or under the digital age of consent in your jurisdiction). We do not knowingly collect or solicit personal data from children. If we learn that we have inadvertently collected data from a child under 13, we will promptly delete that data from our systems.

---

## 8. Security of Your Data

We employ industry-standard technical and organizational security measures to protect stored information:
- Secret credentials, bot tokens, and database keys are stored in encrypted host credentials (`systemd-creds`) and are never tracked in version control.
- Dashboard traffic is strictly forced through **TLS 1.2 / TLS 1.3 HTTPS** with HSTS headers enabled.
- Access to production server files is restricted to authorized administrative SSH key authentication.

---

## 9. Changes to This Privacy Policy

We may update this Privacy Policy from time to time. Any material changes will be reflected in the "Last Updated" date at the top of this document, and notifications will be posted in our official support channels or dashboard. Continued use of GalixiMix after updates constitutes acceptance of the revised policy.

---

## 10. Contact Us

If you have any questions, concerns, or data deletion requests regarding this Privacy Policy or GalixiMix, please contact:
* **Discord:** `mr.galixity.` (`982903360946577428`)
* **Dashboard Support:** [https://gmix.galixityservices.xyz](https://gmix.galixityservices.xyz)
* **GitHub Issues:** [https://github.com/ItsReallyGalixity/galiximix/issues](https://github.com/ItsReallyGalixity/galiximix/issues)
