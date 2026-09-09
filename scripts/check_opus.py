#!/usr/bin/env python3
import ctypes, ctypes.util, traceback
import disnake

def main():
    print('find_library(opus)=', ctypes.util.find_library('opus'))
    try:
        if hasattr(disnake.opus, 'load_opus'):
            try:
                disnake.opus.load_opus('libopus.so.0')
                print('disnake.opus.load_opus succeeded')
            except Exception:
                print('disnake.opus.load_opus exception:')
                traceback.print_exc()
        try:
            ctypes.CDLL('libopus.so.0')
            print('ctypes.CDLL(libopus.so.0) succeeded')
        except Exception:
            print('ctypes.CDLL failed:')
            traceback.print_exc()
    except Exception:
        traceback.print_exc()
    print('opus_loaded=', disnake.opus.is_loaded())

if __name__ == '__main__':
    main()
