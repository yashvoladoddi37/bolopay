import requests
import sys
import os

from dotenv import load_dotenv
load_dotenv()
SARVAM_API_KEY = os.environ.get("SARVAM_API_KEY")

def transcribe(audio_path, mode="transcribe"):
    """
    Modes: transcribe, translate, verbatim, translit, codemix
    - transcribe: standard transcription in original language
    - translate: transcribe + translate to English
    - codemix: handles Hinglish/code-mixed speech
    """
    url = "https://api.sarvam.ai/speech-to-text"
    headers = {
        "api-subscription-key": SARVAM_API_KEY
    }

    with open(audio_path, "rb") as f:
        files = {
            "file": (os.path.basename(audio_path), f, "audio/wav")
        }
        data = {
            "model": "saaras:v3",
            "language_code": "hi-IN",
            "mode": mode
        }

        print(f"Sending {audio_path} to Sarvam STT (mode={mode})...")
        response = requests.post(url, headers=headers, files=files, data=data)

    if response.status_code == 200:
        result = response.json()
        print(f"\nStatus: OK")
        print(f"Transcript: {result.get('transcript', 'N/A')}")
        print(f"Language: {result.get('language_code', 'N/A')}")
        print(f"\nFull response: {result}")
        return result
    else:
        print(f"\nError {response.status_code}: {response.text}")
        return None


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python test_sarvam.py <audio_file> [mode]")
        print("Modes: transcribe, translate, verbatim, translit, codemix")
        print("\nNo audio file? Record one first:")
        print("  - Use your phone's voice recorder app")
        print("  - Say something in Hinglish like:")
        print('    "Rahul ka 3 tshirt ka order hai, 2100 rupees, UPI link bhej do"')
        print("  - Transfer the file here and run:")
        print("    python test_sarvam.py recording.wav")
        sys.exit(1)

    audio_path = sys.argv[1]
    mode = sys.argv[2] if len(sys.argv) > 2 else "transcribe"

    if not os.path.exists(audio_path):
        print(f"File not found: {audio_path}")
        sys.exit(1)

    transcribe(audio_path, mode)
