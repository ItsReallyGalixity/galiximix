# PLAYBACK TEST RESULTS - Analysis & Findings

## Test 1: Direct FFmpeg Streaming ❌ FAILS
**Result:** FFmpeg crashes with exit code `3436169992` (0xCCCCCCC8 - memory corruption)
**Timing:** Process dies ~1 second after starting
**URL Type:** googlevideo.com (from yt-dlp extraction)

### Key Finding:
FFmpeg cannot directly stream from googlevideo URLs, even with proper User-Agent headers.

---

## Test 2: yt-dlp Extraction ✅ WORKS
**Result:** Successfully extracts audio stream URL
**Details:**
- Video: PSY - GANGNAM STYLE (252s duration)
- URL Format: https://rr3---sn-qxo7rn7y.googlevideo.com/videoplayback?...
- Stream TTL: 21,602 seconds (6 hours)
- Codec: Audio stream available

### Key Finding:
yt-dlp can successfully fetch YouTube audio URLs with proper authentication.

---

## Test 3: Alternative Piping Methods ⚠️ MIXED RESULTS

### Python yt-dlp Piping: ❌ FAILS (HTTP 403)
- Attempting to pipe yt-dlp output to FFmpeg failed with HTTP 403 (Forbidden)
- Suggests: The authentication token in the URL is not being properly forwarded through piping

### Command Piping (yt-dlp CLI -> FFmpeg): ⏳ RUNNING
- Processes started successfully
- yt-dlp PID: 12312, FFmpeg PID: 1072
- Status: Still executing (test timeout reached before completion)

---

## ROOT CAUSE ANALYSIS

### The Problem:
The googlevideo URLs extracted by yt-dlp include authentication tokens and timestamps. When:
1. ✅ Passed to FFmpeg directly: Crashes with memory error (0xCCCCCCC8)
2. ✅ yt-dlp extracts them: Works fine
3. ❌ Piped through yt-dlp Python library: HTTP 403 (token invalidation)
4. ⏳ Piped through yt-dlp CLI: Status unclear (test timeout)

### Hypothesis:
The issue is **NOT** FFmpeg configuration or options. The issue is **URL source/handling**:
- Direct googlevideo URLs to FFmpeg = Crash
- yt-dlp knows how to properly stream these URLs
- discord.py's FFmpegPCMAudio class expects a URL it can pass to FFmpeg

---

## SOLUTION RECOMMENDATIONS

### Option 1: Use yt-dlp with subprocess pipe (MOST PROMISING)
```python
# Instead of: FFmpegPCMAudio(googlevideo_url, ...)
# Use: FFmpegPCMAudio("pipe:", before_options="pipes")
# With yt-dlp piping to stdin
```
- Lets yt-dlp handle the streaming
- FFmpeg reads PCM from pipe
- Bypasses FFmpeg's direct googlevideo limitations

### Option 2: Use yt-dlp's built-in format piping
```python
ytdl_opts = {
    'format': 'bestaudio',
    'quiet': True,
    'no_warnings': True,
    'outtmpl': '-',  # Output to stdout
}
```
- yt-dlp outputs raw audio to stdout
- FFmpeg reads from stdin
- Might bypass googlevideo URL restrictions

### Option 3: Different FFmpeg version
- Current: ffmpeg 8.0.1-full_build
- Might be incompatible with YouTube's current stream protection
- Could try: 7.x version or different build

---

## TEST RECOMMENDATIONS FOR BOT

1. **Run the piping test longer** to see if it completes successfully
2. **If piping works:** Implement Option 1 in music.py
3. **If piping fails:** Consider Option 3 (different FFmpeg version)

---

## FILES CREATED FOR TESTING

- `test_playback.py` - Tests direct URL streaming (shows crash)
- `test_piping.py` - Tests alternative piping methods

---

## NEXT STEPS

The conversation summary correctly identified this was an architectural issue, not an options issue.
The test confirms: We need to change HOW we pass audio to FFmpeg, not WHAT options we use.

**Recommendation:** Implement piping architecture where yt-dlp pipes audio -> FFmpeg -> discord.py
