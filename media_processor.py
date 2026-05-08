import os
import subprocess
import time
import re
import json
import sys
from pathlib import Path
from tqdm import tqdm
from dotenv import load_dotenv

try:
    import google.genai as genai
except ModuleNotFoundError:
    import google.generativeai as genai

import cloudinary
import cloudinary.uploader
import yt_dlp

# ==============================================================================
# CONFIGURATION - EDIT THESE VARIABLES
# ==============================================================================
# Input source (YouTube URL or Local Path)
VIDEO_SOURCE = "BASKET OF PRAISE BY DEBORAH AJAYI.mp4"

# Orientation of output video ('mobile' or 'desktop')
ORIENTATION = "mobile"

# If True, the script will skip AI analysis and use 'cuts/timestamps.txt' if it exists
USE_EXISTING_TIMESTAMPS = True 

# Output directory for cut clips
OUTPUT_DIR = Path("cuts")

# Audio compression limit for Gemini (MB)
MAX_AUDIO_SIZE_MB = 20

# Tool Paths
FFMPEG_PATH = r"C:\ffmpeg\bin\ffmpeg.exe"
VLC_PATH = r"C:\Program Files (x86)\VideoLAN\VLC\vlc.exe"

# Upload to Cloudinary after splitting?
CLOUDINARY_UPLOAD = False
# ==============================================================================

"""
CONSOLE COMMAND EXAMPLES:
-------------------------
1. Run with default config:
   python media_processor.py

2. Skip AI and just cut (edit USE_EXISTING_TIMESTAMPS in script first):
   python media_processor.py
"""

# Load environment variables
load_dotenv()

# Configure APIs
genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
cloudinary.config(
    cloud_name=os.getenv("CLOUDINARY_CLOUD_NAME"),
    api_key=os.getenv("CLOUDINARY_API_KEY"),
    api_secret=os.getenv("CLOUDINARY_API_SECRET"),
    secure=True
)

class MediaProcessor:
    def __init__(self):
        self.video_path = None
        self.audio_path = None
        self.segments = []
        OUTPUT_DIR.mkdir(exist_ok=True)

    def normalize_timestamp(self, ts):
        """Converts timestamp values to HH:MM:SS.mmm."""
        ts = str(ts).strip().replace(",", ".")
        if not ts:
            raise ValueError("Timestamp is empty")

        # Preserve fractional seconds, then split into parts.
        if "." in ts:
            int_part, frac_part = ts.split(".", 1)
            frac_part = frac_part.ljust(3, "0")[:3]
        else:
            int_part, frac_part = ts, "000"

        parts = int_part.split(":")
        if len(parts) == 1:
            hours = 0
            minutes = 0
            seconds = int(parts[0])
        elif len(parts) == 2:
            hours = 0
            minutes = int(parts[0])
            seconds = int(parts[1])
        elif len(parts) == 3:
            # Check if this is MM:SS:ms format (colon-separated milliseconds)
            # vs HH:MM:SS format. Only treat as MM:SS:ms if:
            # - No dot in original input, AND
            # - Last part is small enough to be milliseconds (0-999)
            if ("." not in ts and len(parts[-1]) <= 3 and int(parts[0]) < 60 
                    and int(parts[1]) < 60 and int(parts[2]) < 1000):
                # MM:SS:ms format
                hours = 0
                minutes = int(parts[0])
                seconds = int(parts[1])
                frac_part = parts[2].ljust(3, "0")[:3]
            else:
                # HH:MM:SS format
                hours = int(parts[0])
                minutes = int(parts[1])
                seconds = int(parts[2])
        elif len(parts) == 4:
            hours = int(parts[0])
            minutes = int(parts[1])
            seconds = int(parts[2])
            frac_part = parts[3].ljust(3, "0")[:3]
        else:
            raise ValueError(f"Unrecognized timestamp format: {ts}")

        if not (0 <= minutes < 60 and 0 <= seconds < 60):
            raise ValueError(f"Invalid timestamp values: {ts}")

        return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{frac_part}"

    def timestamp_to_seconds(self, ts):
        """Converts HH:MM:SS.mmm timestamps to total seconds."""
        normalized = self.normalize_timestamp(ts)
        hours, minutes, rest = normalized.split(":", 2)
        seconds, frac = rest.split(".", 1)
        result = int(hours) * 3600 + int(minutes) * 60 + int(seconds) + int(frac) / 1000
        return result

    def print_step(self, step_num, total_steps, title):
        """Prints a highlighted step header."""
        print(f"\n\033[94m[{step_num}/{total_steps}] \033[1m{title.upper()}\033[0m")
        print("-" * 50)

    def download_video(self):
        """Downloads video using yt-dlp if it's a URL, otherwise assumes local path."""
        self.print_step(1, 5, "Acquiring Video Source")
        
        if VIDEO_SOURCE.startswith(("http://", "https://")):
            print(f"[*] Downloading from URL: {VIDEO_SOURCE}")
            ydl_opts = {
                'format': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',
                'outtmpl': str(OUTPUT_DIR / 'full_video.%(ext)s'),
                'quiet': True,
                'no_warnings': True,
            }
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(VIDEO_SOURCE, download=True)
                self.video_path = Path(ydl.prepare_filename(info))
        else:
            self.video_path = Path(VIDEO_SOURCE)
            if not self.video_path.exists():
                raise FileNotFoundError(f"Video file not found: {self.video_path}")
        
        print(f"[+] Video ready: {self.video_path.name}")

    def extract_and_compress_audio(self):
        """Extracts audio and ensures it's under 20MB."""
        self.print_step(2, 5, "Extracting & Compressing Audio")
        self.audio_path = OUTPUT_DIR / "temp_audio.mp3"
        
        # Get duration
        probe_cmd = [FFMPEG_PATH, "-i", str(self.video_path)]
        result = subprocess.run(probe_cmd, stderr=subprocess.PIPE, text=True)
        duration_match = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", result.stderr)
        
        if duration_match:
            hours, minutes, seconds = map(float, duration_match.groups())
            total_seconds = hours * 3600 + minutes * 60 + seconds
        else:
            total_seconds = 600
            
        target_bitrate = int((MAX_AUDIO_SIZE_MB * 1024 * 1024 * 8) / (total_seconds * 1000))
        target_bitrate = min(max(target_bitrate, 32), 192)
        
        print(f"[*] Target: {target_bitrate}k bitrate | Duration: {total_seconds:.2f}s")
        
        extract_cmd = [
            FFMPEG_PATH, "-y", "-i", str(self.video_path),
            "-vn", "-acodec", "libmp3lame", "-ab", f"{target_bitrate}k",
            "-ac", "1", str(self.audio_path)
        ]
        
        print("[*] FFmpeg process started for audio extraction...", flush=True)
        try:
            # Proper progress monitoring for FFmpeg
            with tqdm(total=int(total_seconds), desc="Extracting Audio", unit="s") as pbar:
                proc = subprocess.Popen(extract_cmd, stderr=subprocess.PIPE, text=True, bufsize=1)
                try:
                    for line in proc.stderr:
                        # Look for time=HH:MM:SS.ms in FFmpeg output
                        match = re.search(r"time=(\d+):(\d+):(\d+\.\d+)", line)
                        if match:
                            h, m, s = map(float, match.groups())
                            current_time = h * 3600 + m * 60 + s
                            pbar.n = min(int(current_time), int(total_seconds))
                            pbar.refresh()
                    proc.wait()
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                        proc.wait()
        finally:
            print("[+] FFmpeg process closed successfully.", flush=True)

        print(f"[+] Audio optimized: {self.audio_path.stat().st_size / 1024 / 1024:.2f} MB")

    def get_segments(self):
        """Gets song segments either from AI or from an existing text file."""
        self.print_step(3, 5, "Identifying Song Segments")
        
        txt_path = OUTPUT_DIR / "timestamps.txt"
        
        if USE_EXISTING_TIMESTAMPS and txt_path.exists():
            print(f"[*] Resuming from existing timestamps: {txt_path}")
            with open(txt_path, "r") as f:
                for line in f:
                    # Match Format: "HH:MM:SS - HH:MM:SS | Title"
                    match = re.match(r"([\d:.]+) - ([\d:.]+) \| (.+)", line.strip())
                    if match:
                        self.segments.append({
                            "start": self.normalize_timestamp(match.group(1)),
                            "end": self.normalize_timestamp(match.group(2)),
                            "title": match.group(3).strip()
                        })
            if self.segments:
                print(f"[+] Successfully loaded {len(self.segments)} songs from file.")
                return

        # Fallback to AI
        self.analyze_with_ai()

    def analyze_with_ai(self):
        """Gemini AI Analysis logic."""
        print("[*] Uploading to Gemini AI (Step 3a)...")
        model = genai.GenerativeModel("models/gemini-3.1-flash-lite")
        
        sample_file = genai.upload_file(path=str(self.audio_path), display_name="Gospel Mix")
        
        # Processing visual
        with tqdm(total=100, desc="Gemini Processing", bar_format='{l_bar}{bar}| {n_fmt}/{total_fmt}%') as pbar:
            while sample_file.state.name == "PROCESSING":
                time.sleep(2)
                pbar.update(10) if pbar.n < 90 else None
                sample_file = genai.get_file(sample_file.name)
            pbar.n = 100
            pbar.refresh()
            
        if sample_file.state.name == "FAILED":
            raise Exception("AI File Processing Failed")

        print("[*] AI Analysis in progress...")
        prompt = """
        You are an expert music analyst specializing in gospel and worship music. Analyze this audio collection carefully.

        TASK: Identify individual gospel songs/hymns and their precise start/end timestamps.

        REQUIREMENTS:
        1. **Maximum Duration**: Try to make each cut duration NOT MORE THAN 2 minutes. If a song goes on longer, capture the best portion under 2 minutes.
        2. **No Duplicates**: Do not create multiple clips of the same song. If a song is repeated or loops, just capture it once.
        3. **Medleys**: Avoid putting multiple songs in one clip. Singers often don't leave gaps between songs in a medley. Use LYRICS to identify when the song changes and split them there.
        4. **Precise Timing**: 
           - Start: Include any intro beats or musical buildup before vocals begin
           - End: Stop at the natural conclusion of the song, before the next song's intro begins
           - Avoid cutting mid-lyric or mid-musical phrase
        5. **Format Requirements**:
           - Return ONLY a valid JSON array
           - Each object: {"start": "HH:MM:SS.mmm", "end": "HH:MM:SS.mmm", "title": "Song Name"}
           - Use EXACTLY HH:MM:SS.mmm format for timestamps
           - Song titles should be recognizable gospel/worship song names

        ANALYSIS APPROACH:
        - Listen for musical transitions, key changes, or tempo shifts
        - Identify vocal entries and exits
        - Recognize common gospel song structures (verse-chorus-bridge)
        - Pay attention to instrumentation changes
        - Note any spoken transitions between songs
        - Listen for lyrical shifts indicating a new song in a medley
        - Keep clips concise (under 2 minutes ideally)
        - Ensure uniqueness (no duplicated songs)
         **Complete Song Boundaries**: Each segment should contain ONE COMPLETE song from start to finish, including:
           - Opening instrumental beats/intro (if present)
           - Main vocals and lyrics
           - Ending instrumental/outro (if present)
           - Natural musical transitions

         **No Overlaps**: Ensure NO overlap between segments. The end of one song should be the start of the next.

         **Song Validation**: For each identified song, verify it's a recognizable gospel/worship song by:
           - Recognizing common lyrics patterns
           - Identifying familiar melodies or chord progressions
           - Confirming it's a complete, standalone piece

        Return the JSON array with all identified songs.
        """
        
        response = model.generate_content([prompt, sample_file])
        
        # Try multiple approaches to extract JSON
        json_text = None
        
        # Method 1: Look for JSON array with regex
        json_match = re.search(r"\[.*\]", response.text, re.DOTALL)
        if json_match:
            json_text = json_match.group()
        else:
            # Method 2: Look for JSON between code blocks
            code_block_match = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", response.text, re.DOTALL | re.IGNORECASE)
            if code_block_match:
                json_text = code_block_match.group(1)
            else:
                # Method 3: Try to find any JSON-like structure
                # Look for opening bracket and find matching closing bracket
                start_idx = response.text.find('[')
                if start_idx != -1:
                    bracket_count = 0
                    for i in range(start_idx, len(response.text)):
                        if response.text[i] == '[':
                            bracket_count += 1
                        elif response.text[i] == ']':
                            bracket_count -= 1
                            if bracket_count == 0:
                                json_text = response.text[start_idx:i+1]
                                break
        
        if json_text:
            try:
                raw_segments = json.loads(json_text)
                self.segments = []
                for seg in raw_segments:
                    if all(key in seg for key in ['start', 'end', 'title']):
                        self.segments.append({
                            "start": self.normalize_timestamp(seg["start"]),
                            "end": self.normalize_timestamp(seg["end"]),
                            "title": seg["title"]
                        })
                
                if not self.segments:
                    raise ValueError("No valid segments found in AI response")
                
                # Validate segments for overlaps and proper ordering
                self._validate_segments()
                
                # Save for future use
                with open(OUTPUT_DIR / "timestamps.txt", "w") as f:
                    for seg in self.segments:
                        f.write(f"{seg['start']} - {seg['end']} | {seg['title']}\n")
                print(f"[+] AI Analysis complete. Saved {len(self.segments)} song markers.")
            except json.JSONDecodeError as e:
                print(f"[!] JSON parsing error: {e}")
                print(f"[!] AI Response: {response.text[:500]}...")
                raise ValueError("AI response contains invalid JSON")
        else:
            print(f"[!] Could not find JSON in AI response")
            print(f"[!] AI Response: {response.text[:500]}...")
            raise ValueError("AI response could not be parsed as JSON.")

    def _validate_segments(self):
        """Validate that segments are properly ordered and don't overlap."""
        if not self.segments:
            return
            
        # Sort segments by start time
        self.segments.sort(key=lambda x: self.timestamp_to_seconds(x['start']))
        
        for i, seg in enumerate(self.segments):
            start_sec = self.timestamp_to_seconds(seg['start'])
            end_sec = self.timestamp_to_seconds(seg['end'])
            
            # Check for negative duration
            if end_sec <= start_sec:
                raise ValueError(f"Invalid segment duration for '{seg['title']}': start >= end")
            
            # Check for overlap with next segment (if not the last one)
            if i < len(self.segments) - 1:
                next_start_sec = self.timestamp_to_seconds(self.segments[i+1]['start'])
                if end_sec > next_start_sec:
                    print(f"[!] Warning: Overlap detected between '{seg['title']}' and '{self.segments[i+1]['title']}'")
                    # Auto-fix by adjusting end time to prevent overlap
                    seg['end'] = self.segments[i+1]['start']
                    print(f"[+] Auto-corrected end time to {seg['end']}")


    def split_video(self):
        """Splits video into segments with progress bar."""
        self.print_step(4, 5, "Splitting Video into Clips")
        
        for i, seg in enumerate(tqdm(self.segments, desc="Processing Songs")):
            safe_title = re.sub(r'[\\/*?:"<>|]', "", seg['title']).replace(" ", "_")
            output_file = OUTPUT_DIR / f"{safe_title}.mp4"

            start_seconds = self.timestamp_to_seconds(seg['start'])
            end_seconds = self.timestamp_to_seconds(seg['end'])
            duration_seconds = end_seconds - start_seconds
            if duration_seconds <= 0:
                raise ValueError(f"Invalid segment duration for '{seg['title']}': start={seg['start']} ({start_seconds}s) end={seg['end']} ({end_seconds}s)")

            split_cmd = [
                FFMPEG_PATH, "-y", "-i", str(self.video_path),
                "-ss", seg['start'], "-to", seg['end'],
                "-avoid_negative_ts", "make_zero"
            ]
            
            # If mobile, crop to square (smallest dimension) centered. Requires re-encoding video.
            if ORIENTATION.lower() == "mobile":
                split_cmd.extend([
                    "-vf", "crop='min(iw,ih)':'min(iw,ih)'",
                    "-c:v", "libx264", "-c:a", "copy"
                ])
            else:
                split_cmd.extend(["-c", "copy"])
                
            split_cmd.append(str(output_file))
            
            print(f"[*] FFmpeg process started for video splitting ({seg['title']})...", flush=True)
            try:
                proc = subprocess.Popen(split_cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                try:
                    proc.communicate()
                    if proc.returncode != 0:
                        raise subprocess.CalledProcessError(proc.returncode, split_cmd)
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                        proc.wait()
            finally:
                print(f"[+] FFmpeg process closed successfully ({seg['title']}).", flush=True)
                
            seg['file_path'] = output_file

        print(f"[+] Video splitting complete. Clips saved in '{OUTPUT_DIR}'")

    def handle_upload(self):
        """Optional upload to Cloudinary."""
        if not CLOUDINARY_UPLOAD:
            self.print_step(5, 5, "Upload Skipped")
            return

        self.print_step(5, 5, "Uploading to Cloudinary")
        for seg in tqdm(self.segments, desc="Uploading Clips"):
            cloudinary.uploader.upload(
                str(seg['file_path']),
                resource_type="video",
                public_id=f"gospel_songs/{seg['file_path'].stem}"
            )

def main():
    print("\n\033[92m\033[1m=== SMART MEDIA SONG PROCESSOR ===\033[0m")
    
    processor = MediaProcessor()
    try:
        processor.download_video()
        
        # Audio extraction only needed if segments aren't already identified
        if not (USE_EXISTING_TIMESTAMPS and (OUTPUT_DIR / "timestamps.txt").exists()):
            processor.extract_and_compress_audio()
        else:
            print("\n[!] Skipping audio extraction (resuming from existing txt file)")
            
        processor.get_segments()
        processor.split_video()
        processor.handle_upload()
        
        print("\n\033[92m[SUCCESS] All steps completed! Enjoy your music clips.\033[0m\n")
    except KeyboardInterrupt:
        print("\n\n[!] Process interrupted by user.")
    except Exception as e:
        print(f"\n\033[91m[ERROR] {e}\033[0m")

if __name__ == "__main__":
    main()
