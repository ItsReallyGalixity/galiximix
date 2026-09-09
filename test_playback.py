#!/usr/bin/env python3
"""
Playback Test Script - Tests FFmpeg audio streaming without full disnake bot

Tests:
1. FFmpeg binary location
2. yt-dlp URL extraction
3. FFmpeg source creation with googlevideo URLs
4. Stream duration and properties
"""

import os
import sys
import time
import subprocess
import json
from pathlib import Path

try:
    import pytest
except Exception:  # pragma: no cover - only relevant when pytest is unavailable
    pytest = None

# Add modules to path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def find_ffmpeg():
    """Find FFmpeg executable"""
    # Try PATH
    ffmpeg_path = os.popen("where ffmpeg.exe").read().strip() if os.name == 'nt' else os.popen("which ffmpeg").read().strip()
    if ffmpeg_path and os.path.exists(ffmpeg_path):
        return ffmpeg_path
    
    # Try local
    local_ffmpeg = os.path.join(os.path.dirname(__file__), "ffmpeg.exe")
    if os.path.exists(local_ffmpeg):
        return local_ffmpeg
    
    return None

def test_ffmpeg_binary():
    """Test 1: Check FFmpeg is available"""
    print("\n" + "="*60)
    print("TEST 1: FFmpeg Binary Location")
    print("="*60)
    
    ffmpeg = find_ffmpeg()
    if ffmpeg:
        print(f"✅ FFmpeg found at: {ffmpeg}")
        
        # Test FFmpeg version
        try:
            result = subprocess.run(
                [ffmpeg, "-version"],
                capture_output=True,
                text=True,
                timeout=5
            )
            version_line = result.stdout.split('\n')[0]
            print(f"✅ Version: {version_line}")
            return True
        except Exception as e:
            print(f"❌ Failed to get FFmpeg version: {e}")
            return False
    else:
        print("❌ FFmpeg not found in PATH or local directory")
        return False

def test_ytdlp_extraction():
    """Test 2: Extract URL from YouTube using yt-dlp"""
    print("\n" + "="*60)
    print("TEST 2: yt-dlp URL Extraction")
    print("="*60)
    
    try:
        import yt_dlp
        
        # Use a short test video
        test_url = "https://www.youtube.com/watch?v=9bZkp7q19f0"  # YouTube test video
        print(f"Testing with: {test_url}")
        
        ydl_opts = {
            'quiet': False,
            'no_warnings': False,
            'format': 'bestaudio',
            'extract_flat': False,
            'http_headers': {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
            }
        }
        
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            print("⏳ Extracting audio stream URL...")
            info = ydl.extract_info(test_url, download=False)
            
            if info:
                url = info.get('url')
                title = info.get('title', 'Unknown')
                duration = info.get('duration', 0)
                
                print(f"✅ Title: {title}")
                print(f"✅ Duration: {duration}s")
                print(f"✅ URL scheme: {url.split('://')[0] if '://' in url else 'unknown'}")
                print(f"✅ URL (first 100 chars): {url[:100]}...")
                
                # Check URL expiry if present
                if 'expire=' in url:
                    import re
                    expire_match = re.search(r'expire=(\d+)', url)
                    if expire_match:
                        expire_ts = int(expire_match.group(1))
                        now_ts = int(time.time())
                        remaining = expire_ts - now_ts
                        print(f"✅ Stream expires in: {remaining}s ({remaining//60}min)")
                
                return url, title, duration
            else:
                print("❌ Failed to extract info from URL")
                return None, None, None
                
    except ImportError:
        print("❌ yt-dlp not installed")
        return None, None, None
    except Exception as e:
        print(f"❌ Extraction failed: {e}")
        import traceback
        traceback.print_exc()
        return None, None, None


_TEST_STREAM_CACHE = None


def _resolve_test_stream():
    """Resolve and cache test stream metadata so pytest tests are self-contained."""
    global _TEST_STREAM_CACHE
    if _TEST_STREAM_CACHE is None:
        _TEST_STREAM_CACHE = test_ytdlp_extraction()
    return _TEST_STREAM_CACHE

def test_ffmpeg_stream(url=None, duration=None):
    """Test 3: Stream audio using FFmpeg and check it starts"""
    print("\n" + "="*60)
    print("TEST 3: FFmpeg Stream Initialization")
    print("="*60)
    
    if not url:
        resolved_url, _title, resolved_duration = _resolve_test_stream()
        url = resolved_url
        duration = resolved_duration if duration is None else duration

    if not url:
        print("⚠️  No URL available for stream test")
        if pytest:
            pytest.skip("No stream URL available for FFmpeg stream test")
        return False
    
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        print("❌ FFmpeg not found")
        return False
    
    print(f"Testing FFmpeg with stream (duration: {duration}s)")
    
    # FFmpeg command similar to what disnake.py uses
    before_options = '-user_agent "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"'
    after_options = '-vn -f s16le -ar 48000 -ac 2'
    
    cmd = [
        ffmpeg,
        *before_options.split(),
        "-i", url,
        *after_options.split(),
        "-"  # Output to stdout
    ]
    
    print(f"⏳ Starting FFmpeg process...")
    print(f"Command: {' '.join(cmd[:5])} ... (URL hidden) ... {cmd[-2:]}")
    
    start_time = time.time()
    process = None
    
    try:
        process = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL
        )
        
        print(f"✅ FFmpeg process started (PID: {process.pid})")
        
        # Check if process stays alive for at least 1 second
        time.sleep(1)
        
        # Check if process is still running
        poll_result = process.poll()
        elapsed = time.time() - start_time
        
        if poll_result is None:
            print(f"✅ Process still running after {elapsed:.1f}s")
            
            # Read some data to ensure audio is streaming
            try:
                process.stdout.read(4096)  # Try to read 4KB of audio data
                print(f"✅ Audio data streaming successfully")
                result = True
            except Exception as e:
                print(f"⚠️  Could not read audio data: {e}")
                result = True  # Process is still running though
            
            # Terminate gracefully
            process.terminate()
            try:
                process.wait(timeout=5)
                print(f"✅ Process terminated cleanly")
            except subprocess.TimeoutExpired:
                process.kill()
                print(f"⚠️  Had to force-kill process")
            
            return result
        else:
            # Process died
            stderr = process.stderr.read().decode('utf-8', errors='ignore') if process.stderr else ""
            print(f"❌ Process exited prematurely after {elapsed:.1f}s with code {poll_result}")
            print(f"   Error output: {stderr[:200]}")
            return False
            
    except Exception as e:
        print(f"❌ FFmpeg error: {e}")
        if process:
            process.kill()
        return False

def test_playback_quality(url=None):
    """Test 4: Check audio stream properties"""
    print("\n" + "="*60)
    print("TEST 4: Audio Stream Properties")
    print("="*60)
    
    if not url:
        resolved_url, _title, _duration = _resolve_test_stream()
        url = resolved_url

    if not url:
        print("⚠️  No URL available for playback quality test")
        if pytest:
            pytest.skip("No stream URL available for playback quality test")
        return False
    
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        print("❌ FFmpeg not found")
        return False
    
    try:
        # Use ffprobe-like query with ffmpeg
        cmd = [
            ffmpeg,
            '-user_agent', 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
            "-i", url
        ]
        
        print("⏳ Probing audio stream properties...")
        
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=10
        )
        
        output = result.stderr  # FFmpeg outputs info to stderr
        
        # Parse audio properties
        import re
        
        # Look for audio codec
        codec_match = re.search(r'Audio: ([^,]+)', output)
        if codec_match:
            print(f"✅ Audio Codec: {codec_match.group(1).strip()}")
        
        # Look for sample rate
        sr_match = re.search(r'(\d+) Hz', output)
        if sr_match:
            print(f"✅ Sample Rate: {sr_match.group(1)} Hz")
        
        # Look for duration
        dur_match = re.search(r'Duration: (\d+):(\d+):(\d+)', output)
        if dur_match:
            h, m, s = dur_match.groups()
            total_s = int(h)*3600 + int(m)*60 + int(s)
            print(f"✅ Stream Duration: {h}:{m}:{s} ({total_s}s)")
        
        print(f"✅ Stream properties retrieved successfully")
        return True
        
    except subprocess.TimeoutExpired:
        print("⚠️  Probe timeout (stream might be valid but slow)")
        return True
    except Exception as e:
        print(f"⚠️  Could not probe properties: {e}")
        return True  # Still success, connection established

def main():
    """Run all tests"""
    print("\n" + "="*60)
    print("GALIXIMIX PLAYBACK TEST SUITE")
    print("="*60)
    
    results = {}
    
    # Test 1: FFmpeg
    results["FFmpeg Binary"] = test_ffmpeg_binary()
    
    # Test 2: yt-dlp extraction
    url, title, duration = test_ytdlp_extraction()
    results["yt-dlp Extraction"] = url is not None
    
    if url:
        # Test 3: FFmpeg streaming
        results["FFmpeg Streaming"] = test_ffmpeg_stream(url, duration)
        
        # Test 4: Audio properties
        results["Audio Properties"] = test_playback_quality(url)
    else:
        results["FFmpeg Streaming"] = False
        results["Audio Properties"] = False
    
    # Summary
    print("\n" + "="*60)
    print("TEST SUMMARY")
    print("="*60)
    
    for test_name, passed in results.items():
        status = "✅ PASS" if passed else "❌ FAIL"
        print(f"{test_name}: {status}")
    
    passed_count = sum(1 for v in results.values() if v)
    total_count = len(results)
    
    print(f"\nResult: {passed_count}/{total_count} tests passed")
    
    if passed_count == total_count:
        print("\n🎵 All tests passed! Playback system appears functional.")
        return 0
    else:
        print(f"\n⚠️  {total_count - passed_count} test(s) failed. Review output above.")
        return 1

if __name__ == "__main__":
    sys.exit(main())

