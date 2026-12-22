# MyClipper AI: 9:16 Clip Cutter

A Windows desktop tool that cuts long videos into vertical 9:16 shorts.

## Features
- Cuts clips using timestamps from a text file
- Blurred background, animated title and English subtitles
- Like/Subscribe overlay in the last 3 seconds
- Up to 10 videos in one run

## Requirements
- Windows, Python 3.12
- FFmpeg added to PATH
- `pip install faster-whisper`

## Run
```
python clipper_tool.py
```

## Moments file format
```
Amazing car chase 01:20 - 01:55
Funny police moment 05:10 - 05:42
```

Clips are saved in the `output_clips` folder.
