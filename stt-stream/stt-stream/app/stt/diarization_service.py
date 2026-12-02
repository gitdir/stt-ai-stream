
from pathlib import Path

import torch
from torchcodec.decoders import AudioDecoder
from pyannote.audio import Pipeline


class DiarizationService:
    def __init__(self):
        self.pipeline = Pipeline.from_pretrained(
            "pyannote/speaker-diarization-community-1"
        )

        if torch.cuda.is_available():
            self.pipeline.to(
                torch.device("cuda")
            )

    def diarize(
        self,
        audio_path: str | Path,
        min_speakers: int = 1,
        max_speakers: int = 2,
    ) -> list[dict]:
        audio_path = Path(audio_path)

        if not audio_path.exists():
            raise FileNotFoundError(
                f"음성파일을 찾을 수 없습니다: {audio_path}"
            )

        # 전체 음성 디코딩 (MP3 구간 디코딩 오류 방지)
        decoder = AudioDecoder(
            str(audio_path),
            sample_rate=16000,
        )
        samples = decoder.get_all_samples()

        # GPU 화자분리
        output = self.pipeline(
            {
                "waveform": samples.data,
                "sample_rate": samples.sample_rate,
            },
            min_speakers=min_speakers,
            max_speakers=max_speakers,
        )

        segments = []

        for turn, speaker in output.speaker_diarization:
            segments.append({
                "start": round(
                    float(turn.start),
                    3,
                ),
                "end": round(
                    float(turn.end),
                    3,
                ),
                "speaker": speaker,
            })

        return segments
