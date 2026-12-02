from pathlib import Path
import re


# 현재 settings.py가 속한 프로젝트의 최상위 디렉터리를 사용한다.
# /opt/stt-ai와 /opt/stt-stream의 작업 경로가 섞이지 않도록 한다.
BASE_DIR = Path(__file__).resolve().parent.parent
AUDIO_DIR = BASE_DIR / "audio"
STATUS_DIR = BASE_DIR / "status"

# 여러 PC의 분석 요청을 순차 처리하기 위한 큐
QUEUE_DIR = BASE_DIR / "queue"
QUEUE_DIR.mkdir(parents=True, exist_ok=True)

SUPPORTED_AUDIO_EXTENSIONS = {
    ".mp3",
    ".wav",
    ".m4a",
    ".flac",
    ".ogg",
    ".aac",
}


def validate_client_key(client_key: str) -> str:
    """client_key를 검증하여 안전한 디렉터리 이름만 허용한다."""
    client_key = str(client_key).strip()

    if not client_key:
        raise ValueError("client_key가 없습니다.")

    # 영문자·숫자·밑줄·하이픈만 허용하여 경로 조작을 방지한다.
    if not re.fullmatch(r"[A-Za-z0-9_-]+", client_key):
        raise ValueError("올바르지 않은 client_key입니다.")

    return client_key


def get_client_dirs(client_key: str) -> dict[str, Path]:
    """client_key별 작업 디렉터리를 생성하고 반환한다.

    예:
        /opt/stt-stream/audio/{client_key}/ready
        /opt/stt-stream/status/{client_key}
    """
    client_key = validate_client_key(client_key)
    client_audio_dir = AUDIO_DIR / client_key
    client_status_dir = STATUS_DIR / client_key

    directories = {
        "audio": client_audio_dir,
        "incoming": client_audio_dir / "incoming",
        "ready": client_audio_dir / "ready",
        "processing": client_audio_dir / "processing",
        "work": client_audio_dir / "work",
        "completed": client_audio_dir / "completed",
        "failed": client_audio_dir / "failed",
        "status": client_status_dir,
    }

    for directory in directories.values():
        directory.mkdir(parents=True, exist_ok=True)

    return directories
