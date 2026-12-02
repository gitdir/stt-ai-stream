"""이전 STTWorker 호출부를 현재 STT-Stream 분석 파이프라인에 연결한다.

신규 분석 요청은 queue_runner.py를 통해 처리하는 것을 권장한다.
이 모듈은 녹취 서버 원본이나 DGX 분석용 파일을 직접 이동·삭제하지 않는다.
"""

import json
import subprocess
import sys
from pathlib import Path

from config.settings import (
    BASE_DIR,
    SUPPORTED_AUDIO_EXTENSIONS,
    get_client_dirs,
    validate_client_key,
)


class STTWorker:
    """기존 호출부를 위한 호환 클래스. 실제 분석은 main.py에 위임한다."""

    def __init__(self, client_key: str):
        self.client_key = validate_client_key(client_key)
        self.dirs = get_client_dirs(self.client_key)

    def get_ready_files(self) -> list[Path]:
        """해당 고객사의 WAITING 상태인 DGX 분석용 복사본만 조회한다."""
        ready_files = []
        for path in self.dirs["ready"].iterdir():
            if not path.is_file() or path.suffix.lower() not in SUPPORTED_AUDIO_EXTENSIONS:
                continue

            status_path = self.dirs["status"] / f"{path.stem}.json"
            try:
                with status_path.open("r", encoding="utf-8") as file:
                    status_data = json.load(file)
            except (OSError, ValueError):
                continue

            if not isinstance(status_data, dict):
                continue
            if (
                status_data.get("status") == "WAITING"
                and status_data.get("client_key") == self.client_key
                and status_data.get("customer_key") == path.stem
            ):
                ready_files.append(path)

        return sorted(ready_files)

    def run(self) -> None:
        """현재의 STT → 화자분리 → Qwen 전체 파이프라인을 실행한다."""
        files = self.get_ready_files()
        print(f"[WORKER] 처리 대상: {len(files)}개", flush=True)
        if not files:
            return

        # 단일 모델 프로세스에서 모든 단계를 섞지 않고 현재 진입점에 위임한다.
        # 동시 실행을 방지하려면 이 호환 클래스 대신 queue_runner를 사용한다.
        subprocess.run(
            [sys.executable, str(BASE_DIR / "main.py"), self.client_key],
            cwd=str(BASE_DIR),
            check=True,
        )

    def process_file(self, source_path: str | Path) -> None:
        """개별 파일 직접 처리 대신 현재 클라이언트의 전체 대기열을 실행한다."""
        source_path = Path(source_path)
        if source_path not in self.get_ready_files():
            raise ValueError("해당 client_key의 WAITING 음성파일이 아닙니다.")
        # main.py는 클라이언트별 WAITING 파일을 일괄 처리한다.
        self.run()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("사용법: python -m app.workers.stt_worker <client_key>")
        sys.exit(1)
    STTWorker(sys.argv[1]).run()
