# Remote Core ポータブル版

64ビット版Windows用です。両方のPCでZIPをすべて展開し、`Remote Core.exe` を開きます。実行ファイルと同じ場所に `_internal` フォルダーを置いてください。PythonとRustDeskのインストールは不要です。

## 同じWi-Fiや有線LANでつなぐ

1. 共有するPCで、自宅のWi-Fiや有線LANのアドレスを選んで「画面を共有する」を押します。複数の候補がある場合は、Windowsのネットワーク設定に表示されるIPv4アドレスを選びます。
2. 共有する画面を選び、「共有する」を押して確認します。操作を許可する場合は、共有を始める前に該当欄にチェックを入れます。
3. 「コピー」を押し、招待コードを接続相手に渡します。コードは2分間、1回だけ使えます。
4. 接続するPCで「招待コードで接続する」を押し、コードを貼り付けて「接続」を押します。終了時は、共有側で「共有を停止」を押します。

同じPCで試す場合はアプリを2回起動し、共有側で「このPCだけで試す」を選ぶと閲覧を確認できます。別のPCから接続できない場合は、両方が同じLANに接続していることと、共有側のWindowsファイアウォールでアプリがプライベートネットワークに許可されていることを確認してください。外部へのポート開放は不要です。

このポータブル版はJPEG・PNG・スピーカー音声に対応します。H.264はPyAVを導入したソース版で使えます。ポータブル版の実行ファイルは未署名です。

## Windowsでビルドする

64ビット版Python 3.12の仮想環境で次を実行します。`dist\Remote Core` フォルダーに実行ファイルと同梱ライブラリが作成されます。

```powershell
python -m pip install -r requirements.txt -r requirements-audio.txt pyinstaller==6.22.3
$pythonBase = python -c 'import sys; print(sys.base_prefix)'
$pythonLicense = Join-Path $pythonBase 'LICENSE.txt'
python -m PyInstaller --onedir --windowed --name 'Remote Core' --exclude-module av --copy-metadata pillow --copy-metadata cryptography --copy-metadata cffi --copy-metadata pyaudiowpatch --copy-metadata qrcode --copy-metadata colorama --add-data "$pythonLicense`:licenses/Python" remote_core.py
```
