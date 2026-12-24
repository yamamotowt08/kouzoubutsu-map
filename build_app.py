#!/usr/bin/env python3
"""Windows 用のアプリ（EXE 1 つ）と、HTML 版を作る。

    PATH=$HOME/.dotnet:$PATH python3 build_app.py

1. build.py で HTML 版（公開ページの index.html・dist/kouzoubutsu-map-html.zip）を作る
2. app/ の起動アプリ（.NET Framework 4.8 + WebView2）をビルドする。地図の画面（index.html）・
   構造物のデータ（data/*.js）・WebView2 の DLL は EXE の中に入る
3. dist/ に 構造物さがし地図.exe と、EXE・部品の利用条件を入れた KouzoubutsuMap.zip を作る。
   GitHub のリリースには日本語のファイル名を置けないので、配るのは ZIP（名前は英数字）にする

データ（data/*.js）を作り直すときは先に .venv/bin/python make_data.py。
"""
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
EXE = HERE / 'app' / 'bin' / 'Release' / 'net48' / 'KouzoubutsuMap.exe'
DIST = HERE / 'dist'
APP_NAME = '構造物さがし地図.exe'
ZIP_NAME = 'KouzoubutsuMap.zip'


class ShiftJisName(zipfile.ZipInfo):
    """ZIP の中の日本語のファイル名を Shift_JIS で書く。
    日本語の Windows のエクスプローラーで展開しても、名前が文字化けしないように。"""
    def _encodeFilenameFlags(self):
        return self.filename.encode('cp932'), self.flag_bits & ~0x800


def run(cmd, cwd):
    print('>', ' '.join(cmd))
    subprocess.run(cmd, cwd=cwd, check=True)


run([sys.executable, 'build.py'], HERE)
run(['dotnet', 'build', '-c', 'Release', '--nologo'], HERE / 'app')

DIST.mkdir(exist_ok=True)
shutil.copy2(EXE, DIST / APP_NAME)
files = [(EXE, APP_NAME), (HERE / 'vendor' / 'THIRD_PARTY_LICENSES.txt', 'THIRD_PARTY_LICENSES.txt')]
with zipfile.ZipFile(DIST / ZIP_NAME, 'w') as z:
    for src, name in files:
        info = ShiftJisName.from_file(src, name)
        info.compress_type = zipfile.ZIP_DEFLATED
        with open(src, 'rb') as f:
            z.writestr(info, f.read())
for name in (APP_NAME, ZIP_NAME):
    print(f'dist/{name} を作りました（{(DIST / name).stat().st_size / 1024 / 1024:.1f} MB）')

# 会社のパソコンでは GitHub のリリースからダウンロードできない（クリックできない）ので、
# 公開ページ（github.io）の中にも置いて、画面のリンクから落とせるようにする
DL = HERE / 'download'
DL.mkdir(exist_ok=True)
for name in (ZIP_NAME, 'kouzoubutsu-map-html.zip'):
    shutil.copy2(DIST / name, DL / name)
print('download/ に ZIP 2 つを置きました（公開ページの「ダウンロード」から落とせる）')
