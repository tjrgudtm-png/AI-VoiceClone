"""Windows에서 eunjeon(C++ 빌드 필요) 없이 GPT-SoVITS 한국어 전처리를 돌리기 위한 연결 모듈 설치기.

배경:
  GPT-SoVITS 의 한국어 발음 변환(g2pk2)은 Windows 에서 `eunjeon` 패키지를 요구하는데,
  eunjeon 은 Windows 용 설치 파일이 Python 3.6 용밖에 없어서 최신 파이썬에서는
  Microsoft C++ Build Tools 로 직접 빌드해야 합니다.
  g2pk2 가 형태소 분석기에서 쓰는 기능은 `Mecab().pos(문장)` 하나뿐이라,
  Windows 용 설치 파일이 있는 python-mecab-ko 를 `eunjeon` 이라는 이름으로 이어 줍니다.

사용법 (GPT-SoVITS 폴더에서):
    runtime\\python.exe -m pip install python-mecab-ko
    runtime\\python.exe scripts\\install_eunjeon_shim.py

되돌리기: runtime\\Lib\\site-packages\\eunjeon 폴더를 지우면 됩니다.
"""
from __future__ import annotations

import sysconfig
from pathlib import Path

SHIM = '''"""eunjeon 호환 연결 모듈 (python-mecab-ko 사용). install_eunjeon_shim.py 가 만든 파일."""
from mecab import MeCab as _MeCab


class Mecab(_MeCab):
    def __init__(self, dicpath=None, *args, **kwargs):
        # eunjeon 은 dicpath 를 받지만, python-mecab-ko 는 자체 사전을 씁니다.
        super().__init__()
'''


def main() -> int:
    try:
        import mecab  # noqa: F401
    except Exception as e:  # noqa: BLE001
        print(f"[실패] python-mecab-ko 를 불러올 수 없습니다: {e}")
        print("  먼저 실행하세요:  runtime\\python.exe -m pip install python-mecab-ko")
        return 1

    target = Path(sysconfig.get_paths()["purelib"]) / "eunjeon"
    if (target / "_MeCab.pyd").exists() or any(target.glob("_MeCab*")):
        print(f"[중단] {target} 에 진짜 eunjeon 이 이미 설치돼 있습니다. 건드리지 않습니다.")
        return 0
    target.mkdir(parents=True, exist_ok=True)
    (target / "__init__.py").write_text(SHIM, encoding="utf-8")
    print(f"[설치] {target}\\__init__.py")

    # 검증: 새 인터프리터 없이 바로 불러서 형태소 분석이 되는지 확인
    import importlib
    import sys

    sys.modules.pop("eunjeon", None)
    importlib.invalidate_caches()
    from eunjeon import Mecab

    out = Mecab().pos("자 그럼 시작해 볼까요?")
    print("[검증]", out)
    if not out:
        print("[실패] 형태소 분석 결과가 비었습니다.")
        return 1
    print("\n완료! 이제 WebUI에서 1A 원클릭 실행을 다시 하세요.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
