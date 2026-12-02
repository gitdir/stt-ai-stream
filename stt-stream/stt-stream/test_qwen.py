import json

from app.llm.qwen_service import QwenService


def main():
    qwen = QwenService()

    transcript = """
    고객이 지난달보다 요금이 많이 나왔다고 문의했습니다.
    상담원은 사용 내역을 확인한 뒤 추가 요금이 발생한 이유를 설명했습니다.
    고객은 상세 내역을 문자로 보내달라고 요청했습니다.
    """

    print("[QWEN] 분석 시작...")

    result = qwen.analyze(transcript)

    print("[QWEN] 분석 완료")
    print(
        json.dumps(
            result,
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
