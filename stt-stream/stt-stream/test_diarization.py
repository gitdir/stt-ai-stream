import sys

import torch
from pyannote.audio import Pipeline


if len(sys.argv) < 2:
    print("사용법: python test_diarization.py 음성파일")
    sys.exit(1)


audio_path = sys.argv[1]

print("Community-1 모델 로딩 중...")

pipeline = Pipeline.from_pretrained(
    "pyannote/speaker-diarization-community-1"
)

# GPU 사용
if torch.cuda.is_available():
    pipeline.to(torch.device("cuda"))
    print("GPU 사용: CUDA")
else:
    print("GPU 사용 불가: CPU")

print("화자 분리 시작...")

output = pipeline(
    audio_path,
    num_speakers=2,
)

print()
print("=" * 70)
print("화자 분리 결과")
print("=" * 70)

for turn, speaker in output.speaker_diarization:
    print(
        f"{turn.start:8.2f} ~ "
        f"{turn.end:8.2f}  "
        f"{speaker}"
    )