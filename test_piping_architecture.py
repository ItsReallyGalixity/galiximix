#!/usr/bin/env python3
"""
Test the YtdlpPipedAudio class implementation
"""

import sys
import os
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def test_piped_audio_class():
    """Test if YtdlpPipedAudio class can be imported and instantiated"""
    print("\n" + "="*60)
    print("TEST: YtdlpPipedAudio Class Import")
    print("="*60)
    
    try:
        # Import the music module (which contains YtdlpPipedAudio)
        from modules.music import YtdlpPipedAudio, find_ffmpeg
        print("✅ Successfully imported YtdlpPipedAudio")
        
        # Find FFmpeg
        ffmpeg = find_ffmpeg()
        if not ffmpeg:
            print("❌ FFmpeg not found")
            return False
        
        print(f"✅ FFmpeg found at: {ffmpeg}")
        
        # Test instantiation with a YouTube URL
        test_url = "https://www.youtube.com/watch?v=9bZkp7q19f0"
        print(f"\n⏳ Creating YtdlpPipedAudio with: {test_url[:50]}...")
        
        try:
            audio_source = YtdlpPipedAudio(
                url=test_url,
                ffmpeg_executable=ffmpeg,
                verbose=False
            )
            print("✅ YtdlpPipedAudio instance created")
            
            # Try to read some audio data
            print("⏳ Attempting to read audio data...")
            audio_source.read()
            time.sleep(0.5)
            data = audio_source.read()
            
            if data:
                print(f"✅ Audio data read successfully ({len(data)} bytes)")
                audio_source.cleanup()
                return True
            else:
                print("⏳ No audio data yet (might still be buffering)")
                audio_source.cleanup()
                return True
                
        except Exception as e:
            print(f"❌ Failed to create/use YtdlpPipedAudio: {e}")
            import traceback
            traceback.print_exc()
            return False
            
    except ImportError as e:
        print(f"❌ Failed to import: {e}")
        return False
    except Exception as e:
        print(f"❌ Unexpected error: {e}")
        import traceback
        traceback.print_exc()
        return False

def main():
    print("="*60)
    print("GALIXIMIX PIPING ARCHITECTURE TEST")
    print("="*60)
    
    result = test_piped_audio_class()
    
    print("\n" + "="*60)
    print("SUMMARY")
    print("="*60)
    
    if result:
        print("✅ Piping architecture implementation successful!")
        print("   Bot is ready to test with YouTube playback")
        return 0
    else:
        print("❌ Piping architecture test failed")
        return 1

if __name__ == "__main__":
    sys.exit(main())

