"""학습이 끝난 GPT-SoVITS 모델을 정리(+ 비공개 저장소에 올리기)하는 도구.

하는 일
  1. 가장 최근 GPT(.ckpt) / SoVITS(.pth) 가중치를 찾아 검증 (파일이 끝까지 저장됐는지)
  2. 음성 합성 때 쓸 '참고 음성' 후보 5개를 자동으로 고르기 (3~10초, 또렷한 문장)
  3. voice_clone_export\\<이름>\\ 폴더에 모아서 MANIFEST.json, USAGE.md 작성
  4. (--repo 와 --push) 저장소 폴더의 models\\<이름>\\ 으로 복사하고 git 에 올리기

사용법 (GPT-SoVITS 폴더에서)
  정리만:       runtime\\python.exe package_model.py
  정리+올리기:  runtime\\python.exe package_model.py --repo C:\\AI\\AI-VoiceClone --push

⚠ 내 목소리 모델입니다. 반드시 '비공개' 저장소에만 올리세요.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import time
import wave
import zipfile
from pathlib import Path


def sha256(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def detect_name(root: Path) -> str | None:
    logs = root / "logs"
    if not logs.is_dir():
        return None
    cands = [d for d in logs.iterdir() if d.is_dir() and (d / "6-name2semantic.tsv").exists()]
    return max(cands, key=lambda d: d.stat().st_mtime).name if cands else None


def find_weights(root: Path, folder_glob: str, ext: str, name: str) -> list[Path]:
    files: list[Path] = []
    for d in root.glob(folder_glob):
        if d.is_dir():
            files += [f for f in d.glob(f"*{ext}") if f.stem.startswith(name)]
    return sorted(files, key=lambda f: f.stat().st_mtime, reverse=True)


def check_weight(p: Path) -> str | None:
    """문제가 있으면 설명을, 정상이면 None 을 돌려준다."""
    if p.stat().st_size < 1_000_000:
        return f"파일이 너무 작습니다 ({p.stat().st_size} bytes) — 저장이 덜 끝났을 수 있어요"
    # PyTorch 가중치는 zip 형식이고, 끝부분(목차)이 있어야 끝까지 저장된 파일입니다.
    # 디스크가 가득 차서 저장이 중간에 끊기면 이 목차가 없습니다.
    if not zipfile.is_zipfile(p):
        return "끝까지 저장되지 않은 파일입니다 (디스크 부족 등으로 끊겼을 수 있어요) — 지우고 다시 학습하세요"
    return None


def wav_seconds(p: Path) -> float | None:
    try:
        with wave.open(str(p), "rb") as w:
            return w.getnframes() / w.getframerate()
    except Exception:  # noqa: BLE001
        return None


def pick_refs(root: Path, list_path: Path, n: int = 5):
    if not list_path.exists():
        return []
    good = []
    for line in list_path.read_text(encoding="utf-8-sig").splitlines():
        parts = line.split("|")
        if len(parts) < 4:
            continue
        wav, _spk, lang, text = parts[0], parts[1], parts[2], "|".join(parts[3:]).strip()
        p = Path(wav)
        if not p.is_absolute():
            p = root / wav
        if not p.exists():
            p = root / "output" / "slicer_opt" / Path(wav.replace("\\", "/")).name
        if not p.exists():
            continue
        dur = wav_seconds(p)
        if dur is None or not (3.0 <= dur <= 10.0):
            continue
        if not (8 <= len(text) <= 60) or text[-1] not in ".?!。？！":
            continue
        good.append((p, lang, text, dur))
    if len(good) <= n:
        return good
    step = len(good) / n
    return [good[int(i * step)] for i in range(n)]


def run(cmd: list[str], cwd: Path) -> None:
    print("  $", " ".join(cmd))
    subprocess.run(cmd, cwd=cwd, check=True)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=".", help="GPT-SoVITS 폴더 (기본: 현재 폴더)")
    ap.add_argument("--name", help="실험 이름 (생략하면 logs 폴더에서 자동 탐지)")
    ap.add_argument("--list", default="output/asr_opt/slicer_opt.list", help="교정한 .list 파일")
    ap.add_argument("--keep-all", action="store_true", help="최신본뿐 아니라 모든 epoch 저장본 포함")
    ap.add_argument("--repo", help="git 저장소를 clone 한 폴더 (models\\<이름>\\ 로 복사)")
    ap.add_argument("--push", action="store_true", help="--repo 에 commit + push 까지 수행")
    a = ap.parse_args()

    root = Path(a.root).resolve()
    name = a.name or detect_name(root)
    if not name:
        print("[실패] 실험 이름을 찾지 못했어요. --name myvoice 처럼 직접 지정하세요.")
        return 1
    print(f"실험 이름: {name}")

    gpt_all = find_weights(root, "GPT_weights*", ".ckpt", name)
    sov_all = find_weights(root, "SoVITS_weights*", ".pth", name)
    if not gpt_all or not sov_all:
        print(f"[실패] 가중치를 찾지 못했어요. GPT {len(gpt_all)}개, SoVITS {len(sov_all)}개")
        print("  → 두 학습(SoVITS, GPT)이 모두 끝났는지 확인하세요.")
        return 1
    gpts = gpt_all if a.keep_all else gpt_all[:1]
    sovs = sov_all if a.keep_all else sov_all[:1]

    bad = 0
    for p in [*gpts, *sovs]:
        why = check_weight(p)
        print(("✗ " if why else "✓ ") + f"{p.parent.name}\\{p.name}  {p.stat().st_size / 1e6:.0f}MB" + (f"  ← {why}" if why else ""))
        bad += bool(why)
    if bad:
        print("[중단] 문제 있는 파일이 있어 정리하지 않습니다.")
        return 1
    age = time.time() - max(p.stat().st_mtime for p in [*gpts[:1], *sovs[:1]])
    if age < 120:
        print("⚠ 파일이 방금(2분 이내) 저장됐어요. 학습이 아직 진행 중일 수 있으니 검은 창을 확인하세요.")

    out = root / "voice_clone_export" / name
    if out.exists():
        shutil.rmtree(out)
    (out / "GPT").mkdir(parents=True)
    (out / "SoVITS").mkdir()
    (out / "refs").mkdir()
    files = []
    for p in gpts:
        shutil.copy2(p, out / "GPT" / p.name)
        files.append(("GPT/" + p.name, p))
    for p in sovs:
        shutil.copy2(p, out / "SoVITS" / p.name)
        files.append(("SoVITS/" + p.name, p))

    refs = pick_refs(root, root / a.list)
    lines = []
    for i, (p, lang, text, dur) in enumerate(refs, 1):
        dst = out / "refs" / f"ref{i}.wav"
        shutil.copy2(p, dst)
        lines.append(f"refs/ref{i}.wav|{lang}|{text}")
        files.append((f"refs/ref{i}.wav", p))
    (out / "refs" / "refs.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"참고 음성 후보 {len(refs)}개 선택")
    if not refs:
        print("⚠ 참고 음성을 못 골랐어요. 추론할 때 output\\slicer_opt 에서 직접 고르세요.")

    manifest = {
        "name": name,
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "weights_folders": sorted({p.parent.name for p in [*gpts, *sovs]}),
        "files": [
            {"path": rel, "size": (out / rel).stat().st_size, "sha256": sha256(out / rel), "source": str(src)}
            for rel, src in files
        ],
    }
    (out / "MANIFEST.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (out / "USAGE.md").write_text(
        f"# {name} 음성 모델 사용법\n\n"
        "1. GPT-SoVITS 의 1C 추론 화면을 엽니다.\n"
        f"2. GPT 모델: `GPT/` 안의 .ckpt, SoVITS 모델: `SoVITS/` 안의 .pth 를 고릅니다.\n"
        "   (원래 폴더에 복사해 두어야 목록에 보입니다: GPT_weights*/ , SoVITS_weights*/ — "
        f"폴더 이름은 MANIFEST.json 의 weights_folders 를 따르세요: {', '.join(manifest['weights_folders'])})\n"
        "3. 참고 음성은 `refs/ref1.wav` 등을 쓰고, 대사는 `refs/refs.txt` 에서 해당 줄의 글자를 그대로 입력합니다.\n"
        "4. 읽힐 문장을 입력하고 한국어로 합성합니다.\n\n"
        "⚠ 본인 목소리 모델입니다. 공개 저장소에 올리지 마세요.\n",
        encoding="utf-8",
    )
    total = sum((out / rel).stat().st_size for rel, _ in files)
    print(f"\n정리 완료: {out}  (총 {total / 1e6:.0f}MB)")

    if a.repo:
        repo = Path(a.repo).resolve()
        if not (repo / ".git").exists():
            print(f"[실패] {repo} 는 git 저장소가 아닙니다.")
            return 1
        dst = repo / "models" / name
        if dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(out, dst)
        print(f"복사: {dst}")
        if not a.push:
            print("\n올리려면 같은 명령에 --push 를 붙여 다시 실행하세요.")
            return 0
        try:
            subprocess.run(["git", "--version"], check=True, capture_output=True)
            subprocess.run(["git", "lfs", "version"], check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError):
            print("[실패] git 또는 git-lfs 가 없어요. Git for Windows(https://git-scm.com)를 설치하세요 (git-lfs 포함).")
            return 1
        branch = subprocess.run(["git", "branch", "--show-current"], cwd=repo, capture_output=True, text=True).stdout.strip()
        print(f"\n현재 브랜치: {branch}  ← 이 브랜치로 올라갑니다. ⚠ 비공개 저장소여야 합니다.")
        # 큰 모델 파일은 Git LFS 로 올려야 합니다 (GitHub 는 100MB 초과 파일을 거부)
        ga = repo / ".gitattributes"
        rules = ["models/**/*.pth filter=lfs diff=lfs merge=lfs -text",
                 "models/**/*.ckpt filter=lfs diff=lfs merge=lfs -text"]
        have = ga.read_text(encoding="utf-8").splitlines() if ga.exists() else []
        missing = [r for r in rules if r not in have]
        if missing:
            ga.write_text("\n".join([*have, *missing]) + "\n", encoding="utf-8")
            print("  .gitattributes 에 LFS 규칙을 추가했습니다.")
        try:
            run(["git", "lfs", "install", "--local"], repo)
            run(["git", "add", ".gitattributes", f"models/{name}"], repo)
            run(["git", "commit", "-m", f"Add trained voice model: {name}"], repo)
            run(["git", "push", "-u", "origin", branch], repo)
        except subprocess.CalledProcessError as e:
            print(f"[실패] git 명령이 실패했어요: {e}")
            return 1
        print("\n업로드 완료!")
    return 0


if __name__ == "__main__":
    sys.exit(main())
