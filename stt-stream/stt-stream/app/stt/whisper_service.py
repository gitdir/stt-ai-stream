"""한우물 상담 녹취를 Whisper로 한국어 전사한다."""

from pathlib import Path

from faster_whisper import WhisperModel


class WhisperService:
    def __init__(self):
        print("[STT] Whisper 모델 로딩...")
        self.model = WhisperModel(
            "large-v3-turbo",
            device="cuda",
            compute_type="float16",
        )
        print("[STT] Whisper 모델 로딩 완료")

        # 상담 음성에서 자주 사용하는 고유명사와 용어를 전사 힌트로 제공한다.
        self.initial_prompt = (
            "한우물 고객상담 통화입니다. "
            "상담원과 고객이 정수기 제품, 렌탈, 구매, 계약, 설치, 결제, 필터, 납부, 미납, 비용, 약정, "
            "할인 혜택 및 사후서비스에 대해 상담합니다. "
            "상담원 이름: "
            "민경주, 오정미, 강성경, 이계숙, 안지원, 윤현수, 윤영준, "
            "정진희, 이근정, 김근아, 고경선. "
            "브랜드 및 주요 용어: "
            "한우물, 정수기, 렌탈, 렌탈료, 월렌탈료, 월납입금, 새기계, "
            "약정, 약정기간, 의무사용기간, 계약, 계약기간, 계약조건, "
            "신규계약, 재계약, 재렌탈, 계약변경, 계약해지, "
            "보상판매, 기존제품 반납, 제품반납, "
            "할인, 할인혜택, 사은품, 감사사은품, 쿠폰, "
            "설치, 설치비, 설치일정, 설치기사, 방문설치, "
            "무상서비스, 유상서비스, AS, A/S, "
            "필터, 필터교체, 필터관리, 방문관리, 자가관리, "
            "결제, 카드결제, 현금결제, 결제수단, 현금영수증, "
            "일시불, 할부, 자동이체, "
            "냉수, 온수, 정수, 직수, 출수, 생수, "
            "냉온정수기, 직수정수기, 정수전용. "
            "상담원의 이름과 한우물 브랜드명, 제품명, 계약 및 렌탈 관련 "
            "전문용어를 정확하게 받아씁니다."
        )

    def transcribe(self, audio_path: str | Path) -> dict:
        """입력 음성을 전사하고 기존 결과 JSON 구조를 유지한다."""
        audio_path = Path(audio_path)
        if not audio_path.is_file():
            raise FileNotFoundError(f"음성파일을 찾을 수 없습니다: {audio_path}")

        segments, info = self.model.transcribe(
            str(audio_path),
            language="ko",
            beam_size=5,
            vad_filter=True,
            word_timestamps=True,
            initial_prompt=self.initial_prompt,
        )

        text_list = []
        segment_list = []
        for segment in segments:
            text = segment.text.strip()
            if not text:
                continue
            text_list.append(text)

            words = []
            for word in segment.words or []:
                word_text = str(word.word).strip()
                if not word_text:
                    continue
                words.append({
                    "start": round(float(word.start), 3),
                    "end": round(float(word.end), 3),
                    "word": word_text,
                })

            segment_list.append({
                "start": round(float(segment.start), 2),
                "end": round(float(segment.end), 2),
                "text": text,
                "words": words,
            })

        return {
            "language": info.language,
            "text": " ".join(text_list),
            "segments": segment_list,
        }
