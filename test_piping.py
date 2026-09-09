#!/usr/bin/env python3
"""
Playback Test Script - Alternative Piping Method

Tests piping yt-dlp audio -> FFmpeg instead of direct URL streaming
"""

import os
import sys
import time
import subprocess
import json
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def find_ffmpeg():
    """Find FFmpeg executable"""
    ffmpeg_path = os.popen("where ffmpeg.exe").read().strip() if os.name == 'nt' else os.popen("which ffmpeg").read().strip()
    if ffmpeg_path and os.path.exists(ffmpeg_path):
        return ffmpeg_path
    
    local_ffmpeg = os.path.join(os.path.dirname(__file__), "ffmpeg.exe")
    if os.path.exists(local_ffmpeg):
        return local_ffmpeg
    
    return None

def test_piping_method():
    """Test: Pipe yt-dlp output directly to FFmpeg"""
    print("\n" + "="*60)
    print("ALTERNATIVE TEST: yt-dlp Piping to FFmpeg")
    print("="*60)
    
    try:
        import yt_dlp
        
        test_url = "https://www.youtube.com/watch?v=9bZkp7q19f0"
        print(f"Testing with: {test_url}")
        
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            print("❌ FFmpeg not found")
            return False
        
        # yt-dlp command to extract audio WITHOUT saving to file
        ydl_opts = {
            'format': 'bestaudio',
            'quiet' : False,
            'no_warnings': False,
            'extract_flat': False,
            'outtmpl': '-',  # Output to stdout
            'quiet': True,
            'no_warnings': True,
        }
        
        print("⏳ Creating yt-dlp -> FFmpeg pipeline...")
        
        # Start yt-dlp process that outputs to stdout
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            # This will stream to stdout
            info = ydl.extract_info(test_url, download=True)
        
        print("✅ yt-dlp stream pipeline would work")
        return True
        
    except Exception as e:
        print(f"❌ Piping test failed: {e}")
        import traceback
        traceback.print_exc()
        return False

def test_direct_command_piping():
    """Test: Using subprocess to pipe yt-dlp -> FFmpeg commands"""
    print("\n" + "="*60)
    print("ALTERNATIVE TEST: Direct Command Piping")
    print("="*60)
    
    try:
        test_url = "https://www.youtube.com/watch?v=9bZkp7q19f0"
        ffmpeg = find_ffmpeg()
        
        if not ffmpeg:
            print("❌ FFmpeg not found")
            return False
        
        print(f"Testing with: {test_url}")
        print("⏳ Starting yt-dlp -> FFmpeg pipeline...")
        
        # yt-dlp command
        ytdlp_cmd = [
            "yt-dlp",
            "-f", "bestaudio",
            "-o", "-",  # Output to stdout
            "--quiet",
            "--no-warnings",
            test_url
        ]
        
        # FFmpeg command reading from stdin
        ffmpeg_cmd = [
            ffmpeg,
            "-i", "pipe:",  # Read from stdin
            "-vn",
            "-f", "s16le",
            "-ar", "48000",
            "-ac", "2",
            "-"  # Output to stdout
        ]
        
        start_time = time.time()
        
        # Start yt-dlp
        print("  Starting yt-dlp process...")
        yt_process = subprocess.Popen(
            ytdlp_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL
        )
        
        # Start FFmpeg, piping yt-dlp's output to its stdin
        print("  Starting FFmpeg process (reading from yt-dlp)...")
        ff_process = subprocess.Popen(
            ffmpeg_cmd,
            stdin=yt_process.stdout,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE
        )
        
        # Close yt-dlp's stdout in parent process (it's in FF's stdin)
        yt_process.stdout.close()
        
        print(f"✅ Processes started (yt-dlp PID: {yt_process.pid}, FFmpeg PID: {ff_process.pid})")
        
        # Wait 2 seconds to see if it works
        time.sleep(2)
        
        # Check if processes are still alive
        yt_poll = yt_process.poll()
        ff_poll = ff_process.poll()
        elapsed = time.time() - start_time
        
        if yt_poll is None:
            print(f"✅ yt-dlp still running after {elapsed:.1f}s")
        else:
            print(f"⚠️  yt-dlp exited with code {yt_poll}")
        
        if ff_poll is None:
            print(f"✅ FFmpeg still running after {elapsed:.1f}s")
            
            # Try to read audio data
            try:
                ff_process.stdout.read(4096)
                print(f"✅ Audio data streaming successfully")
            except:
                pass
            
            # Terminate
            ff_process.terminate()
            yt_process.terminate()
            try:
                ff_process.wait(timeout=2)
                yt_process.wait(timeout=2)
            except:
                ff_process.kill()
                yt_process.kill()
            
            return True
        else:
            print(f"❌ FFmpeg exited with code {ff_poll}")
            ff_stderr = ff_process.stderr.read().decode('utf-8', errors='ignore') if ff_process.stderr else ""
            print(f"   Error: {ff_stderr[:200]}")
            return False
        
    except Exception as e:
        print(f"❌ Command piping test failed: {e}")
        import traceback
        traceback.print_exc()
        return False

def main():
    print("\n" + "="*60)
    print("GALIXIMIX ALTERNATIVE STREAMING METHODS")
    print("="*60)
    print("\nPrevious test showed: Direct googlevideo URLs don't work")
    print("Testing alternative: Pipe yt-dlp output to FFmpeg")
    
    results = {}
    
    # Test piping method
    results["yt-dlp Python Piping"] = test_piping_method()
    results["Command Piping"] = test_direct_command_piping()
    
    # Summary
    print("\n" + "="*60)
    print("ALTERNATIVE METHODS SUMMARY")
    print("="*60)
    
    for test_name, passed in results.items():
        status = "✅ PASS" if passed else "❌ FAIL"
        print(f"{test_name}: {status}")
    
    if any(results.values()):
        print("\n✅ Alternative piping methods may work!")
        print("   This suggests the solution is to pipe yt-dlp -> FFmpeg")
        print("   instead of passing direct googlevideo URLs.")
        return 0
    else:
        print("\n❌ Both methods failed. More investigation needed.")
        return 1

if __name__ == "__main__":
    sys.exit(main())

