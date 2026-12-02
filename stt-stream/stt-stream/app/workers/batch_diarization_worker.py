"""STT가 완료된 녹취의 화자를 분리하고 대화 블록을 생성한다."""

import json
import os
import sys
import time
from pathlib import Path
from uuid import uuid4

from app.stt.diarization_service import DiarizationService
from config.settings import get_client_dirs


def save_json(path: Path, data: dict) -> None:
    """완성되지 않은 JSON이 노출되지 않도록 같은 폴더에서 원자적으로 저장한다."""
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        with temporary.open("x", encoding="utf-8") as file:
            json.dump(data, file, ensure_ascii=False, indent=2)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def update_status(
    status_dir: Path,
    client_key: str,
    customer_key: str,
    filename: str,
    status: str,
    message: str,
) -> None:
    """기존 상태의 부가 정보를 보존하면서 처리 상태를 갱신한다."""
    status_path = status_dir / f"{customer_key}.json"
    data = {}
    if status_path.is_file():
        try:
            with status_path.open("r", encoding="utf-8") as file:
                existing = json.load(file)
            if isinstance(existing, dict):
                data = existing
        except (OSError, ValueError):
            pass

    data.update({
        "client_key": client_key,
        "customer_key": customer_key,
        "filename": filename,
        "status": status,
        "message": message,
    })
    save_json(status_path, data)


def is_stt_done(status_dir: Path, customer_key: str) -> bool:
    """STT 완료 상태의 녹취만 화자분리 대상으로 선택한다."""
    status_path = status_dir / f"{customer_key}.json"
    if not status_path.is_file():
        return False
    try:
        with status_path.open("r", encoding="utf-8") as file:
            data = json.load(file)
    except (OSError, ValueError):
        return False
    return isinstance(data, dict) and data.get("status") == "STT_DONE"


def get_overlap(start1: float, end1: float, start2: float, end2: float) -> float:
    """두 구간이 겹치는 시간을 초 단위로 반환한다."""
    return max(0.0, min(end1, end2) - max(start1, start2))


def find_speaker(
    segment_start: float,
    segment_end: float,
    diarization: list[dict],
) -> str:
    """겹침 시간이 가장 긴 화자를 선택하고, 없으면 가장 가까운 구간의 화자를 선택한다."""
    speaker_overlap: dict[str, float] = {}
    for item in diarization:
        overlap = get_overlap(
            segment_start, segment_end,
            float(item["start"]), float(item["end"]),
        )
        if overlap > 0:
            speaker = str(item["speaker"])
            speaker_overlap[speaker] = speaker_overlap.get(speaker, 0.0) + overlap

    if speaker_overlap:
        return max(speaker_overlap, key=speaker_overlap.get)

    # 겹치는 구간이 없을 때는 세그먼트와 화자 구간 사이의 실제 간격을 사용한다.
    nearest_speaker = "UNKNOWN"
    nearest_distance = float("inf")
    for item in diarization:
        start = float(item["start"])
        end = float(item["end"])
        distance = max(start - segment_end, segment_start - end, 0.0)
        if distance < nearest_distance:
            nearest_distance = distance
            nearest_speaker = str(item["speaker"])
    return nearest_speaker


def build_dialogue(
    whisper_segments: list[dict],
    diarization: list[dict],
) -> list[dict]:
    """단어별 시간 정보를 우선 사용하고 없으면 STT 세그먼트 단위로 화자를 배정한다."""
    dialogue: list[dict] = []

    def append_item(speaker: str, start: float, end: float, item_text: str) -> None:
        item_text = str(item_text).strip()
        if not item_text:
            return
        if dialogue and dialogue[-1]["speaker"] == speaker:
            dialogue[-1]["end"] = round(max(dialogue[-1]["end"], end), 3)
            dialogue[-1]["text"] = dialogue[-1]["text"].rstrip() + " " + item_text
            return
        dialogue.append({
            "speaker": speaker,
            "start": round(start, 3),
            "end": round(end, 3),
            "text": item_text,
        })

    for segment in whisper_segments:
        words = segment.get("words") or []
        if words:
            for word in words:
                word_text = str(word.get("word", "")).strip()
                if not word_text:
                    continue
                start = float(word.get("start", segment.get("start", 0)))
                end = float(word.get("end", start))
                speaker = find_speaker(start, end, diarization)
                append_item(speaker, start, end, word_text)
            continue

        segment_text = str(segment.get("text", "")).strip()
        if not segment_text:
            continue
        start = float(segment.get("start", 0))
        end = float(segment.get("end", start))
        speaker = find_speaker(start, end, diarization)
        append_item(speaker, start, end, segment_text)

    return dialogue


def main() -> None:
    if len(sys.argv) != 2:
        print("[DIARIZATION] 사용법: python -m app.workers.batch_diarization_worker <client_key>")
        sys.exit(1)

    try:
        client_key = sys.argv[1].strip()
        dirs = get_client_dirs(client_key)
    except ValueError as error:
        print(f"[DIARIZATION] client_key 오류: {error}")
        sys.exit(1)

    work_dir = dirs["work"]
    status_dir = dirs["status"]
    work_files = sorted(
        path for path in work_dir.glob("*.json")
        if path.is_file() and is_stt_done(status_dir, path.stem)
    )
    if not work_files:
        print(f"[DIARIZATION] 처리할 파일이 없습니다. (client_key={client_key})")
        return

    print(f"[DIARIZATION] client_key: {client_key}")
    print(f"[DIARIZATION] 처리 대상: {len(work_files)}개")
    diarization_service = DiarizationService()
    failed_count = 0

    for work_path in work_files:
        customer_key = work_path.stem
        filename = work_path.name
        try:
            with work_path.open("r", encoding="utf-8") as file:
                work_data = json.load(file)
            if not isinstance(work_data, dict):
                raise ValueError("작업 JSON 형식이 올바르지 않습니다.")
            if str(work_data.get("client_key", client_key)) != client_key:
                print(f"[DIARIZATION] 건너뜀: {work_path.name} (client_key 불일치)")
                continue
            if str(work_data.get("customer_key", customer_key)) != customer_key:
                raise ValueError("작업 파일명과 customer_key가 일치하지 않습니다.")

            filename = str(work_data.get("source_file", filename))
            wav_value = work_data.get("wav_path")
            if not wav_value:
                raise RuntimeError("WAV 파일 경로가 없습니다.")
            wav_path = Path(wav_value).resolve()
            if wav_path != (work_dir / f"{customer_key}.wav").resolve():
                raise ValueError("WAV 경로가 해당 작업 파일과 일치하지 않습니다.")
            if not wav_path.is_file():
                raise FileNotFoundError(f"WAV 파일이 없습니다: {wav_path}")
            if not is_stt_done(status_dir, customer_key):
                print(f"[DIARIZATION] 건너뜀: {filename} (STT_DONE 아님)")
                continue

            print(f"[DIARIZATION] 시작: {filename}")
            update_status(
                status_dir, client_key, customer_key, filename,
                "DIARIZATION_PROCESSING", "상담원과 고객의 음성을 구분하고 있습니다.",
            )
            start_time = time.time()
            diarization = diarization_service.diarize(
                wav_path, min_speakers=1, max_speakers=2,
            )
            dialogue = build_dialogue(work_data.get("segments", []), diarization)
            elapsed = round(time.time() - start_time, 2)
            work_data["diarization"] = diarization
            work_data["dialogue"] = dialogue
            work_data["diarization_seconds"] = elapsed
            save_json(work_path, work_data)
            update_status(
                status_dir, client_key, customer_key, filename,
                "DIARIZATION_DONE", "화자 분리가 완료되었습니다.",
            )
            print(f"[DIARIZATION] 완료: {filename} ({elapsed}초)")
            print(f"[DIARIZATION] 대화 블록: {len(dialogue)}개")
        except Exception as error:
            failed_count += 1
            print(f"[DIARIZATION] 실패: {filename}: {error}")
            update_status(
                status_dir, client_key, customer_key, filename, "FAILED", str(error),
            )
            # 실패한 DGX 복사본 및 임시 WAV는 재처리를 위해 보존한다.

    if failed_count:
        print(f"[DIARIZATION] 실패 건수: {failed_count}")
        sys.exit(1)


if __name__ == "__main__":
    main()
