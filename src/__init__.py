"""덜붐 앱 코드.

맥·윈도우에서는 Python이 운영체제의 인증서 목록(맥 키체인 등)을 쓰게 한다.
보안 프로그램이나 학교·회사 네트워크가 HTTPS를 검사하면 Python 기본 인증서 목록으로는
'self-signed certificate in certificate chain' 오류가 나는데, 브라우저처럼 운영체제 목록을 쓰면 해결된다.
인증서 확인을 끄는 것이 아니다.
"""
import sys

if sys.platform in ("darwin", "win32"):
    try:
        import truststore

        truststore.inject_into_ssl()
    except Exception:  # noqa: BLE001 — truststore가 없으면 Python 기본 인증서 목록 그대로
        pass
