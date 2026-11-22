# Global Privacy Policy & Data Protection Statement

**Effective Date:** November 22, 2026  
**Last Updated:** November 22, 2026  
**Application / Bot Name:** GalixiMix (ǤΔŁƗЖƗΜƗЖ)  
**Discord Application ID:** `1512878159014400120`  
**Data Controller / Developer:** `mr.galixity.` (Discord User ID: `982903360946577428`)  
**Official Web Dashboard:** [https://gmix.galixityservices.xyz](https://gmix.galixityservices.xyz)  
**Open Source Repository:** [https://github.com/ItsReallyGalixity/galiximix](https://github.com/ItsReallyGalixity/galiximix)  
**Applicable Standards:** Regulation (EU) 2016/679 (GDPR), UK Data Protection Act 2018, California Consumer Privacy Act (CCPA/CPRA), COPPA  

---

## 1. Overview & Data Roles

This Privacy Policy describes how **GalixiMix** handles data when you add, interact with, self-host, or configure the bot application, web dashboard, and related services. We adhere strictly to the principle of data minimization and comply fully with the [Discord Developer Policy](https://discord.com/developers/docs/policies-and-agreements/developer-policy).

Under international data protection frameworks:
* **Server Administrators** act as independent community operators configuring the bot's features within their respective Discord guilds.
* The **Developer** acts as an autonomous open-source creator maintaining the software infrastructure and processes data solely to fulfill requested bot features on a legitimate interest basis (GDPR Art. 6(1)(f)).

---

## 2. Categories of Data Collected

GalixiMix collects only the bare minimum numerical identifiers required for operational bot commands:
1. **Discord Identifiers (Snowflakes):** User IDs, Server (Guild) IDs, Channel IDs, and Role IDs to map guild configurations, administrative roles, and user leveling progression.
2. **Sticky Roles:** Temporary associations of User IDs to Role IDs to restore roles when a member leaves and rejoins a server.
3. **Leveling & Reputation:** Experience points (XP), message counts, level ranks, and virtual server currency counters.
4. **VoiceMaster Records:** Temporary channel ownership records while a member is active in a dynamic voice room.
5. **Administrative Logs:** Audit records of kicks, bans, and Anti-Nuke incident alerts visible to server staff.

---

## 3. Data We Never Collect or Store

**We do NOT collect, inspect, monetize, or permanently store:**
* Real names, home addresses, phone numbers, or government IDs.
* Credit card numbers, banking details, or financial credentials.
* Passwords, private keys, or Discord account credentials.
* Private direct messages (DMs) between Discord users.
* Biometric, facial, or health data.

**Ephemeral In-Memory Processing:** Message text evaluated during commands (such as `!clean text <phrase>` or TTS speech playback) is handled transiently in volatile system RAM and is **never logged or written to permanent database storage**.

---

## 4. Purpose of Data Processing

Collected data is processed strictly to:
* Execute user-invoked slash and prefix commands (including bulk cleanup via `!clean`);
* Calculate leaderboard rankings and economy balances;
* Defend Discord servers from automated raid attacks via Anti-Nuke algorithms;
* Authenticate server administrators accessing the web dashboard via Discord OAuth2.

---

## 5. Data Retention & Automated Pruning Schedules

* **Guild Configurations:** Retained while the bot remains an active member of your Discord guild.
* **Sticky Roles:** Automatically pruned and permanently deleted after **120 days** of user inactivity.
* **Temporary Voice Channels:** Erased immediately upon channel closure.
* **Rate Limits & Anti-Nuke Counters:** Stored in volatile RAM and purged every 10–60 seconds.
* **Guild Removal Purge:** When the bot is removed from a guild, all associated guild tracking is eligible for immediate purge.

---

## 6. Third-Party Data Sharing & Non-Sale Warranty

**WE NEVER SELL, RENT, MONETIZE, BROKER, OR TRADE YOUR PERSONAL DATA OR DISCORD IDENTIFIERS TO ADVERTISERS, COMMERCIAL ENTITIES, OR DATA BROKERS.**

Data is transmitted solely to necessary platform infrastructure nodes:
* **Discord Inc.:** Interaction payloads transmitted via the official Discord Gateway and REST API;
* **Audio Metadata Nodes:** Track queries processed by Lavalink for music streaming;
* **Synthesized Voice Nodes:** Speech synthesis handled via Microsoft Edge-TTS or localized voice models.

---

## 7. International User Rights (GDPR, UK GDPR & CCPA/CPRA)

Regardless of geographic location, users have the right to:
1. **Right of Access & Portability:** Request an export of any stored identifiers associated with their account.
2. **Right to Erasure ("Right to be Forgotten"):** Request the complete, permanent deletion of leveling records, sticky roles, and user identifiers.
3. **Right to Rectification:** Correct inaccurate guild settings.
4. **Non-Discrimination:** We never penalize or discriminate against any user for exercising statutory privacy rights.

---

## 8. Children's Privacy Protections (COPPA)

GalixiMix is not intended for or directed toward children under 13 years of age. We do not knowingly solicit or collect personal information from children under 13 (or the applicable statutory age of digital consent in your territory). If data from an underage user is discovered, it is purged immediately upon verification.

---

## 9. Technical & Operational Security Safeguards

* **Transport Layer Security:** All web dashboard sessions are secured using HTTPS with TLS 1.2 / TLS 1.3 and HSTS preloading.
* **Access Control:** Server management is restricted to SSH key-based authentication with root password logins disabled.
* **Credential Isolation:** Bot tokens, database credentials, and secret keys are stored in encrypted environment variables isolated from version control.

---

## 10. Data Controller Contact & Formal Erasure Requests

To request inspection, correction, or complete permanent deletion of your data:
* **Discord Contact:** `mr.galixity.` (User ID: `982903360946577428`)
* **Dashboard Support:** [https://gmix.galixityservices.xyz](https://gmix.galixityservices.xyz)
* **GitHub Repository:** [https://github.com/ItsReallyGalixity/galiximix](https://github.com/ItsReallyGalixity/galiximix)
* **Direct Privacy URL:** [https://gmix.galixityservices.xyz/privacy](https://gmix.galixityservices.xyz/privacy)

*All verified data deletion requests are processed and permanently purged from server databases within **seven (7) business days**.*
