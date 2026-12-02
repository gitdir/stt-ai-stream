"""DGX 로컬 분석용 음성파일을 16 kHz 모노 WAV로 변환한다."""

import os
import subprocess
import time
from pathlib import Path


class AudioService:
    @staticmethod
    def convert_to_wav(source_path: str | Path, output_path: str | Path) -> Path:
        """원본을 변경하지 않고 WAV를 생성한다. 실패한 임시 파일은 보존한다."""
        source_path = Path(source_path)
        output_path = Path(output_path)

        if not source_path.is_file():
            raise FileNotFoundError(f"음성파일을 찾을 수 없습니다: {source_path}")

        if source_path.resolve() == output_path.resolve():
            raise ValueError("입력 파일과 출력 파일의 경로가 같을 수 없습니다.")

        output_path.parent.mkdir(parents=True, exist_ok=True)
        if output_path.exists():
            if output_path.is_file() and output_path.stat().st_size > 0:
                return output_path
            raise RuntimeError(f"기존 WAV 파일이 비정상적입니다: {output_path}")

        temp_path = output_path.with_name(
            f".{output_path.stem}.{os.getpid()}.{time.time_ns()}.wav"
        )
        command = [
            "ffmpeg", "-nostdin", "-n", "-v", "error",
            "-i", str(source_path), "-ac", "1", "-ar", "16000",
            "-c:a", "pcm_s16le", str(temp_path),
        ]
        try:
            result = subprocess.run(command, capture_output=True, text=True, check=False)
        except FileNotFoundError as error:
            raise RuntimeError("ffmpeg 실행 파일을 찾을 수 없습니다.") from error

        if result.returncode != 0:
            raise RuntimeError("WAV 변환 실패: " + (result.stderr.strip() or "알 수 없는 오류"))
        if not temp_path.is_file() or temp_path.stat().st_size == 0:
            raise RuntimeError("정상적인 WAV 파일이 생성되지 않았습니다.")

        # 기존 결과를 덮어쓰지 않는다. 실패한 임시 WAV는 원인 확인을 위해 남긴다.
        try:
            os.link(temp_path, output_path)
        except FileExistsError as error:
            raise RuntimeError(f"변환 중 동일한 WAV 파일이 생성되었습니다: {output_path}") from error
        temp_path.unlink()
        return output_path
