import time
from faster_whisper import WhisperModel

AUDIO_FILE = "/opt/stt-ai/audio/ready/test.mp3"

print("Whisper 모델 로딩 중...")

start = time.time()

model = WhisperModel(
    "large-v3-turbo",
    device="cuda",
    compute_type="float16",
)

print(f"모델 로딩 완료: {time.time() - start:.2f}초")
print("STT 시작...")

stt_start = time.time()

segments, info = model.transcribe(
    AUDIO_FILE,
    language="ko",
    beam_size=5,
    vad_filter=True,
)

print(f"감지 언어: {info.language}")
print("-" * 60)

full_text = []

for segment in segments:
    text = segment.text.strip()
    full_text.append(text)

    print(
        f"[{segment.start:7.2f}s -> {segment.end:7.2f}s] "
        f"{text}"
    )

print("-" * 60)

print("전체 텍스트:")
print(" ".join(full_text))

print("-" * 60)
print(f"STT 처리시간: {time.time() - stt_start:.2f}초")
