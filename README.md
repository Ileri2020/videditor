# videditor

A Python-based media processor for intelligently splitting long video files into individual song/segment clips using AI analysis and FFmpeg.

## Features

- Automatic song detection using Google Gemini AI
- Video segmentation with precise timestamps
- Batch processing with progress tracking
- Support for both local files and YouTube URLs
- Cloudinary integration for cloud uploads (optional)

## Requirements

- Python 3.9+
- FFmpeg
- Google Gemini API key
- Cloudinary account (optional, for uploads)

## Installation

1. Clone the repository:
```bash
git clone https://github.com/Ileri2020/videditor.git
cd videditor
```

2. Install dependencies:
```bash
pip install -r requirements.txt
```

3. Configure environment variables in `.env`:
```
GEMINI_API_KEY=your_api_key
CLOUDINARY_CLOUD_NAME=your_cloud_name
CLOUDINARY_API_KEY=your_api_key
CLOUDINARY_API_SECRET=your_api_secret
```

## Usage

```bash
python media_processor.py
```

Edit configuration in `media_processor.py`:
- `VIDEO_SOURCE`: Path to video file or YouTube URL
- `USE_EXISTING_TIMESTAMPS`: Skip AI analysis and use saved timestamps
- `OUTPUT_DIR`: Where to save video clips
- `CLOUDINARY_UPLOAD`: Enable/disable cloud uploads

## How It Works

1. **Video Source**: Accepts local MP4 files or YouTube URLs
2. **Audio Extraction**: Compresses audio to fit Gemini's 20MB limit
3. **AI Analysis**: Uses Gemini 3.1 Flash to identify song boundaries
4. **Timestamp Normalization**: Converts various timestamp formats to HH:MM:SS.mmm
5. **Video Splitting**: Uses FFmpeg to extract segments
6. **Cloud Upload** (optional): Uploads clips to Cloudinary

## Project Structure

```
media-script/
├── media_processor.py      # Main script
├── requirements.txt        # Python dependencies
├── .gitignore             # Git ignore rules
├── cuts/                  # Output directory for clips
│   └── timestamps.txt     # Cached timestamp markers
└── README.md              # This file
```

## Troubleshooting

### FFmpeg Errors
- Ensure FFmpeg is installed and in PATH
- Check FFmpeg path in `media_processor.py` (FFMPEG_PATH variable)

### Timestamp Issues
- The script supports multiple timestamp formats:
  - HH:MM:SS.mmm (standard)
  - MM:SS.mmm
  - MM:SS:ms (colon-separated milliseconds)

### Gemini API Issues
- Verify API key in `.env`
- Check internet connection
- Ensure audio file size is under 20MB

## License

MIT License
