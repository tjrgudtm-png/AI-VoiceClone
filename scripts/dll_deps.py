"""Windows DLL/EXE가 의존하는 DLL 목록을 보여주고, 어떤 게 없는지 알려주는 도구.

사용법 (GPT-SoVITS 폴더에서):
    runtime\\python.exe dll_deps.py runtime\\Lib\\site-packages\\ctranslate2\\ctranslate2.dll

외부 라이브러리 없이 PE 파일의 import 테이블을 직접 읽습니다.
각 의존 DLL을 (1) 같은 폴더 (2) 인자로 준 --extra 폴더들 (3) PATH (4) C:\\Windows\\System32 에서 찾아
"찾음/없음"을 표시합니다.
"""
from __future__ import annotations

import argparse
import os
import struct
import sys
from pathlib import Path


def read_imports(path: Path) -> list[str]:
    data = path.read_bytes()
    if data[:2] != b"MZ":
        raise ValueError("PE 파일이 아닙니다")
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    if data[pe:pe + 4] != b"PE\0\0":
        raise ValueError("PE 헤더를 찾지 못했습니다")
    n_sections = struct.unpack_from("<H", data, pe + 6)[0]
    opt_size = struct.unpack_from("<H", data, pe + 20)[0]
    opt = pe + 24
    magic = struct.unpack_from("<H", data, opt)[0]
    dd = opt + (112 if magic == 0x20B else 96)  # data directory 시작
    sections = []
    sec = opt + opt_size
    for i in range(n_sections):
        o = sec + 40 * i
        vsize, vaddr, rsize, rptr = struct.unpack_from("<IIII", data, o + 8)
        sections.append((vaddr, max(vsize, rsize), rptr))

    def rva(r: int) -> int:
        for va, size, ptr in sections:
            if va <= r < va + size:
                return r - va + ptr
        raise ValueError(f"RVA 0x{r:x} 변환 실패")

    def cstr(off: int) -> str:
        end = data.index(b"\0", off)
        return data[off:end].decode("ascii", "replace")

    names: list[str] = []
    # 일반 import (index 1) 와 delay-load import (index 13)
    imp_rva, imp_size = struct.unpack_from("<II", data, dd + 8 * 1)
    if imp_rva:
        o = rva(imp_rva)
        while True:
            fields = struct.unpack_from("<IIIII", data, o)
            if fields[3] == 0:
                break
            names.append(cstr(rva(fields[3])))
            o += 20
    dl_rva, _ = struct.unpack_from("<II", data, dd + 8 * 13)
    if dl_rva:
        o = rva(dl_rva)
        while True:
            fields = struct.unpack_from("<IIIIIIII", data, o)
            if fields[1] == 0:
                break
            names.append(cstr(rva(fields[1])) + "  (필요할 때 로드)")
            o += 32
    return names


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("dll")
    ap.add_argument("--extra", nargs="*", default=[], help="추가로 찾아볼 폴더")
    a = ap.parse_args()
    target = Path(a.dll)
    folders = [target.parent, *map(Path, a.extra)]
    folders += [Path(p) for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    sysdir = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32"
    folders.append(sysdir)

    missing = 0
    for name in read_imports(target):
        base = name.split()[0]
        if base.lower().startswith(("api-ms-win-", "ext-ms-")):
            print(f"  [시스템] {name}")
            continue
        found = next((f for f in folders if (f / base).exists()), None)
        if found:
            print(f"  [찾음]   {name}  ← {found}")
        else:
            print(f"  [없음]   {name}")
            missing += 1
    print(f"\n없는 DLL: {missing}개")
    return 0


if __name__ == "__main__":
    sys.exit(main())
